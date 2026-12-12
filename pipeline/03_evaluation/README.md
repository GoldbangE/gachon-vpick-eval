# 3. 공통 시험지 기반 영상 평가 실행 코드

이 폴더는 **평가용으로 확정된 본편 시험지와 롱폼 추출 기록**을 로컬에서 받아 평가한다. 영상, 추출 기록, 시험지, API 키, 실제 응답 파일은 저장소에 포함하지 않는다. [앞 단계의 추출](../01_extraction/README.md)과 [시험지 생성](../02_exam_generation/README.md)은 별도 과정이다.

실행자는 API 모델을 `--model`로 선택한다. 로컬 점검에서는 `gpt-6.1-terra`, `medium`으로 실제 API 호출과 보고서 생성까지 확인했다. 다른 모델을 선택해도 입력과 채점 규칙은 같고, 모델·추론 수준이 바뀌면 별도의 출력 폴더가 필요하다.

## 입력

`prepare.py`는 다음 로컬 파일을 받는다. [공개 구간 자료](../../data/README.md)에서 참조 시각과 자체 생성기 후보를 조회할 수 있다. 본편 기록과 시험지는 별도로 준비한다.

| 인자 | 필요한 형식 |
| --- | --- |
| `--source-dir` | `<본편 ID>.json`: 1단계의 정리된 본편 정보 기록. `video_id`, `duration_sec`, `records`가 필요하다. |
| `--exam-dir` | `finality.json`에 `status: final_for_evaluation`이 표시된 시험지 폴더와 `mcq_items/videos/<본편 ID>/items.json`. 데이터셋 확정 여부와 문항별 인간 검수 여부는 구분한다. |
| `--candidate-csv` | `youtube_id`, `shortform_id`, `segments_ms` 열이 있는 후보 구간 CSV. 자체 생성기는 [구간 SQL에서 한 버전·한 회차만 내보내서](../../data/README.md#평가용-csv-저장) 사용한다. |
| `--reference-pairs-csv` | `slot`, `short_id`, `long_id` 열이 있는 참조 연결 CSV. |
| `--reference-spans-csv` | `slot`, `span_index`, `long_start_s`, `long_end_s` 열이 있는 참조 세부 구간 CSV. |

`finality.json`에는 `status`, `videos`, `included_questions`가 필요하다. `status`는 `final_for_evaluation`이며 나머지 두 값은 시험지 파일의 실제 본편 수와 문항 수다. 데이터셋을 평가용으로 확정할 때 로컬에서 작성한다. 문항별 `human_review_complete`가 거짓이어도 데이터셋의 최종 사용 상태와는 구별해 기록한다.

`prepare.py`는 문항을 생성하지 않는다. 영상별 공통 시험지, 각 쇼츠 구간에서 확인 가능한 본편 기록, 선택 사유를 로컬 `--out`에 동결한다. 내용 근거가 구간 경계에 걸치거나 순서가 뒤집히는 경우 기존 [구간 선택 규칙](segments.py)에 따라 제외한다. 시험지와 정답표를 보고 기록을 선택하지 않는다.

## 실행

Python 3.11 이상과 `OPENAI_API_KEY`가 필요하다. 키는 환경 변수 또는 로컬 `.env`의 `OPENAI_API_KEY=...`로 지정한다. 키 파일과 출력 폴더를 저장소에 추가하지 않는다.

아래의 대문자 경로는 **실제 로컬 경로로 교체**한다. `--model`에는 계정에서 사용할 수 있는 API 모델 ID를 입력한다.

```powershell
python prepare.py --source-dir SOURCE_DIR --exam-dir EXAM_DIR --candidate-csv CANDIDATES_CSV --reference-pairs-csv REFERENCE_PAIRS_CSV --reference-spans-csv REFERENCE_SPANS_CSV --out PRIVATE_INPUT_DIR
python evaluate.py prepare --input-root PRIVATE_INPUT_DIR --out PRIVATE_RESULT_DIR --model MODEL_ID --reasoning-effort medium
python evaluate.py run --input-root PRIVATE_INPUT_DIR --out PRIVATE_RESULT_DIR --model MODEL_ID --reasoning-effort medium --workers 2
python evaluate.py report --input-root PRIVATE_INPUT_DIR --out PRIVATE_RESULT_DIR --model MODEL_ID --reasoning-effort medium
```

`--env-file`로 키 파일을 지정할 수도 있다. `run`은 기본적으로 준비된 모든 쇼츠를 처리하며, 소규모 기능 점검에는 `--max-calls N`으로 처리 대상 쇼츠를 앞에서부터 제한한다. 실패한 응답은 오답이나 `U`로 바꾸지 않는다. 이미 저장한 응답은 모델·추론 수준·프롬프트·스키마·시험지·쇼츠 입력이 같을 때만 재사용한다.

## 풀이와 점수

쇼츠 한 편에 대응하는 본편 텍스트와 **같은 본편의 공통 시험지 전체**를 한 API 호출에 제공한다. 모델은 문항 ID·질문·A–E 선택지만 받으며 정답표와 출제 근거는 받지 않는다. A–E 또는 `U`를 선택하고 근거 기록 번호를 남긴다. 기록 번호는 진단용이고 점수 계산에는 사용하지 않는다. 실제 지시문은 [`evaluate.py`](evaluate.py)의 `PROMPT`와 [PROMPTS.md](PROMPTS.md)에 있다.

코드는 각 쇼츠가 정답표와 일치시킨 문항 ID 집합을 만든다. 같은 본편의 모든 참조와 모든 후보를 각각 비교한다.

```text
쌍별 점수 = |참조 정답 ID ∩ 후보 정답 ID| / |참조 정답 ID ∪ 후보 정답 ID|
본편 점수 = 각 참조에서 가장 높은 후보 점수의 평균
전체 점수 = 완료된 본편 점수의 단순 평균
```

합집합이 비면 쌍별 점수를 산출하지 않는다. 참조나 후보가 없거나 입력·응답이 누락되면 본편을 미완료로 두고 이유를 기록한다. `report.json`에는 쌍별 결과, 참조별 최고 후보, 본편별 점수, 완료 본편 수가 들어간다. 이 점수는 **고정 시험지와 제공된 추출 텍스트에서 관측된 내용의 겹침**이다. 영상 전체 정보의 정확한 IoU나 재미 평가는 아니다.

## 확인과 공개 범위

```powershell
python -m unittest discover -s . -p "test_*.py" -v
```

테스트는 코드 안의 작은 값만 사용하며 API를 호출하지 않는다. 업로드 전에 로컬 비공개 자료로 입력 준비→API 풀이→집계까지 실제 실행했다. 사용자가 해당 시험지 묶음을 현재 평가용 최종 데이터셋으로 확정했다. 문항 파일의 과거 `draft`와 `human_review_complete: false`는 생성·개별 검수 이력이며 데이터셋의 최종 사용 상태와 별개다. 실제 실행 성공만으로 문항 품질이나 평가 성능이 입증되지는 않는다.

`prepare.py`와 `segments.py`는 실제 사용한 `judge/full_text_cli_eval.py`의 입력 준비부와 `judge/segment_text_input.py`를 일반화했다. `evaluate.py`는 실제 `judge/terra_batch_full_exam_all.py`의 전체 시험 풀이·정답 집합 계산을 API 호출에 맞춰 새로 작성했다. 과거 Luna 단일문항 풀이와 근거 완전포함 자동정답은 포함하지 않는다.
