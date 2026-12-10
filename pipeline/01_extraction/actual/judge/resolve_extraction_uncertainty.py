"""One evidence-enrichment pass over the 99 uncertain extraction records."""
import json, math, re, subprocess, shutil
from pathlib import Path
from collections import Counter
from concurrent.futures import ThreadPoolExecutor,as_completed
from codex_cache_runner import invoke,save,fingerprint
from source_hash import sha
ROOT=Path(__file__).resolve().parents[1]
SRC=ROOT/'experiment_records/structured_video_extraction_20261206_v1'
OUT=ROOT/'experiment_records/uncertainty_resolution_20261206_v1'
MEDIA=ROOT/'tmp/uncertainty_media_v1'
FF=ROOT/'tmp/final_media_20261125/bin/ffmpeg.exe'
def read(p):return json.loads(Path(p).read_text(encoding='utf-8'))
S={'type':'string'}
def obj(p):return dict(type='object',properties=p,required=list(p),additionalProperties=False)
def arr(t):return dict(type='array',items=t)
CODES=['FRAME_GAP','VISUAL_UNCLEAR','SPEAKER_UNKNOWN','TRANSCRIPT_CONFLICT','ENTITY_AMBIGUOUS','BOUNDARY_CONTEXT','INFERENCE_REQUIRED']
SCHEMA=obj({'items':arr(obj({'id':S,'reason_codes':arr({'type':'string','enum':CODES}),
 'decision':{'type':'string','enum':['resolved','partial','unresolved']},'content':S,'actor_id':S,
 'claim_scope':{'type':'string','enum':['same_information','narrowed_or_changed']},
 'new_evidence_ids':arr(S),'new_evidence_explanation':S,'remaining_uncertainty':S,
 'human_check':S})), 'batch_limitations':arr(S)})
PROMPT='''你是视频信息记录的补充证据复核者。用韩文输出。不得生成考试或评分。
대상은 원본 추출에서 불확실로 남긴 정보들이다. 제공된 추가 고해상도/고밀도 프레임과 기존 전사만으로 모호한 부분을 재검토한다. 원음과 음성 화자 분리는 없다. 그 기능을 수행했다고 주장하지 않는다.
reason_codes는 FRAME_GAP(중간 행동 프레임 부족), VISUAL_UNCLEAR(글자/물체 판독), SPEAKER_UNKNOWN, TRANSCRIPT_CONFLICT, ENTITY_AMBIGUOUS, BOUNDARY_CONTEXT, INFERENCE_REQUIRED 중 복수 선택한다.
기존 내용/인물 등록은 검토 대상이거나 연결 가설이지 정답이 아니다. 질문이나 정답표는 없다. 화면 전환의 반응 인물과 실제 화자를 혼동하지 말라. 연속 입 움직임/주고받기 등 추가 화면에서 실제로 확인한 근거를 설명한다. 발화자 확인이 안 되면 추측으로 해결하지 않는다.
해결 기준: 같은 정보의 모든 모호한 요소가 새로운 시각 근거로 해소되면 resolved. 일부만 해소되면 partial. 새 근거로 확인할 수 없으면 unresolved.
원음으로 확인해야 하는 대사를 자막의 존재만으로 실제 발언 확정했다고 하지 않는다. 다만 전사 오타가 명백하고 새 화면의 텍스트와 발화자 근거가 충분히 일치하는 경우에는 그 판단 근거를 명시할 수 있다. 실송금 여부처럼 원래 주장하지 않은 사실까지 확인할 필요는 없다. 무엇이 관찰이고 무엇이 인물의 주장인지 구분한다.
말했다→자막에 나온다, 던졌다→손을 뻗었다처럼 약한 주장으로 바꾸면 claim_scope=narrowed_or_changed, decision은 partial/unresolved로 둔다. 내용을 삭제하거나 화자를 UNKNOWN으로 바꾼 것만으로 resolved 처리하지 않는다.
각 항목에 추가 프레임 N ID, 시각 근거 설명, 수정 내용, 남은 불확실성, 사람이 확인할 지점을 기록한다. 해결됐으면 remaining_uncertainty와 human_check는 빈 문자열. 해결되지 않은 근거는 지어내지 않는다. 모든 입력 대상 ID를 정확히 한 번 출력한다.'''

def classify(x):
 t=x['uncertainty']+' '+x['outside_context_dependency'];c=[]
 if any(w in t for w in ['전 과정','정지 화면','프레임만','이동','접촉']):c.append('FRAME_GAP')
 if any(w in t for w in ['판독','작은 글씨','해상도','흐릿']):c.append('VISUAL_UNCLEAR')
 if any(w in t for w in ['화자','발화자','발언자']):c.append('SPEAKER_UNKNOWN')
 if any(w in t for w in ['전사','원음','표기','자막은','다르','충돌']):c.append('TRANSCRIPT_CONFLICT')
 if any(w in t for w in ['동일성','대상','상대']):c.append('ENTITY_AMBIGUOUS')
 if x['outside_context_dependency'] or '경계' in t:c.append('BOUNDARY_CONTEXT')
 if any(w in t for w in ['실제 송금','실제로 무엇','독립적으로','실제 돈']):c.append('INFERENCE_REQUIRED')
 return c or ['VISUAL_UNCLEAR']

