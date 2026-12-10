"""Resumable 87-longform extraction with optional budgeted API calls."""
import os,sys,json,math,re,subprocess,threading,time,copy,shutil
from pathlib import Path
from collections import Counter
from concurrent.futures import ThreadPoolExecutor,as_completed
from datetime import datetime,timezone
import structured_video_extraction as base
import resolve_extraction_uncertainty as follow
from codex_cache_runner import completed_result,invoke,request_for,save
from extraction_format import validate_format
from source_hash import sha

# The legacy pilot used N IDs, but this runner supplies R IDs.
# Preserve the pilot prompt and its successful cached calls unchanged.
FOLLOWUP_PROMPT_V2 = follow.PROMPT.replace(
 '각 항목에 추가 프레임 N ID,',
 '각 항목에 추가 프레임의 실제 입력 ID,') + '''
근거 ID 출력 규칙: new_evidence_ids에는 이번 입력의 frames_sec 키에 실제로 존재하는 ID만 문자열 그대로 복사한다.
이 실행의 프레임 ID는 R1, R2 등의 R ID이다. N 접두사로 바꾸거나 0을 덧붙이거나 이미지 순서로 새 번호를 만들지 않는다.
targets 안의 과거 evidence_ids와 이번 추가 화면의 ID를 혼동하지 않는다. 새 시각 근거를 찾지 못했으면 new_evidence_ids=[]로 기록하고 기존 해결 판단 규칙을 따른다.
'''

def valid_followup_ids(result, payload):
 items=result.get('items',[])
 return (len(items)==len(payload['targets'])
  and {x['id'] for x in items}=={x['id'] for x in payload['targets']}
  and all(set(x['new_evidence_ids'])<=set(payload['frames_sec']) for x in items))

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'experiment_records/full_video_extraction_20261206_v1'
MEDIA=ROOT/'tmp/full_extract_v1'
FF=ROOT/'tmp/final_media_20261125/bin/ffmpeg.exe'
PILOT=ROOT/'experiment_records/structured_video_extraction_20261206_v1'
RESOLVED=ROOT/'experiment_records/uncertainty_resolution_20261206_v1'
SCHEMA=copy.deepcopy(base.SCHEMA)
rp=SCHEMA['properties']['records']['items']
rp['properties'].update(uncertainty_codes={'type':'array','items':{'type':'string','enum':follow.CODES}},
 visual_followup_possible={'type':'boolean'},visual_followup_question={'type':'string'})
rp['required']=list(rp['properties'])
PROMPT=base.PROMPT+'''
추가 모호 사유 규칙:
uncertainty_codes에는 FRAME_GAP(행동 중간 화면 부족), VISUAL_UNCLEAR(작은 글자/물체 판독), SPEAKER_UNKNOWN, TRANSCRIPT_CONFLICT, ENTITY_AMBIGUOUS, BOUNDARY_CONTEXT, INFERENCE_REQUIRED 중 해당 사유를 복수 기록한다.
visual_followup_possible은 새로운 화면만으로 특정 모호 요소를 해결할 수 있을 때만 true. visual_followup_question에 추가 화면에서 확인할 구체적 행동/글자/물체/시각적 문맥을 쓴다.
짧은 '네'의 화자, 원음 확인, 전사와 실제 발언 대조, 의도 추정만 필요하면 false. 이 경우 FRAME_GAP을 붙이지 않는다. 화면 판독과 음성 문제가 함께 있으면 화면으로 해결할 부분만 정확히 적는다. 음성이 있어야 확정할 발언을 자막만으로 확정할 수 있다고 주장하지 말라.
supported에는 uncertainty_codes=[] 및 visual_followup_possible=false를 기본으로 한다. uncertainty를 적을 만큼 미해결 문제가 있으면 uncertain으로 기록하라.
'''
LOCK=threading.Lock();STOP=threading.Event();LOCAL=threading.local();STATE={}
CALL_TIMEOUT_SECONDS = 300
FRAME_TARGET = 600
ADAPTIVE_CHUNKS = 10
API = None
MANUAL_RETRIES = {}
def read(p):return json.loads(Path(p).read_text(encoding='utf-8'))
def now():return datetime.now(timezone.utc).isoformat()
def frozen(p,v):
 if p.exists():assert read(p)==v,'Frozen configuration changed: '+str(p)
 else:save(p,v)
