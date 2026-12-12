# 평가 데이터셋을 구성하는 방법

이 문서는 허용된 자료로 같은 구조의 평가 세트를 만드는 절차를 설명한다. 원래 실험의 영상, 추출 기록, 문항, 답안은 공개하지 않는다. 영상 접근 시점, 사람이 정한 구간 경계, 모델 출력과 검수 판단에 따라 새로 만든 데이터는 달라질 수 있다.

**사람의 검수 판단은 실행마다 달라질 수 있다.** 원본 화면의 경계, 발언·화자 보정, 질문과 정답의 수정·제외를 기록해 둔다. 같은 영상, 지시문, 모델 설정으로도 원 실험에서 사용한 문항과 점수가 그대로 만들어진다고 보장할 수 없다.

## 먼저 입력과 출력 확인하기

저장소 루트에서 아래 명령을 실행한다. `../vpick-example`은 새 폴더여야 한다. 아래의 모든 파일은 코드로 만든 가상 자료다.

```sh
python pipeline/03_evaluation/demo.py --ranked --out ../vpick-example
```

| 확인할 경로 | 역할 |
| --- | --- |
| `source/demo.json` | 본편 시각과 내용 기록 |
| `drafts/demo.json` | 출제 결과, 문항 근거와 무자료·자료 제공 풀이 결과 |
| `exam/qa_items/videos/demo/items.json` | 문항 ID와 출제 근거 기록 ID의 연결 |
| `exam/mcq_items/videos/demo/items.json` | 문항 ID, 질문, 선택지와 정답 |
| `exam/finality.json` | 시험지 사용 상태, 본편 수와 문항 수 |
| `pairs.csv`, `spans.csv` | 참조와 본편 연결, 편집 순서대로 기록한 원본 세부 구간 |
| `candidates.csv`, `generator.csv` | 기준선 후보와 비교 생성기의 회차별 후보 |
| `prepared/audits/`, `results/plan.json` | 기록별 포함·제외 사유와 쇼츠별 풀이 문항 |
| `results/report.json` | 쌍별 점수, 지표별 최고 후보, 회차와 전체 집계 |

## 0. 참조와 원본 구간

**기존 공개 시각으로 시작할 때**는 아래 명령으로 저장소의 SQL을 메모리에서 열어 3단계용 `pairs.csv`와 `verified_spans.csv`를 만든다. 출력 경로는 새 폴더를 쓴다.

```sh
python pipeline/03_evaluation/dataset.py reference --out ../vpick-private/reference
```

**새 영상으로 시작할 때**는 다음 순서로 같은 열의 CSV를 만든다.

1. 설명 또는 제작자 댓글의 본편 링크와 채널 일치 여부를 확인한다. 연구 표본에서는 세로·정사각형의 180초 이하 쇼츠와 300초 이상 공개 본편을 사용했다. 채널 편중과 한 본편에 연결된 여러 참조를 따로 기록한다.
2. [오디오·화면 매칭 절차](data/MATCHING_METHOD.md)로 후보 시각을 찾는다. 양쪽 화면을 대조해 반복 장면, 화면 자르기, 편집 순서를 확인한다. 사람이 승인한 각 구간의 양쪽 시작·끝을 남긴다.
3. `pairs.csv`에 `slot,short_id,long_id`, `verified_spans.csv`에 `slot,span_index,long_start_s,long_end_s`를 쓴다. `slot`은 참조별 연결 키다. `span_index`는 참조 재생 순서로 1부터 매기고, 원본 시각은 초 단위로 쓴다. 로컬 검수용으로 쇼츠 쪽 시각도 별도 보존한다.

