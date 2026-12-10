# 실제 소스 대응

원본 실험 파일은 수정하지 않았다. 이 묶음은 1단계에서 직접 호출하거나 직접 import하는 코드만 남겼다. 해시는 공개 준비 시점의 파일 식별값이며 각 과거 모델 호출 당시의 코드 해시라고 주장하지 않는다.

| 공개 파일 | 원본 파일 | 대응 |
| --- | --- | --- |
| `actual/judge/full_video_extraction.py` | `judge/full_video_extraction.py` | 실험용 의존성 import만 교체 |
| `actual/judge/structured_video_extraction.py` | `judge/structured_video_extraction.py` | 바이트 일치 |
| `actual/judge/resolve_extraction_uncertainty.py` | `judge/resolve_extraction_uncertainty.py` | 실험용 의존성 import만 교체 |
| `actual/judge/sol_frame_gap_review.py` | `judge/sol_frame_gap_review.py` | 바이트 일치 |
| `actual/judge/prepare_human_review.py` | `judge/prepare_human_review.py` | 바이트 일치 |
| `actual/judge/codex_cache_runner.py` | `judge/codex_cache_runner.py` | 실험용 의존성 import만 교체 |
| `actual/judge/extraction_format.py` | `judge/extraction_format.py` | 바이트 일치 |
| `actual/judge/extraction_api_budget.py` | `judge/extraction_api_budget.py` | 바이트 일치 |
| `actual/judge/openai_runner.py` | `judge/openai_runner.py` | 바이트 일치 |
| `actual/experiment_records/concise_information_20261206_v1/build.py` | `experiment_records/concise_information_20261206_v1/build.py` | 바이트 일치 |
| `actual/experiment_records/concise_information_20261206_v1/normalize.py` | `experiment_records/concise_information_20261206_v1/normalize.py` | 바이트 일치 |
| `actual/judge/source_hash.py` | `judge/luna_forced_choice_repeats.py` | 순수 함수만 분리 |
| `actual/judge/schema_validation.py` | `judge/codex_capability_screen.py` | 순수 함수만 분리 |

## 공개용 변경

- `full_video_extraction.py`와 `resolve_extraction_uncertainty.py`: 해시 함수 하나를 과거 루나 실험 전체 대신 `source_hash.py`에서 가져온다. 해시 알고리즘은 SHA-256으로 같다.
- `codex_cache_runner.py`: JSON 스키마 검사 함수 하나를 과거 모델 능력 검사 전체 대신 `schema_validation.py`에서 가져온다. 함수의 검사 조건은 유지했다.
- 그 밖의 8개 원본은 복사 시점 기준 바이트 일치한다. 실제 영상·검수 결과나 인증 정보는 복사하지 않았다.

## 확인 범위

구조 검사와 합성 테스트 결과는 `validation.json`에 기록한다. 내부 비공개 자료가 없으므로 전체 87편 재실행이나 의미 정확도 재현을 뜻하지 않는다.