def update(group_key,**kw):
 with LOCK:
  STATE.setdefault(group_key,{}).update(kw)
  totals=Counter();tokens=Counter()
  for row in STATE.values():
   totals[row.get('stage','queued')]+=1
   tokens.update(row.get('usage',{}))
  save(OUT/'progress.json',dict(updated_utc=now(),total=87,stages=dict(totals),new_usage=dict(tokens),
   new_input_output_tokens=tokens['input_tokens']+tokens['output_tokens'],paused_on_errors=STOP.is_set(),videos=STATE))
def usage_for(folder):
 u=Counter();calls=0
 for p in (folder/'private/calls').glob('*/*/record.json'):
  calls+=1
  for a in p.parent.glob('attempt-*.json'):
   for v in read(a).get('usage',[]):u.update({k:x for k,x in v.items() if type(x)==int})
 return dict(u),calls

def exhausted_timeout(folder):
 for record_path in (folder/'private/calls').glob('*/*/record.json'):
  record=read(record_path)
  if (record.get('status')=='error' and record.get('attempt',0)>=2
      and record.get('error','').startswith('TimeoutExpired:')):
   return record_path.parent.name
 return None
def route(x):
 codes=set(x.get('uncertainty_codes',[]))
 if x['status']!='uncertain' or not x.get('visual_followup_possible') or not x.get('visual_followup_question','').strip():return False
 allowed=codes&{'FRAME_GAP','VISUAL_UNCLEAR','ENTITY_AMBIGUOUS','BOUNDARY_CONTEXT'}
 if x['type']=='speech':allowed.discard('FRAME_GAP')
 return bool(allowed)
def boundaries(d):
 spans=[[float(s),min(float(s+60),d)] for s in range(0,math.ceil(d),60)]
 if len(spans)>1 and spans[-1][1]-spans[-1][0]<5:
  last_end=spans.pop()[1];spans[-1][1]=last_end
 return spans

def extraction_sampling(duration, adaptive):
 if not adaptive or duration<=FRAME_TARGET:
  return 1.0,boundaries(duration)
 edges=[i*duration/ADAPTIVE_CHUNKS for i in range(ADAPTIVE_CHUNKS)]+[duration]
 return FRAME_TARGET/duration,list(zip(edges,edges[1:]))

def frames(video,directory,start,end,fps,side):
 directory.mkdir(parents=True,exist_ok=True);manifest=directory/'manifest.json'
 if manifest.exists():
  result=read(manifest);assert all(Path(x['path']).is_file() for x in result)
  return result
 # Input timestamps are reset locally; add exact requested seek offset to showinfo times.
 vf=f"setpts=PTS-STARTPTS,scale={side}:{side}:force_original_aspect_ratio=decrease,select='isnan(prev_selected_t)+gte(t-prev_selected_t,{1/fps:.12g})+gte(t,{max(0,end-start-1):.6f})',showinfo"
 cmd=[str(FF),'-nostdin','-hide_banner','-threads','1','-ss',str(start),'-t',str(end-start),'-i',str(video),'-an','-vf',vf,'-fps_mode','vfr','-q:v','3','-threads','1','-y',str(directory/'F%05d.jpg')]
 r=subprocess.run(cmd,capture_output=True,timeout=max(300,int((end-start)*2)))
 log=r.stderr.decode('utf-8',errors='replace');(directory/'ffmpeg.log').write_text(log,encoding='utf-8')
 assert r.returncode==0,log[-1500:]
 times=[float(v) for v in re.findall(r'\bn:\s*\d+\s+pts:\s*[-0-9]+\s+pts_time:([-+\.0-9eE]+)',log)]
 paths=sorted(directory.glob('F*.jpg'));assert len(paths)==len(times)>0
 selected=[0]
 for i,t in enumerate(times[1:],1):
  if t-times[selected[-1]]>=1/fps-1e-5:selected.append(i)
 if selected[-1]!=len(times)-1:selected.append(len(times)-1)
 result=[dict(id=f'R{j+1}',sec=round(start+times[i],6),path=str(paths[i].resolve())) for j,i in enumerate(selected)]
 save(manifest,result);return result