[6초 병합](data/README.md#70번-표본으로-병합-판단-확인하기)은 검수 결과를 요약하는 용도다. 시간 IoU와 기록 선택에는 **병합 전 세부 구간**을 쓴다. 중간 공백을 채우지 않고, 중복 시간은 시간 IoU에서 한 번만 센다.

## 1. 본편별 기록

개발용 본편과 평가용 본편을 먼저 분리한다. [추출·검수 규칙](pipeline/01_extraction/README.md)과 [실제 정적 지시문](pipeline/01_extraction/PROMPTS.md)에 따라 본편별로 화면과 전사를 처리한다. 고정한 프레임·전사 ID와 시각을 보존하고, 화면 보강이나 사람 검수로 바뀐 주장을 구분한다. 저장소의 [본편 추출기](pipeline/01_extraction/extract.py)에서 `extract`로 초안을 만들고 `review.json`에 검수 판정을 적은 뒤 `finalize`로 본편 기록을 내보낸다. 음성이 없는 [창펀 조리 영상 실습과 전체 합성 예제](README.md)는 각 단계의 연결을 보여 준다.

3단계에서 읽는 최소 형식은 다음과 같다. `source/demo.json`은 한 본편에 대응한다. 이 예시의 1~2초는 본편 원본 시간이다.

```json
{
  "video_id": "demo",
  "duration_sec": 12,
  "records": [{
    "id": "R1",
    "content": "첫 표지는 빨간색이다.",
    "source": {"support_intervals": [{"start_sec": 1, "end_sec": 2}]},
    "verification": {"upstream_model_status": "supported"}
  }]
}
```

- 한 기록이 여러 시각에 의존하면 모든 근거 구간을 적는다. 프레임 한 점은 시작과 끝을 같은 값으로 적는다. 기록 ID는 본편 안에서 고유해야 한다.
- 제외한 기록의 `content`는 비워 둔다. 외부 문맥이 필요하면 `verification.outside_context_dependency`를 참으로 둔다. `verification.excluded_details`가 있으면 원래 인용문을 풀이 입력에 다시 넣지 않는다.
- 사람이 범위를 좁힌 내용과 원래 출처는 구분해 보관한다. 풀이용 기록을 고르는 코드는 시험지와 정답표를 읽지 않는다. [구간 선택 코드](pipeline/03_evaluation/segments.py)

## 2. 공통 시험지 생성과 선별

[출제 및 검토 절차](pipeline/02_exam_generation/README.md)와 [프롬프트](pipeline/02_exam_generation/PROMPTS.md)를 사용한다. [출제 실행기](pipeline/02_exam_generation/generate.py)는 아래 과정을 거쳐 로컬 초안을 `drafts/<본편 ID>.json` 배열로 저장한다. 검수 대기 시 `question_work` 또는 직접 지정한 `--work`의 검수표에서 판정을 완료하고 같은 명령을 재실행한다.

1. 본편 전체 기록을 이용해 질문·단일 정답·근거를 만들고 인용과 기록 ID를 대조한다. 서술형 무자료 풀이와 의미 비교, 배경 문항·복합 질문·정답 범위 검토 후 수정 이력을 남긴다.
2. 확정한 정답을 포함해 A~E 다섯 개의 서로 다른 선택지를 만든다. 질문·선택지·정답이 바뀐 문항에는 이전 검사 결과를 그대로 쓰지 않는다.
3. 같은 문항을 독립된 두 호출로 푼다. 무자료 조건에는 질문과 선택지만, 자료 제공 조건에는 관련 본편 추출 묶음까지 준다. 정답표는 두 호출 모두에서 숨긴다. 결과를 각각 `blind`, `informed`에 A~E 또는 판단 보류 U로 기록한다. 실패한 호출은 다시 처리한다.
4. `record_ids`에 출제 근거가 된 본편 기록 ID를 모두 적는다. 같은 문항 ID로 출제와 채점을 연결한다. 다음은 형식 예시다.

```json
[{
  "id": "Q1", "question": "첫 표지는 무슨 색인가?",
  "options": {"A":"빨강", "B":"파랑", "C":"초록", "D":"하양", "E":"검정"},
  "correct_option": "A", "record_ids": ["R1"], "blind": "U", "informed": "A",
  "human_review_complete": false
}]
```

[선별 도구](pipeline/03_evaluation/dataset.py)는 **무자료에서 정답을 고르지 않고 자료 제공 시 맞힌 문항**만 남긴다. 이 도구의 입력은 두 풀이가 끝난 초안이다. `--finalize` 없이 실행하면 검토용 `draft`가 된다. 구성과 수를 확인한 뒤 새 출력 경로에서 `--finalize`로 평가용 버전을 고정한다. 사람의 개별 검수 여부는 별도로 유지한다.

```sh
python pipeline/03_evaluation/dataset.py exam --drafts ../vpick-private/drafts --out ../vpick-private/review
python pipeline/03_evaluation/dataset.py exam --drafts ../vpick-private/drafts --out ../vpick-private/exam --finalize
```

두 파일의 `qa_items.id`와 `mcq_items.source_question_id`가 정확히 대응해야 한다. 각 근거의 `source_record_id`는 1단계의 `records.id`여야 한다. 3단계 준비 도구가 ID, 연결된 시각, 중복과 문항 수를 검사한다.

## 3. 후보와 비교 대상 고정

VPICK과 비교 생성기에서 각각 후보를 받아 같은 시간축에 맞춘다. 자체 생성기 후보는 [공개 구간 SQL에서 내보내거나](data/README.md#평가용-csv-저장) [생성기](generator/README.md)에 VPICK 장면 분석 JSON을 제공해 새로 만든다. VPICK 서비스의 후보는 별도로 준비한다. 파일별 예시는 위 가상 실행에서 생성된다.

| 파일 | 열 | 규칙 |
| --- | --- | --- |
| `candidates.csv` | `youtube_id,shortform_id,segments_ms,rank` | `youtube_id`는 본편 ID. VPICK의 종합 점수 내림차순, 동점이면 생성 시각 순으로 미리 정한 1부터의 순위. 단독 평가 시 순위 생략 가능 |
| `generator.csv` | `youtube_id,shortform_id,segments_ms,version,repeat,rank` | 비교 시에만 사용. 버전·회차마다 순위는 1부터 연속. 같은 후보가 여러 회차에 재등장하면 같은 ID와 구간을 사용 |

`segments_ms`는 본편 원본 시각을 밀리초로 기록한다. 예를 들어 `8000-9500;1000-3000`은 뒤의 장면을 먼저 사용한 편집이다. ID에는 영문·숫자·밑줄·하이픈을 사용하고 서로 다른 쇼츠에 같은 ID를 부여하지 않는다. 각 버전과 회차의 누락 여부를 확인한 뒤 [입력 준비와 평가](pipeline/03_evaluation/README.md)를 실행한다.

## 연구 당시의 검산 기준

| 단계 | 당시 확인한 수와 판정 |
| --- | --- |
| 참조 | 70개 채널, 쇼츠 101편, 본편 89편. 설명란 54건과 제작자 댓글 47건 |
| 내용 추출 | 개발용 2편을 뺀 87편, 기록 22,500개. 제외 이력을 포함한 기록 수 |
| 시험지 | 객관식 선별 직전 14,425개에서 128개 제외, 87편 14,297개. 문항별 사람 전수 검수는 미완료 |
| 초기 비교 대상 | 평가용 본편 87편 중 VPICK 후보가 없는 3편을 제외한 84편 |
| 최종 비교 대상 | 참조 입력이 빈 본편 6편과 일부 회차의 VPICK 후보 수가 부족한 2편 제외. 공통 76편, 참조 83편 |
| 최종 문항과 집계 | 후보 1,832개 중 빈 입력 9개는 호출 생략. 후보 풀이 문항 합계 31,004건, 고유 비교쌍 2,000개, 본편·버전·회차별 집계 912건 |

로컬에 저장한 두 조건의 풀이 결과에 공개 선별 코드를 다시 적용했다. 87편 모두에서 선택된 14,297개 문항의 ID가 기존 평가용 시험지와 일치했다. 이 검산은 저장된 답안을 기준으로 한 선별 검증이다.

위 수치는 당시 실험을 설명하는 기준이다. 새 자료를 이 수에 맞춰 잘라내지 않는다. 자료 수집 시점, 개발·평가 분리, 모델·추론 설정, 프롬프트 버전, 출제와 검수의 변경 이력, 입력 해시, 후보 순위와 제외 사유를 로컬에서 함께 보존한다. 원본 영상은 프로젝트의 보관·삭제 조건을 따른다.
