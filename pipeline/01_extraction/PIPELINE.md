# 1단계 내부 파이프라인

이 문서는 [실제 코드](actual/)의 함수와 입력·출력을 따라간다. 처리 기준은 프로젝트에서 채택한 규칙이며, **사람 담당**은 실제 개별 사례 확인과 전사·자막 보정처럼 손으로 수행한 작업에만 붙인다. 검수 대상으로 분류한 사실과 검수한 사실을 구별한다.

| 차례 | 목적·담당 | 입력과 실제 처리 | 출력·확인 |
| --- | --- | --- | --- |
| 1. 입력 준비 | 코드 + 로컬 ASR | `full_video_extraction.prepare_media`가 본편 해시, 시각이 있는 화면, 미검증 전사를 만든다. `frames`는 마지막 화면을 포함한다. | `tmp/full_extract_v1/<group>/input.json`, `transcript.json`, 화면 manifest. 영상 해시와 화면 파일 존재 여부를 검사한다. |
| 2. 내용 추출 | Terra medium | `process`가 구간의 중심 시각과 앞뒤 2초 문맥, 프레임 시각, 겹치는 전사, 이전 인물 목록을 넣는다. `PROMPT`와 `SCHEMA`로 `persons/scenes/records/relations/input_limitations`를 받는다. | `extractions/<chunk>.json`. `validate_format`과 `validate_extraction`이 필드·ID·구간 형식을 검사한다. 이 검사는 의미 정확성 검사가 아니다. |
| 3. 보강 대상 분류 | 코드 | `route`는 `uncertain`, 시각으로 확인 가능한 질문, 허용된 사유 태그를 모두 요구한다. 적응형 화면에서 `FRAME_GAP`은 별도 대기 목록으로 뺀다. | `routing.json`, `deferred_frame_review.json`. 전사·화자 확인만 필요한 항목을 화면 보강 성공으로 처리하지 않는다. |
| 4. 일반 화면 보강 | Terra medium | `process`가 대상 주변을 최대 변 960px, 기본 2fps 또는 `FRAME_GAP` 4fps로 다시 추출한다. 약 100장을 넘으면 간격을 넓히고 실제 R ID를 붙인다. | `followups/*.json`, `ai_resolved_candidates.json`, `human_review.json`. 새 근거 ID·설명·정보 범위를 확인하며 조건 부족 시 `partial`로 낮춘다. |
| 5. 지연된 화면 부족 보강 | Sol high | `sol_frame_gap_review.plan/prepare/review`가 적응형 추출의 `FRAME_GAP` 대상을 인접 화면으로 검사한다. 대상당 최대 20장, 호출당 최대 60장이다. | `sol_high_frame_review/results/*.json`. 허용된 N ID인지와 해결 조건을 검사하고, 해결되지 않은 사실을 그대로 확정하지 않는다. 이 실행기는 당시 배치 종료 기록을 기다리는 운영 코드다. |
| 6. 개별 검수 준비 | 코드 | `prepare_human_review`가 추가 화면 결과와 전사·자막을 묶어 검수 구간과 사유를 정리한다. `SPEAKER_UNKNOWN`은 화자 불명으로 유지할 수 있고, 근거가 없으면 화자 의존 질문에 사용하지 않는다. | `human_review_windows.json` 등은 **대기 목록**이다. 사람 판정으로 세지 않는다. 자막·전사 이중 근거 파일이 별도 입력으로 필요하다. |
| 7. 필요한 개별 확인 | 사람 | 해당 영상 구간·프레임·전사·자막과 모호 사유를 보고 유지, 수정, 주장 범위 축소, 보류 또는 제외를 결정한다. 발언·표기의 개별 보정도 여기에 해당한다. | `video`·`record_id`로 연결된 판정·수정 입력. 사람 확인이 실제 있었는지는 판정 출처로 확인한다. 모든 항목의 전수 인간 검수를 전제하지 않는다. |
| 8. 최종 정리 | 코드 | `build.py`가 저장된 보강·검수·범위 판정을 원래 기록에 반영한다. `normalize.py`는 표현과 진단 메모를 본문·출처·확인 상태로 나눈다. | `concise_information_20261206_v1/videos/<id>.json`, `index.json`, `source_hashes.json`, `changes.json`. `new_semantic_verification=false`; 정제 시 새 사실 판정은 하지 않는다. |

## 우리가 정한 처리 규칙