def prepare_media(row,fps=1.0):
 group=row['group'];m=MEDIA/group;m.mkdir(parents=True,exist_ok=True)
 frame_root=m if fps==1.0 else m/'adaptive_frames_v1'
 dest=frame_root/'input.json';video=Path(row['path'])
 sourcehash=sha(video)
 if dest.exists():
  full=read(dest);assert full['source_sha256']==sourcehash
  return full
 update(group,stage='preparing_frames')
 fs=frames(video,frame_root/'frames',0,row['duration_sec'],fps,480)
 transfile=m/'transcript.json'
 if not transfile.exists():
  update(group,stage='transcribing_local')
  audio=subprocess.run([str(FF),'-nostdin','-loglevel','error','-threads','1','-i',str(video),'-map','0:a:0','-vn','-ar','16000','-ac','1','-f','s16le','pipe:1'],capture_output=True,timeout=max(300,int(row['duration_sec'])))
  tt={}
  if audio.returncode:
   assert b'matches no streams' in audio.stderr,audio.stderr[-1000:]
  elif audio.stdout:
   import numpy as np
   if not hasattr(LOCAL,'asr'):
    from faster_whisper import WhisperModel
    LOCAL.asr=WhisperModel(str(ROOT/'tmp/mentoring_analysis/model_small'),device='cpu',compute_type='int8',cpu_threads=3,local_files_only=True)
   samples=np.frombuffer(audio.stdout,dtype=np.int16).astype(np.float32)/32768
   segments,_=LOCAL.asr.transcribe(samples,language='ko',beam_size=1,vad_filter=True,condition_on_previous_text=False)
   for s in segments:
    if s.text.strip() and s.no_speech_prob<.8:tt[f'T{len(tt)+1}']=[round(max(0,s.start),3),round(min(row['duration_sec'],s.end),3),s.text.strip()]
  save(transfile,dict(source_sha256=sourcehash,transcript=tt,model='local faster-whisper small CPU int8 Korean beam1 VAD',unverified=True))
 tr=read(transfile);assert tr['source_sha256']==sourcehash
 full=dict(source_sha256=sourcehash,frames=fs,transcript=tr['transcript'],duration_sec=row['duration_sec'])
 save(dest,full);return full

def validate_extraction(raw,payload,duration):
 result=copy.deepcopy(raw);issues=[];ids=[x['id'] for x in result['records']]
 assert len(ids)==len(set(ids)),'Duplicate record IDs'
 ev=set(payload['frames_sec'])|set(payload['transcript_unverified']);scenes={x['id'] for x in result['scenes']}
 for x in result['records']:
  bad=[]
  if not x['evidence_ids'] or not set(x['evidence_ids'])<=ev:bad.append('missing/unknown evidence ID')
  if x['scene_id'] not in scenes:bad.append('unknown scene ID')
  if not x['support_intervals'] or any(not 0<=v['start_sec']<=v['end_sec']<=duration for v in x['support_intervals']):bad.append('invalid support interval')
  if bad:
   x['status']='uncertain';x['visual_followup_possible']=False;x['structural_issues']=bad;issues.append(dict(id=x['id'],issues=bad))
 for r in result['relations']:
  if not set(r['record_ids'])<=set(ids) or not set(r['evidence_ids'])<=ev:issues.append(dict(id=r['id'],issues=['relation references invalid']))
 return result,issues