def prepare():
 OUT.mkdir(parents=True,exist_ok=True);MEDIA.mkdir(parents=True,exist_ok=True)
 selection=read(ROOT/'experiment_records/common_exam_generation_prep_20261206_v2/selection.json');video=Path(selection['path'])
 assert sha(video)==selection['source_sha256']
 sources=list((SRC/'extractions').glob('*.json'));hashes={str(p):sha(p) for p in sources}
 items=[];persons={}
 for p in sorted(sources):
  d=read(p)
  for x in d['persons']:persons.setdefault(x['id'],x)
  for x in d['records']:
   if x['status']=='uncertain':items.append(dict(x,provisional_reason_codes=classify(x)))
 assert len(items)==99 and len({x['id'] for x in items})==99
 save(OUT/'original_99.json',items);save(OUT/'source_hashes.json',hashes)
 save(OUT/'prompt.json',dict(prompt=PROMPT));save(OUT/'schema.json',SCHEMA);shutil.copy2(__file__,OUT/'runner_snapshot.py')
 manifest=MEDIA/'manifest.json'
 if not manifest.exists():
  graph="setpts=PTS-STARTPTS,select='isnan(prev_selected_t)+gte(t-prev_selected_t,0.25)',scale=960:960:force_original_aspect_ratio=decrease,showinfo"
  cmd=[str(FF),'-nostdin','-hide_banner','-loglevel','info','-threads','1','-i',str(video),'-vf',graph,'-fps_mode','vfr','-q:v','2','-threads','1',str(MEDIA/'F%04d.jpg')]
  r=subprocess.run(cmd,capture_output=True,timeout=300);log=r.stderr.decode('utf-8',errors='replace');(MEDIA/'ffmpeg.log').write_text(log,encoding='utf-8')
  assert r.returncode==0,log[-1500:]
  times=[float(t) for t in re.findall(r'Parsed_showinfo[^\n]*?\bpts_time:([-+\d.eE]+)',log)]
  paths=sorted(MEDIA.glob('F*.jpg'));assert len(times)==len(paths)>0
  save(manifest,[dict(id=f'N{i:04d}',sec=t,path=str(p),sha256=sha(p)) for i,(t,p) in enumerate(zip(times,paths),1)])
 frames=read(manifest);full=read(ROOT/'experiment_records/common_exam_generation_prep_20261206_v2/media/L/input.json')
 batches={}
 for x in items:
  b=int(min(y['start_sec'] for y in x['support_intervals'])//30)
  batches.setdefault(b,[]).append(x)
 all_batches=[]
 for b,targets in sorted(batches.items()):
  windows=[]
  for x in targets:
   dense=bool(set(x['provisional_reason_codes'])&{'FRAME_GAP','SPEAKER_UNKNOWN'})
   for w in x['support_intervals']:windows.append((max(0,w['start_sec']-2),min(301.65,w['end_sec']+2),dense))
  selected=[]
  for f in frames:
   overlapping=[d for a,z,d in windows if a<=f['sec']<=z]
   if overlapping and (any(overlapping) or not selected or f['sec']-selected[-1]['sec']>=.9):selected.append(f)
  # At 4fps a 30-second span may exceed command-line/input needs. Keep dense action regions,
  # sample other selected regions to approximately 2fps when more than 100 images.
  if len(selected)>100:
   filtered=[]
   action_windows=[(w['start_sec']-2,w['end_sec']+2) for x in targets if 'FRAME_GAP' in x['provisional_reason_codes'] for w in x['support_intervals']]
   for f in selected:
    if any(a<=f['sec']<=z for a,z in action_windows) or not filtered or f['sec']-filtered[-1]['sec']>=.49:filtered.append(f)
   selected=filtered
  assert selected
  lo=min(f['sec'] for f in selected);hi=max(f['sec'] for f in selected)
  trans={k:v for k,v in full['payload']['transcript_unverified'].items() if v[1]>=lo and v[0]<=hi}
  key=f'B{b+1:02d}'
  payload=dict(targets=targets,persons=list(persons.values()),frames_sec={f['id']:f['sec'] for f in selected},transcript_unverified=trans,
    source_limitations='Additional decoded images only. No audio input or diarization. Same ASR, not corrected.',sampling='Actual source frame timestamps; ~4fps for action; ~2fps or ~4fps for speaker/context; max side960')
  batch=dict(key=key,payload=payload,images=[f['path'] for f in selected]);save(OUT/'inputs'/f'{key}.json',batch);all_batches.append(key)
 save(OUT/'batches.json',all_batches)
 save(OUT/'protocol.json',dict(targets=99,batches=len(all_batches),model='gpt-6.1-terra',reasoning_effort='medium',
  billing='ChatGPT-authenticated Codex CLI',one_followup_per_item=True,audio_or_diarization_added=False,
  success_definition='AI-resolved candidate with same claim, new image evidence, no remaining uncertainty; not human-confirmed accuracy',
  source_video_sha256=sha(video),reason_codes=CODES))
 print('Prepared',len(items),'items',len(all_batches),'batches',flush=True)

def run_batch(key):
 b=read(OUT/'inputs'/f'{key}.json')
 r=invoke('gpt-6.1-terra','resolve-'+key,PROMPT,b['payload'],[Path(x) for x in b['images']],SCHEMA,
   output_dir=OUT/'private',reasoning_effort='medium',timeout_seconds=900)
 if r is None:raise RuntimeError('Failed model call '+key)
 expected={x['id'] for x in b['payload']['targets']};assert len(r['items'])==len(expected) and {x['id'] for x in r['items']}==expected
 for x in r['items']:
  assert set(x['new_evidence_ids'])<=set(b['payload']['frames_sec'])
  x['effective_decision']=x['decision']
  if x['decision']=='resolved' and (not x['new_evidence_ids'] or not x['new_evidence_explanation'] or x['claim_scope']!='same_information' or x['remaining_uncertainty'] or x['actor_id']=='UNKNOWN'):
   x['effective_decision']='partial';x['policy_note']='Resolution gate failed; preserve for human review'
 save(OUT/'results'/f'{key}.json',r)

def report():
 originals=read(OUT/'original_99.json');byid={x['id']:x for x in originals};resolved=[];human=[];counts=Counter();reason=Counter();usage=Counter();calls=[]
 for p in (OUT/'results').glob('*.json'):
  for x in read(p)['items']:
   counts[x['effective_decision']]+=1;reason.update(x['reason_codes'])
   (resolved if x['effective_decision']=='resolved' else human).append(dict(original=byid[x['id']],revision=x,batch=p.stem))
 done={x['original']['id'] for x in resolved+human}
 for x in originals:
  if x['id'] not in done:human.append(dict(original=x,revision=None,batch='pending_or_failed'))
 for p in (OUT/'private/calls').glob('*/*/record.json'):
  rec=read(p);assert fingerprint(read(p.with_name('request.json')))==rec['request_sha256']
  assert not rec['execution']['api_key_client']
  calls.append(dict(key=rec['key'],status=rec['status'],usage=rec.get('usage'),error=rec.get('error')))
  for f in p.parent.glob('attempt-*.json'):
   for u in read(f).get('usage',[]):usage.update({k:v for k,v in u.items() if type(v)==int})
 for p,h in read(OUT/'source_hashes.json').items():assert sha(p)==h
 save(OUT/'resolved_candidates.json',resolved);save(OUT/'human_review.json',human)
 summary=dict(total=99,processed=len(done),ai_resolved_candidates=len(resolved),human_review=len(human),decisions=dict(counts),reason_counts=dict(reason),
  usage=dict(usage),additional_tokens=usage['input_tokens']+usage['output_tokens'],calls=calls,originals_unchanged=True,human_verified=False)
 save(OUT/'summary.json',summary)
 for name,rows in [('HUMAN_REVIEW.md',human),('AI_RESOLVED.md',resolved)]:
  lines=['# '+('인간 검수 잔여 목록' if name.startswith('HUMAN') else 'AI 해결 후보 — 인간 정확성 검증 아님'),'']
  for row in sorted(rows,key=lambda z:z['original']['id']):
   old=row['original'];new=row['revision'];lines += [f"## {old['id']}",'- 원래 내용: '+old['content'],'- 원래 모호 사유: '+old['uncertainty'],'- 원래 근거 구간: '+str(old['support_intervals'])]
   if new:lines+=['- 분류: '+', '.join(new['reason_codes']),'- 결과: '+new['effective_decision'],'- 수정안: '+new['content'], '- 발화자/행위자: '+new['actor_id'], '- 추가 근거: '+', '.join(new['new_evidence_ids'])+' / '+new['new_evidence_explanation'],'- 남은 문제: '+new['remaining_uncertainty'],'- 인간 확인 사항: '+new['human_check'],f"- [입력 시각 및 화면 경로](inputs/{row['batch']}.json)"]
   lines+=['']
  (OUT/name).write_text('\n'.join(lines)+'\n',encoding='utf-8')
 print(json.dumps({k:v for k,v in summary.items() if k!='calls'},ensure_ascii=False),flush=True)

if __name__=='__main__':
 prepare();errors=[]
 with ThreadPoolExecutor(max_workers=2) as pool:
  pending={pool.submit(run_batch,k):k for k in read(OUT/'batches.json')}
  for f in as_completed(pending):
   try:f.result()
   except Exception as e:errors.append(dict(batch=pending[f],error=str(e)))
   save(OUT/'progress.json',dict(completed_results=len(list((OUT/'results').glob('*.json'))),total=len(pending),errors=errors))
 save(OUT/'errors.json',errors);report()
