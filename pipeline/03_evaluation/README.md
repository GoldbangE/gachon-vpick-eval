# 3단계 · 시간 IoU, 정보 IoU와 하이브리드 평가

[전체 구조](../../README.md) · [구조적 타당성 증명과 반례](STRUCTURAL_VALIDITY.md) · [데이터셋 구성과 파일 형식](../../DATASET.md) · [지시문](PROMPTS.md) · [계산 코드](metrics.py)

![참조와 후보의 입력 선택부터 쌍별 문항 제한 및 지표별 집계까지](pipeline.svg)

## 1. 오프라인 예제

아래 명령은 모두 **저장소 루트**에서 Python 3.11 이상으로 실행한다. 표준 라이브러리만 사용한다.

```sh
python pipeline/03_evaluation/demo.py
python pipeline/03_evaluation/demo.py --ranked
python -m unittest discover -s pipeline/03_evaluation -v
```

첫 예제의 참조는 본편 0~6초, 후보는 4~10초다. 질문 Q1의 출제 근거는 1~2초이고, 같은 사실이 8~9초에 다시 등장한다. 모의 답안에서 참조는 Q1·Q2를, 후보는 Q1·Q3을 맞힌다.

| 지표 | 계산 | 값 |
| --- | --- | ---: |
| 시간 IoU | 두 구간이 공유하는 2초를 합집합 10초로 나눈다. | 0.2 |
| 정보 IoU | 공통 정답 1개를 한쪽이라도 맞힌 3개로 나눈다. | 1/3 |
| 하이브리드 | 공유 2초에 참조 전용 4초 × 1/2, 후보 전용 4초 × 0을 더해 10초로 나눈다. | 0.4 |

## 2. 쇼츠별 풀이와 쌍별 문항 범위

1. **기록 선택.** [segments.py](segments.py)가 세부 구간을 재생 순서대로 읽는다. 바로 이어진 구간만 연결하고, 근거가 경계에 걸치거나 순서가 바뀌거나 외부 문맥에 의존하는 기록은 제외한다. 이 단계에서 질문과 정답표는 사용하지 않는다.
2. **문항 연결.** 문항의 출제 근거 중 하나 이상의 기록 ID가 쇼츠의 선택된 기록에 있으면 해당 쇼츠에 문항을 연결한다. 참조와 후보에 연결된 문항을 합친 집합을 해당 쌍의 채점 범위 P로 정한다.
3. **풀이.** 참조는 본편 공통 시험지 전체를 푼다. 후보는 같은 본편의 모든 참조와 비교할 때 필요한 문항을 모아 한 번에 푼다. 각 호출에는 자신의 쇼츠 기록과 질문·선택지만 넣는다. 다른 쇼츠의 기록과 답안, 정답표, 출제 근거 ID는 보내지 않는다.
4. **채점.** 코드가 정답표와 대조한 뒤 두 정답 집합을 각각 P로 제한한다. 다른 참조 때문에 후보가 추가로 푼 문항은 해당 쌍의 점수에 섞이지 않는다. 근거 번호는 형식 검사와 진단에 사용한다.

## 3. 지표 정의