def call(folder,group,key,prompt,payload,images,schema):
 if STOP.is_set():raise RuntimeError('Run stopped after failures; resume explicitly')
 images=[Path(x) for x in images]
 def invoke_call(retry_errors=False):
  return invoke('gpt-6.1-terra',key,prompt,payload,[Path(x) for x in images],schema,
   output_dir=folder/'private',reasoning_effort='medium',timeout_seconds=CALL_TIMEOUT_SECONDS,retry_errors=retry_errors)
 record_path=folder/'private/calls/gpt-6.1-terra'/key/'record.json'
 result=None
 manual_retry=MANUAL_RETRIES.get(group)==key and record_path.exists()
 if manual_retry:
  record=read(record_path)
  manual_retry=(record.get('status')=='error'
                and record.get('error','').startswith('TimeoutExpired:'))
 if API is not None:
  request=request_for('gpt-6.1-terra',prompt,payload,images,schema,'medium')
  found,result=completed_result(record_path.parent,request)
  if not found:
   result=API.try_call(record_path.parent,request,CALL_TIMEOUT_SECONDS)
 if result is None:
  result=invoke_call(retry_errors=manual_retry)
 if result is None and record_path.exists():
  record=read(record_path)
  if record.get('attempt')==1 and record.get('error','').startswith('TimeoutExpired:') and not STOP.is_set():
   print(f'{group}/{key}: retrying after timeout',flush=True)
   result=invoke_call(retry_errors=True)
 u,n=usage_for(folder);update(group,usage=u,calls=n)
 if result is None:
  rec=read(record_path);msg=str(rec.get('error','model call failed'))
  if msg.startswith('TimeoutExpired:'):
   raise RuntimeError(f'{key}: TimeoutExpired after {rec.get("elapsed_seconds")} seconds (attempt {rec.get("attempt")})')
  if any(w in msg.lower() for w in ['usage limit','rate limit','429','quota','authentication','login']):STOP.set()
  raise RuntimeError(key+': '+msg)
 validate_format(result,schema)
 return result

def pilot_reuse(row):
 group=row['group'];folder=OUT/'videos'/group;folder.mkdir(parents=True,exist_ok=True)
 allresults=[read(p) for p in sorted((PILOT/'extractions').glob('*.json'))]
 old={x['original']['id']:x for f in ['resolved_candidates.json','human_review.json'] for x in read(RESOLVED/f)}
 safe=[];human=[];candidate=[];routed=[]
 for d in allresults:
  for x in d['records']:
   if x['status']!='uncertain':safe.append(x);continue
   # Compatibility route uses original reasons, not observed successful outcomes.
   tags=follow.classify(x)
   can=(x['type'] in ('action','state') and bool(set(tags)&{'FRAME_GAP','VISUAL_UNCLEAR','ENTITY_AMBIGUOUS','BOUNDARY_CONTEXT'})) or (x['type']=='onscreen_text' and 'VISUAL_UNCLEAR' in tags)
   prior=old[x['id']]
   if can:
    routed.append(x['id'])
    if prior['revision']['effective_decision']=='resolved':candidate.append(prior)
    else:human.append(prior)
   else:human.append(dict(original=x,revision=None,reason='New policy: no visual-only follow-up route'))
 save(folder/'reuse_manifest.json',dict(extraction_source=str(PILOT),followup_source=str(RESOLVED),routed_ids=routed,new_calls=0,
  policy='Route original reasons before consulting cached outcomes; do not import excluded audio-only resolutions',source_hashes={str(p):sha(p) for p in (PILOT/'extractions').glob('*.json')}))
 save(folder/'human_review.json',human);save(folder/'ai_resolved_candidates.json',candidate)
 save(folder/'automatic_records.json',safe)
 summary=dict(group=group,status='complete',reused=True,records=sum(len(x['records']) for x in allresults),uncertain=99,visual_followup_items=len(routed),ai_resolved=len(candidate),human_review=len(human),new_usage={},new_calls=0,human_verified=False)
 save(folder/'summary.json',summary);update(group,stage='complete',**summary)

