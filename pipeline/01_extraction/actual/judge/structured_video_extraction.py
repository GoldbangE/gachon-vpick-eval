"""Terra extraction pilot. Original video frames + ASR only, no exam or VPICK input."""
import json, math, shutil
from collections import Counter
from pathlib import Path
from codex_cache_runner import invoke, save, fingerprint
from extraction_format import validate_format

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'experiment_records/structured_video_extraction_20261206_v1'
SOURCE=ROOT/'experiment_records/common_exam_generation_prep_20261206_v2'
def read(p): return json.loads(Path(p).read_text(encoding='utf-8'))
def obj(props): return dict(type='object',properties=props,required=list(props),additionalProperties=False)
S={'type':'string'}; N={'type':'number'}
def arr(t):return dict(type='array',items=t)
E=arr(S)
SCHEMA=obj({
 'persons':arr(obj({'id':S,'visual_description':S,'identification_uncertainty':S})),
 'scenes':arr(obj({'id':S,'start_sec':N,'end_sec':N,'title':S,'context':S,'person_ids':E,'evidence_ids':E})),
 'records':arr(obj({'id':S,'scene_id':S,'type':{'type':'string','enum':['speech','action','state','onscreen_text']},
   'actor_id':S,'recipient_or_object':S,'content':S,'verbatim_if_available':S,
   'evidence_ids':E,'support_intervals':arr(obj({'start_sec':N,'end_sec':N,'reason':S})),
   'source_modality':{'type':'string','enum':['visual','transcript','onscreen_text','combined']},
   'status':{'type':'string','enum':['supported','uncertain']},'uncertainty':S,'outside_context_dependency':S})),
 'relations':arr(obj({'id':S,'record_ids':E,'type':{'type':'string','enum':['question_answer','request_response','correction','temporal','other']},
   'description':S,'evidence_ids':E,'status':{'type':'string','enum':['supported','uncertain']},'uncertainty':S})),
 'input_limitations':E})
PROMPT='''원본 본편의 내용 기록을 작성한다. 문제 출제나 영상 평가를 하지 않는다.
입력은 시각이 붙은 약 초당 1프레임 화면과 미검증 전사이다. 원음을 듣지 않았으며 전사에는 음성 화자 분리가 없다.
목표는 장면 맥락, 발언, 행동·변화, 대상·상태, 화면 속 정보, 사건 사이 관계를 구체적으로 남기는 것이다.
중요도·재미·주제 적합성을 선정하지 말고, 짧은 줄거리로 압축하지 말라. 독립적으로 확인 가능한 내용을 기록하되 같은 발생을 표현만 바꾸어 반복하지 말라. 실제 다른 시각의 반복 발언·행동은 별개로 유지한다.
기록의 근거가 core_span_sec 안에 나타나는 항목만 새로 작성한다. 주변 문맥을 써야 한다면 밖의 근거 구간을 명시하고 outside_context_dependency에 적는다. 이 추출본은 나중에 쇼츠 구간으로 잘라 쓰므로 전후 맥락의 추론을 구간 자체의 사실로 바꾸지 말라.
persons는 시각적으로 구분한 인물 ID(P01 등)와 옷차림 등 식별 특징을 쓴다. previous_person_registry는 앞 구간 인물 연결을 위한 가설이며 현재 발언/행동의 근거가 아니다. 동일 인물이 명확하면 ID 유지, 불확실하면 표시한다. 실명·나이·의도·감정을 추정하지 않는다.
화면 속 인물과 실제 발화자는 다를 수 있다. 반응 화면 위의 자막을 해당 인물의 발언으로 단정하지 말라. actor_id는 화면/전사만으로 신뢰할 수 없으면 UNKNOWN으로 하고 uncertainty를 적는다. 이 ID는 음성 화자 분리 결과가 아니다.
scenes에는 장소·인물·사건 흐름을 중립적으로 적고 scene_id는 chunk 접두사로 시작한다.
records는 한 사실/발언/행동 단위. 부정·조건·금액·수량·대상을 보존한다. 발언은 가능하면 원문도 적는다. 인사·정적 배경도 사실이면 기록하되 중요성을 판정하지 않는다. 화면 정보는 자막/표/수치 중 의미 있는 읽을 수 있는 내용만 기록하고 반복된 고정 로고는 계속 복제하지 않는다.
모든 기록은 R/T 근거 ID와 support_intervals를 가진다. 프레임 1장이 행동 전 과정을 입증하지 않으면 불확실성을 남긴다. 여러 구간이 함께 필요하면 구간들을 모두 기록한다. 시각은 원본 기준 초이며 프레임 시각/전사 범위를 이용한다. 충분한 근거 범위를 추측으로 확정하지 않는다.
relations는 실제 기록 ID를 연결한다. 질문-대답, 요구-대응, 오해-정정, 명시적 선후를 기록하되 인과·의도를 추측하지 않는다.
screen text와 전사가 충돌하면 조용히 교정하지 말고 그대로 구분하고 불확실성을 적는다. 해당 종류의 근거가 없으면 억지로 채우지 않는다.
사람이 원본을 보며 검수할 초안이며 supported는 인간 확인 완료라는 뜻이 아니다. JSON 스키마를 따른다.'''

