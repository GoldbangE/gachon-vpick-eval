# 비공개 입력과 출력 계약

공개 코드만으로 내부 본편을 처리할 수는 없다. 아래 파일은 **실행자의 로컬 작업공간**에 준비한다. 실제 영상·전사·추출문·검수 판정을 이 코드 묶음이나 공개 저장소에 넣지 않는다. 아래 JSON은 필드 안내를 위한 가상 값이다.

## 1. 본편 목록과 도구

`actual/experiment_records/common_exam_generation_luna_20261206_v1/inventory.json`의 `rows`를 주 실행기가 읽는다. 현재 실행기는 `excluded=false`인 행이 87개인지 확인한다. `group`은 출력 키, `path`는 실행자 컴퓨터의 실제 영상 경로다.

```json
{
  "rows": [
    {"group": "example-longform", "path": "D:/private/example.mp4", "duration_sec": 120.0, "excluded": false}
  ]
}
```

이 한 행은 형식 예시이며 현재 배치의 87편 조건을 통과하는 실행 입력은 아니다. `actual/tmp/final_media_20261125/bin/ffmpeg.exe`와 `actual/tmp/mentoring_analysis/model_small`에도 각각 FFmpeg 실행 파일과 로컬 faster-whisper small 모델이 필요하다. Python에는 `faster-whisper`, `numpy`를 설치한다. 영상에 음성 스트림이 없으면 전사 항목은 비어 있을 수 있다.

현재 주 실행기는 특정 파일럿 본편의 기존 성공 결과를 재사용하는 경로가 있다. 해당 본편이 목록에 있다면 `actual/experiment_records/structured_video_extraction_20261206_v1/` 및 `actual/experiment_records/uncertainty_resolution_20261206_v1/`의 비공개 기존 결과도 필요하다. 이 경로는 원본 실행 코드의 운영 이력을 보존한 것이며 새로운 본편의 일반 추출 방식은 아니다.

## 2. 추출 중간 결과

주 실행기의 기본 출력은 `actual/experiment_records/full_video_extraction_20261206_v1/`이다. `manifest.json`은 입력 목록, `protocol.json`은 최초 고정 설정, `process.json`은 현재 실행 인자, `progress.json`은 영상별 진행을 담는다. 최초 `protocol.json`의 청구·병렬 수 문구만으로 나중 실행의 실제 전송 경로나 병렬 수를 단정하지 않는다. `videos/<group>/inputs/`, `extractions/`, `followups/`, `routing.json`, `automatic_records.json`, `ai_resolved_candidates.json`, `human_review.json`, `deferred_frame_review.json`은 실제 내용이 들어 있는 비공개 자료다.

`human_review.json`은 이름과 달리 **검수로 보내는 대상**을 포함한다. 이것만으로 개별 인간 확인이 완료됐다는 뜻이 아니다. 호출 원문·모델 응답·사용량은 `videos/<group>/private/calls/`에 기록된다.

## 3. 보강과 개별 검수 입력

적응형 화면에서 지연된 `FRAME_GAP` 항목은 `sol_frame_gap_review.py`가 읽는다. 원본 실행기는 `full_video_extraction_20261206_v1/batch_timeout_retry_result.json`이라는 배치 종료 기록을 기다린다. 따라서 README의 Sol 명령은 해당 종료 기록이 준비된 작업공간에서만 실행한다. 추가 검사 결과는 `sol_high_frame_review/results/`에 저장된다.

`prepare_human_review.py`는 추출 결과 외에 `full_video_extraction_20261206_v1/caption_preference_v1/dual_evidence.json`을 읽어 전사·자막을 분리한 검수 자료를 만든다. 출력 `human_review_preprocess_v1/human_review_windows.json`은 검수할 위치와 사유를 묶는다. `human_priority`는 사람이 봐야 할 목록일 뿐 완료된 판정이 아니다. 사람이 확인한 경우에는 `video`·`record_id`와 채택 내용·출처·제외 여부 등을 별도 판정 결과에 남긴다.

## 4. 최종 정제의 판정 파일

`build.py`의 **필수** 판정 입력은 `actual/experiment_records/remaining_fact_scope_review_20261206_v1/all_remaining_review_records.json`이다. 이는 추출 기록의 각 `(video, record_id)`에 대한 범위 판정을 담는다. 형식상 주요 필드는 `video`, `record_id`, `effective_decision`, `sources`, `correction`이다. `correction`에는 `kept_claims`, `remaining_uncertainty`, `exam_exclusions`가 있으며, 각 유지 주장은 `source_ref`, `text`, `claim_kind`, `source_quote`를 통해 출처를 가리킨다. 파일명과 필드 형식만으로 그 판정을 사람이 직접 했는지 알 수 없다.

`build.py`는 다음 **있으면 반영하는** 비공개 결과도 읽는다.

| 결과 | 입력 경로의 끝부분 | 역할 |
| --- | --- | --- |
| 화면에서 확인한 주장 범위 | `visual_scope_review_policy_v1/effective_records.json` | 관찰된 범위만 남김 |
| 화면 부족 보강의 잔여 모호함 | `frame_gap_review_policy_v1/retained_with_uncertainty.json` | 확인된 내용과 남은 불확실성 반영 |
| 인물·대상 범위 판정 | `human_review_entity_scope_v1/entity_decisions.json` | 인물 연결 상태 보존 |
| 구간 경계 판정 | `boundary_context_sol_side_20261206_v1/combined_corrections.json`, `boundary_cut_extended_20261206_v1/combined_corrections.json` | 구간 밖 문맥 의존과 수정문 반영 |
| 전사·자막 판정 | `transcript_conflict_audit_v1/` 아래 코드에 열거한 결과 | 전사 유지, 자막 채택 또는 두 출처 병기 |
| 개별 사람 판정 | 같은 전사 감사 폴더의 `human_viewer/`·`sol_human_viewer/`·`terra_human_viewer/` 결과 | 실제 저장된 채택 문구·제외 결정을 반영 |

이 결과를 만드는 내부 검수 과정과 개별 사례 자료는 공개하지 않는다. `build.py`가 이 파일들을 **읽어 반영**하는 것과 `build.py`가 판정을 스스로 생성하는 것은 다르다. 누락된 선택 입력은 반영하지 않으며, 필수 범위 판정 파일이 없으면 실행할 수 없다. 검수 대기·AI 후보·사람 판정은 출처를 섞어 부르지 않는다.

## 5. 최종 출력

`actual/experiment_records/concise_information_20261206_v1/videos/<group>.json`에 본편별 `records`, `persons`, `scenes`, `relations`가 저장된다. `records`는 `content`, `claims`, `source`, `verification`을 분리한다. `index.json`은 본편 목록, `source_hashes.json`은 사용한 입력 파일 해시, `changes.json`은 표현 변경 내역이다. `normalize.py`는 문구를 읽기 쉽게 바꾸지만 새 영상 근거를 확인하지 않는다. 전체 출력도 비공개다.