- **화자 불명**: 화면 속 인물을 전사의 화자로 단정하지 않는다. 확인이 안 되면 `UNKNOWN`을 남기며, 화자·역할을 특정해야 하는 용도로는 사용하지 않는다.
- **전사와 자막**: 출처가 다른 기록으로 보존한다. 서로 다른 표현이 있다는 사실만으로 하나를 조용히 다른 하나로 덮어쓰지 않는다. 개별 확인을 통해 채택한 문구는 별도 판정으로 남긴다.
- **모호한 사실**: 새 근거가 입증한 범위까지만 남긴다. 대상을 특정할 수 없으면 특정 사실을 빼고, 관찰 가능한 사실은 유지할 수 있다. `resolved`는 원래 정보의 모호함이 모두 해소될 때만 인정한다.
- **경계·문맥**: 앞뒤 문맥으로만 알 수 있는 내용은 근거 구간과 의존성을 기록한다. 나중에 쇼츠 구간을 잘라 쓸 때 문맥 밖의 추론을 해당 구간의 사실로 바꾸지 않는다.
- **근거 표시**: `evidence_ids`의 R은 프레임, T는 미검증 전사다. `support_intervals`는 원본 본편의 초 단위 시각이다. ID와 실제 입력의 일치 여부를 코드로 검사한다.

규칙을 정한 행위 자체는 영상별 인간 검수 단계로 계산하지 않는다. 코드 또는 AI가 규칙을 적용한 경우와, 사람이 **특정 기록**을 직접 보고 수정한 경우를 출처별로 구분한다.

## 구간·프레임·호출 단위

- 기본 분기: 약 1fps 화면, 60초 중심 구간, 양쪽 최대 2초 문맥. 마지막 구간이 5초 미만이면 앞 구간에 합친다.
- 적응형 분기: 길이가 600초를 넘는 아직 착수하지 않은 본편에 `--adaptive-frames`를 적용하면 약 600프레임을 목표로 fps를 `600/길이(초)`로 정하고 10개 구간으로 나눈다. 완료된 영상의 화면을 소급해서 바꾸지 않는다.
- 기본 화면 최대 변 480px, 일반 보강 960px. Sol 화면 부족 보강은 항목 주변에서 추가 화면을 추출한다.
- Terra 호출은 구간별 `extract-<chunk>`, 보강별 `follow-` 또는 `follow-v2-` 키를 사용한다. 모델·medium·지시·payload·이미지 해시·스키마를 묶은 요청 지문이 같을 때 성공 응답을 재사용한다. 호출마다 원문·응답·사용량과 실행 경로를 로컬에 저장한다.
- `codex_cache_runner`의 기본 경로는 신선한 임시 대화에서 도구 사용을 비활성화한 CLI 호출이다. API 슬롯을 주면 `BudgetedExtractionAPI`가 먼저 시도하고 실패하면 CLI 경로로 진행할 수 있다. 따라서 `--api-slots`는 API 전용 스위치가 아니다.

## 최종 JSON의 의미

최종 `records`의 `content`는 현재 사용 가능한 문장이고, `claims`에는 문장별 출처와 확인 상태가 분리되어 있다. `source`에는 원래 내용, 증거 ID, 시각, 반영한 검토 층을 보존한다. `verification`에는 모호함, 채택·제외·범위 제한, 출처별 상태가 있다. `persons/scenes/relations`의 표현을 정리해도 구조 요소의 내용이 새로 검수됐다고 기록하지 않는다.

`build.py`가 읽는 범위 판정 목록에는 AI 결과, 명시적 사용자 규칙, 개별 인간 판정이 섞일 수 있다. 예를 들어 `prior_human_or_user_policy`라는 내부 이름만으로 해당 행을 사람이 직접 본 기록이라고 해석하지 않는다. 실제 사람 관여 여부는 개별 판정 출처와 확인 기록을 따라간다.

## 프롬프트와 형식

| 실제 호출 | 지시·스키마 열람용 사본 |
| --- | --- |
| 본편 구간 추출 | [`production_extraction.txt`](prompts/production_extraction.txt) · [`production_extraction.schema.json`](prompts/production_extraction.schema.json) |
| 일반 화면 보강의 원래 지시 | [`visual_followup_original.txt`](prompts/visual_followup_original.txt) · [`visual_followup_original.schema.json`](prompts/visual_followup_original.schema.json) |
| R ID 오류를 보정한 일반 보강 지시 | [`visual_followup_corrected.txt`](prompts/visual_followup_corrected.txt) · 같은 보강 스키마 |
| 지연된 `FRAME_GAP` 보강 | [`deferred_frame_gap.txt`](prompts/deferred_frame_gap.txt) · [`deferred_frame_gap.schema.json`](prompts/deferred_frame_gap.schema.json) |

초기 파일럿의 기본 지시·스키마도 `prompts/base_pilot.*`에 보관했다. 실제 전체 추출은 여기에 모호 사유 규칙을 덧붙인 `production_extraction`을 쓴다. 적응형 화면을 사용할 때는 화면 간격 안내 문구가 실행 시 실제 간격으로 치환된다. 프롬프트를 바꾸려면 열람용 텍스트가 아닌 Python 상수와 요청 기록의 버전 관리를 함께 수정해야 한다.