def main():
 OUT.mkdir(parents=True,exist_ok=True)
 full=read(SOURCE/'media/L/input.json'); duration=full['payload']['duration_sec']
 save(OUT/'protocol.json',dict(model='gpt-6.1-terra',reasoning_effort='medium',source='KjLXdBViduo',duration_sec=duration,
   frames=len(full['images']),frame_interval='approximately 1 second plus last',transcript='existing unverified ASR, unchanged',
   audio_diarization_performed=False,human_verified=False,billing='ChatGPT-authenticated Codex CLI',
   question_generation=False,vpick_inputs=False,planned_calls=5))
 save(OUT/'prompt.json',{'prompt':PROMPT});save(OUT/'schema.json',SCHEMA)
 shutil.copy2(__file__,OUT/'runner_snapshot.py')
 registry=[]; results=[]
 for i in range(5):
  start=i*60;end=duration if i==4 else start+60;lo=max(0,start-2);hi=min(duration,end+2)
  frames={k:t for k,t in full['payload']['frames_sec'].items() if lo<=t<=hi}
  images=[p for (k,t),p in zip(full['payload']['frames_sec'].items(),full['images']) if k in frames]
  trans={k:v for k,v in full['payload']['transcript_unverified'].items() if v[1]>lo and v[0]<hi}
  key=f'L{i+1:02d}'
  payload=dict(chunk_id=key,core_span_sec=[start,end],frames_sec=frames,transcript_unverified=trans,previous_person_registry=registry)
  save(OUT/'inputs'/f'{key}.json',dict(payload=payload,images=images))
  result=invoke('gpt-6.1-terra','extract-'+key,PROMPT,payload,[Path(x) for x in images],SCHEMA,
       output_dir=OUT/'private',reasoning_effort='medium',timeout_seconds=900)
  if result is None:
   save(OUT/'progress.json',dict(completed=len(results),failed=key));report();raise RuntimeError('See preserved failed call '+key)
  validate_format(result, SCHEMA)
  ids={x['id'] for x in result['records']};sceneids={x['id'] for x in result['scenes']};ev=set(frames)|set(trans);issues=[]
  if len(ids)!=len(result['records']):issues.append('duplicate record IDs')
  for x in result['scenes']+result['records']+result['relations']:
   if not set(x['evidence_ids'])<=ev:issues.append(dict(id=x['id'],unknown_evidence=list(set(x['evidence_ids'])-ev)))
  for x in result['records']:
   if x['scene_id'] not in sceneids:issues.append(dict(id=x['id'],unknown_scene=x['scene_id']))
   if not x['evidence_ids'] or not x['support_intervals']:issues.append(dict(id=x['id'],missing_support=True))
   for v in x['support_intervals']:
    if not 0<=v['start_sec']<=v['end_sec']<=duration:issues.append(dict(id=x['id'],bad_interval=v))
  for x in result['relations']:
   if not set(x['record_ids'])<=ids:issues.append(dict(id=x['id'],unknown_record=True))
  save(OUT/'extractions'/f'{key}.json',result);save(OUT/'checks'/f'{key}.json',dict(structural_issues=issues,semantic_validity_verified=False))
  results.append(result)
  for person in result['persons']:
   if not any(x['id']==person['id'] for x in registry):registry.append(person)
  save(OUT/'progress.json',dict(completed=len(results),total=5,latest=key))
 report()

def report():
 usage=Counter();calls=[]
 for p in sorted((OUT/'private/calls').glob('*/*/record.json')):
  r=read(p);req=read(p.with_name('request.json'));assert fingerprint(req)==r['request_sha256']
  assert not r['execution']['api_key_client']
  for a in p.parent.glob('attempt-*.json'):
   d=read(a)
   for u in d.get('usage',[]):usage.update({k:v for k,v in u.items() if type(v)==int})
  calls.append(dict(key=r['key'],status=r['status'],elapsed_seconds=r['elapsed_seconds'],usage=r.get('usage'),error=r.get('error')))
 data=[read(p) for p in sorted((OUT/'extractions').glob('*.json'))];types=Counter();statuses=Counter()
 lines=['# 테라 영상 내용 추출 초안','', '인간 검수 전. 원음 기반 화자 분리 미실행. 인물/발화자 연결은 화면과 전사의 추정이며 불명확한 기록은 원본 확인 필요.','']
 for chunk in data:
  lines+=['## 장면 맥락','']
  for x in chunk['scenes']:lines += [f"- **{x['id']} {x['title']} ({x['start_sec']}–{x['end_sec']}초)**: {x['context']}"]
  lines+=['','## 세부 기록','']
  for x in chunk['records']:
   types[x['type']]+=1;statuses[x['status']]+=1
   lines += [f"### {x['id']} · {x['type']}",f"- 행위자/발화자: {x['actor_id']}; 대상: {x['recipient_or_object']}",
      '- 내용: '+x['content'],'- 원문: '+x['verbatim_if_available'],
      '- 근거: '+', '.join(x['evidence_ids'])+' / '+str(x['support_intervals']),
      '- 상태: '+x['status']+' / '+x['uncertainty'],'- 외부 맥락 의존: '+x['outside_context_dependency'],'']
  lines+=['## 사건 관계','']
  for x in chunk['relations']:lines += [f"- {x['id']} [{x['type']}] {', '.join(x['record_ids'])}: {x['description']} / {x['status']} {x['uncertainty']}"]
  lines+=['','입력 한계: '+str(chunk['input_limitations']),'']
 save(OUT/'summary.json',dict(chunks=len(data),scenes=sum(len(x['scenes']) for x in data),record_types=dict(types),statuses=dict(statuses),
  relations=sum(len(x['relations']) for x in data),usage=dict(usage),input_output_tokens=usage['input_tokens']+usage['output_tokens'],calls=calls,
  human_verified=False,audio_diarization_performed=False))
 (OUT/'REVIEW.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
 print(json.dumps(dict(chunks=len(data),record_types=dict(types),usage=dict(usage)),ensure_ascii=False),flush=True)

if __name__=='__main__':main()