**정보 IoU의 해석.** 정보와 문항이 일대일로 대응하고 각 숏폼에서 전달한 정보만 빠짐없이 정답으로 관측된다고 가정한다. P 안에서 정보 합집합이 비어 있지 않으면 정답 집합의 IoU는 그 범위의 정보 IoU와 같다. 두 숏폼이 전달한 모든 정보의 문항이 P에 포함되면 전체 정보에 대해서도 동치가 성립한다. [증명과 적용 조건](STRUCTURAL_VALIDITY.md#2-정보-iou와-정답-집합-iou의-조건부-동치)

동일한 본편 시간축에서 구간을 합치고 중복 시간을 한 번만 센다. A는 참조에만 있는 구간, B는 양쪽이 공유하는 구간, C는 후보에만 있는 구간이다. 길이는 각각 a, b, c초다. R과 V는 P에 제한한 참조와 후보의 정답 문항 ID 집합이다.

- **시간 IoU** = b / (a + b + c)
- **정보 IoU** = J(R, V)
- **하이브리드** · b > 0이면 (b + a × J(`R_A`, V) + c × J(`V_C`, R)) / (a + b + c), b = 0이면 J(R, V)

J는 두 집합의 교집합 크기를 합집합 크기로 나눈 값이다. 정답 집합의 합집합이 비면 운영 규칙상 0점이다. `R_A`는 R 중 출제 근거의 **모든 시각**이 A에 포함되는 문항, `V_C`는 V 중 모든 근거가 C에 포함되는 문항이다. 한 시점의 프레임은 구간 시작을 포함하고 끝을 제외한다.

겹치는 시간이 없으면 P에 제한한 정답 집합을 그대로 비교한다. 원본 구간이 완전히 같으면 시간 IoU와 하이브리드는 1이다. 공통 시간이 있을 때 두 가산항의 합은 0 이상 a + c 이하다. 두 경우 모두 **시간 IoU ≤ 하이브리드 ≤ 1**이다. 다만 후보에 무관한 구간을 더해도 하이브리드가 오를 수 있다. [보장 범위와 계산 반례](STRUCTURAL_VALIDITY.md#4-시간-iou와-하이브리드의-보장-범위)

### 예외와 집계

- **선택된 기록 또는 요청할 문항이 0개**이면 호출하지 않고 정답 집합을 공집합으로 둔다. 후보의 원본 구간은 시간 계산에 유지한다. 순위 비교에서 참조 자체의 기록이 비면 해당 본편을 비교 대상에서 제외한다.
- **필요한 응답이 누락된 경우** 해당 본편을 미완료로 두고 평균에서 제외한다. 모델 호출 실패를 U 또는 0점으로 바꾸지 않는다. 잘못된 구간·문항 ID·입력 해시는 오류로 처리한다.
- **후보 수 통제.** `--generator-csv`가 있으면 각 본편·버전·회차의 생성 후보 수 k에 맞춰 VPICK의 사전 순위 1~k를 선택한다. 실험에서는 k가 5~8이었다. 버전·회차 조합이 빠졌거나 한 회차라도 VPICK 후보가 부족하면 해당 본편 전체를 제외한다. 순위 가중치는 없다.
- **평균 순서.** 각 지표에서 참조마다 최고 후보를 따로 찾고, 참조 평균으로 한 본편의 회차 점수를 구한다. 같은 버전의 회차를 본편 안에서 평균한 뒤 본편별 동일 가중 평균을 구한다. 비교 생성기 없이 실행하면 각 본편의 모든 입력 후보를 대상으로 집계한다.

## 4. 직접 준비한 자료로 실행하기

[데이터셋 안내](../../DATASET.md)에 따라 로컬 폴더를 준비한다. [공개 구간 자료](../../data/README.md)에서 참조 시각과 자체 생성기 후보를 내보낼 수 있다. 본편 기록과 시험지는 따로 준비한다. 아래 명령은 PowerShell 예시다. 실제 파일은 공개 저장소 밖에 둔다. 준비와 집계에는 API 키가 필요 없다.

```powershell
$base = "../vpick-private"
$code = "pipeline/03_evaluation"
python "$code/prepare.py" --source-dir "$base/source" --exam-dir "$base/exam" --candidate-csv "$base/candidates.csv" --reference-pairs-csv "$base/reference/pairs.csv" --reference-spans-csv "$base/reference/verified_spans.csv" --generator-csv "$base/generator.csv" --out "$base/prepared"
$model = "MODEL_ID"
python "$code/evaluate.py" prepare --input-root "$base/prepared" --out "$base/results" --model $model --reasoning-effort medium
```

`MODEL_ID`를 사용할 수 있는 모델 ID로 바꾼다. 실제 비교에서는 GPT-6.1 Terra, medium을 사용했다. VPICK과 비교하려면 [전체 생성기 CSV](../../data/README.md#평가용-csv-저장)를 `$base/generator.csv`로 저장하고, 순위를 포함한 별도 VPICK 후보를 `$base/candidates.csv`로 준비한다. 단독 평가에는 `--generator-csv`를 생략한다. 자체 생성기를 단독 평가할 때는 한 버전·한 회차만 골라 `--candidate-csv`에 전달한다. 회차가 섞이면 후보 ID가 중복될 수 있다. 일부 본편만 준비하려면 `prepare.py`에서 `--video-id`를 반복 지정한다. 시험지 폴더는 `finality.json`의 사용 상태가 `final_for_evaluation`이어야 한다.

`prepare.py`가 시험지·구간·기록 선택 내역을 만들고 `evaluate.py prepare`가 모델과 요청 문항을 고정한다. `planned_calls`와 제외 사유를 확인한 뒤 실행한다. 아래 **run은 실제 API로 로컬 기록과 질문을 전송하며 비용이 발생할 수 있다.** 이용 조건이 허용하는 입력만 사용한다.

```powershell
python "$code/evaluate.py" run --input-root "$base/prepared" --out "$base/results" --model $model --reasoning-effort medium --env-file "$base/.env" --workers 2
python "$code/evaluate.py" report --input-root "$base/prepared" --out "$base/results" --model $model --reasoning-effort medium
```

`OPENAI_API_KEY` 환경 변수를 사용하면 `--env-file`을 생략한다. 경로를 지정하지 않은 `.env`는 자동으로 읽지 않는다. `--max-calls N`은 이번 실행에서 앞쪽 N개 작업만 선택하며 캐시된 작업도 포함한다. 재개할 때는 제한을 제거한다. 모델·추론 수준·프롬프트·스키마·입력·요청 문항이 바뀌면 새 결과 폴더를 쓴다.

| 출력 | 확인할 내용 |
| --- | --- |
| `prepared/manifest.json` | 본편, 입력 해시, 쇼츠별 연결 문항과 세부 구간, 회차별 후보, 제외 사유 |
| `prepared/audits/` | 기록별 판정과 구간 끝 보정 이력 |
| `results/plan.json` | 호출할 문항 ID, 모델·프롬프트·시험지 해시, 호출 계획 |
| `results/report.json` | `completed_longforms`, `total_longforms`, `excluded`, 완료 본편의 `mean_scores`, 본편별 `pair_scores`와 순위 비교의 `rounds` |

과거의 전체 시험지 평가가 필요하면 `prepare.py --full-exam`을 사용한다. 이 모드는 빈 입력을 미완료로 처리하고 정답 합집합이 빈 쌍은 점수를 내지 않는다. 이전 `prepared_common_exam_v1` 입력도 같은 방식으로 읽는다. 기본값인 `pair_union_v2`와 결과 폴더를 분리한다.

### Codex CLI로 풀이하기

위 예시의 `prepare.py`로 입력을 만든 뒤, 환경 변수나 API 키 파일 대신 로그인된 Codex CLI를 쓸 수 있다. `$base`, `$code`, `$model`은 위와 같이 설정한다. 세 명령에 같은 실행 방식을 지정한다.

```powershell
python "$code/evaluate.py" prepare --input-root "$base/prepared" --out "$base/results-cli" --backend codex --model $model
python "$code/evaluate.py" run --input-root "$base/prepared" --out "$base/results-cli" --backend codex --model $model --workers 2
python "$code/evaluate.py" report --input-root "$base/prepared" --out "$base/results-cli" --backend codex --model $model
```

[모델 호출 코드](../model_api.py)는 각 요청을 독립된 임시 세션으로 실행한다. CLI에도 입력이 전송되며 계정 사용량이 발생한다. 실행 방식이 바뀌면 기존 응답을 재사용하지 않는다. [창펀 조리 예제](../../README.md)는 실제 CLI로 영상의 내용 추출부터 풀이까지 확인한 예다.

## 5. 검증 범위

[구조 검증 테스트](test_structural_validity.py)는 네 정보의 집합과 채점 범위 4,096가지 조합, 네 문항의 답안 6,561쌍과 반례를 확인한다. 위 1절의 테스트 명령에 포함된다. [검사별 가정과 과거 검산 수치](STRUCTURAL_VALIDITY.md#5-직접-검산하기)에서 증명과 구현 검사의 범위를 확인할 수 있다.

최종 실험의 저장 답안을 로컬에서 다시 채점해 비교쌍 2,000개와 본편·버전·회차 집계 912건을 대조했다. 공개 실행기는 새 입력으로 같은 계산 절차를 적용하기 위한 코드다. 최종 실험에서는 기존 참조 답안을 재사용했으며 합성 예제는 모의 응답을 쓴다. 원 데이터와 저장 답안은 공개하지 않는다.