def process(row,adaptive=False):
 group=row['group'];folder=OUT/'videos'/group;folder.mkdir(parents=True,exist_ok=True)
 if (folder/'summary.json').exists():
  s=read(folder/'summary.json')
  if s['status']=='complete':update(group,stage='complete',**s);return
 if group=='KjLXdBViduo':pilot_reuse(row);return
 duration=row['duration_sec']
 fps,spans=extraction_sampling(duration,adaptive)
 full=prepare_media(row,fps);registry={};records=[];allissues=[];record_inputs={}
 prompt=PROMPT
 if fps!=1.0:
  prompt=PROMPT.replace('시각이 붙은 약 초당 1프레임 화면',
   f'시각이 붙은 약 {1/fps:.2f}초 간격의 화면')
  prompt+='\n화면이 드문 탓에 행동 전 과정이나 대상을 확인할 수 없으면 FRAME_GAP을 기록하고 근거 시간대를 남긴다. 프레임 사이에서 일어난 일을 확정하지 않는다.'
 for i,(start,end) in enumerate(spans,1):
  key=f'L{i:03d}';lo=max(0,start-2);hi=min(duration,end+2)
  fs=[f for f in full['frames'] if lo<=f['sec']<=hi]
  tt={k:v for k,v in full['transcript'].items() if v[1]>lo and v[0]<hi}
  payload=dict(chunk_id=key,core_span_sec=[start,end],frames_sec={f['id']:f['sec'] for f in fs},transcript_unverified=tt,previous_person_registry=list(registry.values()))
  update(group,stage='extracting',chunks_total=len(spans),chunks_complete=i-1)
  frozen(folder/'inputs'/f'{key}.json',dict(payload=payload,images=[f['path'] for f in fs]))
  result=call(folder,group,'extract-'+key,prompt,payload,[f['path'] for f in fs],SCHEMA)
  result,issues=validate_extraction(result,payload,duration);save(folder/'extractions'/f'{key}.json',result)
  allissues.extend(issues);records.extend(result['records'])
  record_inputs.update((x['id'],f'inputs/{key}.json') for x in result['records'])
  for person in result['persons']:registry.setdefault(person['id'],person)
 assert len({x['id'] for x in records})==len(records),'Nonunique IDs across chunks'
 uncertain=[x for x in records if x['status']=='uncertain']
 deferred=[x for x in uncertain if adaptive and 'FRAME_GAP' in x['uncertainty_codes']]
 deferred_ids={x['id'] for x in deferred}
 targets=[x for x in records if x['id'] not in deferred_ids and route(x)]
 if adaptive:
  save(folder/'deferred_frame_review.json',[
   dict(video=group,source_path=row['path'],record_id=x['id'],support_intervals=x['support_intervals'],
        extraction_input=record_inputs[x['id']],
        record=x)
   for x in deferred])
 save(folder/'routing.json',dict(targets=targets,deferred_frame_review=sorted(deferred_ids),
  human_direct=[x['id'] for x in uncertain if x['id'] not in deferred_ids and not route(x)],structural_issues=allissues))
 batches={}
 for x in targets:batches.setdefault(int(min(t['start_sec'] for t in x['support_intervals'])//30),[]).append(x)
 followups={}
 for j,(b,items) in enumerate(sorted(batches.items()),1):
  lo=max(0,min(t['start_sec'] for x in items for t in x['support_intervals'])-2)
  hi=min(duration,max(t['end_sec'] for x in items for t in x['support_intervals'])+2)
  key=f'V{b:04d}';followup_fps=4 if any('FRAME_GAP' in x['uncertainty_codes'] for x in items) else 2
  fs=frames(Path(row['path']),MEDIA/group/key,lo,hi,followup_fps,960)
  # Bound visual attachment count deterministically, recording thinning if necessary.
  stride=max(1,math.ceil(len(fs)/100));chosen=fs[::stride]
  if chosen[-1]!=fs[-1]:chosen.append(fs[-1])
  ev={f['id']:f['sec'] for f in chosen}
  tt={k:v for k,v in full['transcript'].items() if v[1]>=lo and v[0]<=hi}
  payload=dict(targets=items,persons=list(registry.values()),frames_sec=ev,transcript_unverified=tt,
   source_limitations='Additional visual evidence only; no new audio or diarization',sampling=dict(target_fps=followup_fps,stride=stride,side=960))
  frozen(folder/'followup_inputs'/f'{key}.json',dict(payload=payload,images=[x['path'] for x in chosen]))
  update(group,stage='visual_followup',chunks_complete=len(spans),followup_total=len(batches),followup_complete=j-1)
  old_path=folder/'private/calls/gpt-6.1-terra'/('follow-'+key)/'record.json'
  old=read(old_path) if old_path.exists() else {}
  reuse_old=old.get('status')=='ok' and valid_followup_ids(old.get('result',{}),payload)
  call_key=('follow-' if reuse_old else 'follow-v2-')+key
  follow_prompt=follow.PROMPT if reuse_old else FOLLOWUP_PROMPT_V2
  r=call(folder,group,call_key,follow_prompt,payload,[x['path'] for x in chosen],follow.SCHEMA)
  assert len(r['items'])==len(items) and {x['id'] for x in r['items']}=={x['id'] for x in items}
  for x in r['items']:
   assert set(x['new_evidence_ids'])<=set(ev), f"{key}/{x['id']}: unknown additional frame IDs {sorted(set(x['new_evidence_ids'])-set(ev))}"
   x['effective_decision']=x['decision']
   if x['decision']=='resolved' and (not x['new_evidence_ids'] or not x['new_evidence_explanation'] or x['claim_scope']!='same_information' or x['remaining_uncertainty'] or x['actor_id']=='UNKNOWN'):x['effective_decision']='partial'
   followups[x['id']]=dict(original=next(y for y in items if y['id']==x['id']),revision=x,batch=key)
  save(folder/'followups'/f'{key}.json',r)
 ai=[x for x in followups.values() if x['revision']['effective_decision']=='resolved'];resolved_ids={x['original']['id'] for x in ai}
 human=[followups.get(x['id'],dict(original=x,revision=None,reason='No visual-only route'))
  for x in uncertain if x['id'] not in resolved_ids and x['id'] not in deferred_ids]
 save(folder/'automatic_records.json',[x for x in records if x['status']=='supported']);save(folder/'ai_resolved_candidates.json',ai);save(folder/'human_review.json',human)
 u,n=usage_for(folder)
 summary=dict(group=group,status='complete',reused=False,records=len(records),uncertain=len(uncertain),visual_followup_items=len(targets),ai_resolved=len(ai),human_review=len(human),deferred_frame_review=len(deferred),fps=fps,frames=len(full['frames']),chunks=len(spans),structural_issues=len(allissues),new_usage=u,new_calls=n,human_verified=False)
 save(folder/'summary.json',summary);update(group,stage='complete',usage=u,**summary)

def main():
 global API
 import argparse
 parser=argparse.ArgumentParser()
 parser.add_argument('--workers',type=int,default=2,choices=range(1,9))
 parser.add_argument('--max-duration',type=float,default=None)
 parser.add_argument('--api-slots',type=int,default=0,choices=range(5))
 parser.add_argument('--adaptive-frames',action='store_true')
 parser.add_argument('--skip-exhausted-timeouts',action='store_true')
 parser.add_argument('--retry-batch-timeouts',action='store_true',
                     help='Retry only videos listed in the initial batch timeout report')
 args=parser.parse_args()
 if args.retry_batch_timeouts and (not args.adaptive_frames or args.skip_exhausted_timeouts):
  parser.error('Batch timeout recovery requires adaptive sampling and must allow retries')
 OUT.mkdir(parents=True,exist_ok=True);MEDIA.mkdir(parents=True,exist_ok=True)
 # OS-held single-runner lock releases automatically after exit/crash.
 import msvcrt
 lockfile=(OUT/'runner.lock').open('a+b');lockfile.seek(0);lockfile.write(b'1');lockfile.flush();lockfile.seek(0)
 msvcrt.locking(lockfile.fileno(),msvcrt.LK_NBLCK,1)
 if args.api_slots:
  from extraction_api_budget import BudgetedExtractionAPI
  API=BudgetedExtractionAPI(OUT/'api_budget.json',args.api_slots,read)
 os.environ['HF_HUB_OFFLINE']='1'
 rows=[r for r in read(ROOT/'experiment_records/common_exam_generation_luna_20261206_v1/inventory.json')['rows'] if not r['excluded']]
 assert len(rows)==87 and all(Path(r['path']).is_file() for r in rows)
 rows.sort(key=lambda r:(r['group']!='KjLXdBViduo',r['duration_sec'],r['group']))
 frozen(OUT/'manifest.json',rows)
 frozen(OUT/'protocol.json',dict(model='gpt-6.1-terra',effort='medium',fps=1,max_side=480,chunk_seconds=60,context_pad=2,
  stages=['local_frames_asr','structured_extraction','visual_only_followup','human_queue'],workers=2,question_generation=False,
  transcription='local faster-whisper small Korean; no audio diarization',billing='Codex login; no API',source_videos=87,
  visual_tags=['FRAME_GAP','VISUAL_UNCLEAR','ENTITY_AMBIGUOUS','BOUNDARY_CONTEXT'],skip_audio_only=True))
 frozen(OUT/'prompts.json',dict(extraction=PROMPT,followup=follow.PROMPT));frozen(OUT/'schemas.json',dict(extraction=SCHEMA,followup=follow.SCHEMA))
 frozen(OUT/'followup_prompt_v2.json',dict(prompt=FOLLOWUP_PROMPT_V2,reason='Align evidence IDs with actual frames_sec keys; preserve prior responses',call_prefix='follow-v2-'))
 if not (OUT/'runner_snapshot.py').exists():shutil.copy2(__file__,OUT/'runner_snapshot.py')
 if (OUT/'progress.json').exists():STATE.update(read(OUT/'progress.json')['videos'])
 if args.retry_batch_timeouts:
  report=read(OUT/'batch_result_20261206.json')
  MANUAL_RETRIES.update((item['video'],item['chunk']) for item in report['pending_timeouts'])
  if len(MANUAL_RETRIES)!=len(report['pending_timeouts']):
   raise ValueError('Batch timeout report contains duplicate videos')
 for r in rows:STATE.setdefault(r['group'],dict(stage='queued'))
 adaptive_groups=set()
 if args.adaptive_frames:
  sampling_path=OUT/'adaptive_sampling_v1.json'
  if sampling_path.exists():
   adaptive_groups=set(read(sampling_path)['adaptive_groups'])
  else:
   adaptive_groups={r['group'] for r in rows
    if STATE[r['group']]['stage'] in ('queued','held')
    and not (OUT/'videos'/r['group']/'inputs').exists()}
   save(sampling_path,dict(adaptive_groups=sorted(adaptive_groups),frame_target=FRAME_TARGET,
    chunks_for_long_video=ADAPTIVE_CHUNKS,frame_gap_policy='deferred',transition_utc=now()))
 held=[r for r in rows if args.max_duration is not None and r['duration_sec']>args.max_duration]
 for r in held:
  STATE[r['group']].update(stage='held',hold_reason='User deferred videos longer than 30 minutes')
 rows=[r for r in rows if r not in held]
 save(OUT/'duration_hold.json',dict(max_duration=args.max_duration,held=[r['group'] for r in held],eligible=len(rows),updated_utc=now()))
 ready=[]
 for row in rows:
  group=row['group']
  if args.retry_batch_timeouts and group not in MANUAL_RETRIES:
   continue
  state=STATE[group]
  state.pop('hold_reason',None)
  if state['stage']!='complete':
   key=exhausted_timeout(OUT/'videos'/group) if args.skip_exhausted_timeouts else None
   if key:
    state.update(stage='error',error=f'{key}: timeout on initial call and retry; queued for later review')
    continue
   state.update(stage='queued')
   state.pop('error',None)
  ready.append(row)
 save(OUT/'process.json',dict(pid=os.getpid(),started_utc=now(),command=sys.argv,workers=args.workers,max_duration=args.max_duration,eligible=len(rows),call_timeout_seconds=CALL_TIMEOUT_SECONDS,api_slots=args.api_slots,adaptive_frames=args.adaptive_frames))
 errors=[];print('Starting 87-video run',flush=True)
 with ThreadPoolExecutor(max_workers=args.workers) as pool:
  futures={pool.submit(process,r,r['group'] in adaptive_groups):r for r in ready}
  for f in as_completed(futures):
   row=futures[f]
   try:f.result();print('COMPLETE',row['group'],flush=True)
   except Exception as e:
    group=row['group'];u,n=usage_for(OUT/'videos'/group);errors.append(dict(group=group,error=repr(e)))
    if len(errors)>=3 and not args.retry_batch_timeouts:STOP.set()
    update(group,stage='error',error=repr(e),usage=u,calls=n);save(OUT/'errors.json',errors);print('ERROR',group,repr(e),flush=True)
    if STOP.is_set():
     for pending in futures:pending.cancel()
     break
 outcome=dict(ended_utc=now(),errors=errors,complete=sum(x.get('stage')=='complete' for x in STATE.values()),stopped=STOP.is_set())
 save(OUT/'run_end.json',outcome)
 if args.retry_batch_timeouts:
  save(OUT/'batch_timeout_retry_result.json',dict(**outcome,targets=MANUAL_RETRIES,
   target_stages={g:STATE[g]['stage'] for g in MANUAL_RETRIES}))

if __name__=='__main__':main()
