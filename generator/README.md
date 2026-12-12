# 숏폼 후보 생성기

**[실험에서 고른 구간과 재생 링크](../data/README.md#생성기가-고른-구간)** · [생성기 구간 SQL](../data/generator_segments.sql)에는 본편 88편의 v1~v4 선택 결과 8,173건이 있다. 조회에는 API 키와 장면 분석 JSON이 필요 없다.

> **새로 생성할 때는 본편별 VPICK 장면 분석 JSON이 필수다.** 영상 파일이나 YouTube 링크만으로는 실행할 수 없다. 실험에 사용한 JSON은 저장소에 포함하지 않는다. [입력 JSON 형식과 예시](#입력-json-형식)를 참고해 준비한다.

Claude가 장면 설명·등장인물·대사를 바탕으로 장면을 채점한다. 생성기는 높은 점수를 받은 장면을 중심으로 본편에서 연속 구간을 골라 **시작·종료 시각과 순위**를 내보낸다. 영상 편집이나 렌더링은 별도 작업이다.

## API 키 없이 구간 선택 확인하기

저장소 루트에서 Python 3.11 이상으로 실행한다. 다음 두 명령은 표준 라이브러리만 사용한다.

```sh
python generator/src/demo.py
python -m unittest discover -s generator/src -v
```

[예제](src/demo.py)는 종이 다리 실험을 세 장면으로 나눈다. 첫 두 장면은 합쳐서 60초다. 마지막 장면은 80초여서 대사가 가장 많이 포함되는 60초를 고른다. 예제에 미리 넣은 재정렬 응답은 마지막 장면을 1위로 택한다.

```csv
youtube_id,shortform_id,segments_ms,version,repeat,rank
demo,gen_demo_80000-140000,80000-140000,v4,1,1
demo,gen_demo_0-60000,0-60000,v4,1,2
```

첫 행은 본편의 **80~140초**, 둘째 행은 **0~60초**다. 점수와 재정렬 응답은 예제용이며 모델 호출은 발생하지 않는다.

## 실험에서 바꾼 조건

[실험 설정](config.json)은 `claude-sonnet-5-5`, 추론 수준 `medium`, 본편당 최대 8개, 목표 길이 60초, 버전별 3회 반복이다.

| 버전 | 장면 채점에 쓰는 정보 | 최종 순위 |
| --- | --- | --- |
| [v1](prompts/v1.txt) | 장면별 시간, 설명, 인물, 대사 | 중심 장면 점수 순 |
| [v2](prompts/v2.txt) | v1에 영상 전체 요약 추가 | 중심 장면 점수 순 |
| [v3](prompts/v3.txt) | v2에 주목도·독립적 이해·정점·밀도·대표성 기준 추가 | 중심 장면 점수 순 |
| [v4](prompts/v4_rerank.txt) | v3와 같은 프롬프트로 새로 채점 | 최대 16개 후보를 다시 비교해 상위 8개 선택 |

1. [입력 변환](src/load.py)에서 장면에 `S01`, `S02` 같은 짧은 ID를 붙인다. [채점](src/score.py) 결과는 장면별 0~10점과 이유 한 문장이다. 이 단계에서는 인간 참조 구간과 평가용 시험지를 사용하지 않는다.
2. [구간 선택](src/segment.py)에서 아직 쓰지 않은 장면을 점수 순으로 고른다. 긴 장면은 장면 시작과 대사 시작을 기준으로 60초 창을 비교한다. 짧은 장면은 점수가 높은 이웃부터 붙이고, 일부만 넣을 때는 대사 경계에 맞춘다. 같은 장면은 한 회차에 한 번만 쓴다.
3. v4는 [후보 재정렬](src/rerank.py)에서 구간별 설명과 대사를 함께 비교한다. 최종 순위가 바뀌어도 `score`는 최초 중심 장면의 점수다. v3와 v4의 차이에는 재정렬 효과와 재채점에 따른 변동이 함께 들어간다.

## 폴더 구조

저장소 루트에서 생성기 관련 파일은 다음 위치에 있다. 로컬 입력과 실행 결과는 Git에 포함하지 않는다.

```text
data/
  vpick_reference_links.sql    크리에이터 참조 구간
  generator_segments.sql       생성기가 고른 구간
  scenes/scenes_demo.json      로컬 입력 · 장면 분석
  compare/compare_demo.json    로컬 입력 · 본편 정보
  scenes_index.json            자동 생성 · 본편별 장면 파일 목록
generator/
  config.json                  모델과 버전별 설정
  requirements.txt             모델 호출용 패키지
  prompts/                     v1~v3 채점, v4 재정렬 프롬프트
  src/                         실행기, 구간 선택, 내보내기, 예제, 테스트
  .env                         로컬 API 키 설정
  outputs/                     생성 결과와 내보낸 파일
  logs/                        API 호출 기록
tools/
  make_scenes_index.py         입력 목록 생성
  compare_generator.py         시간 구간 비교
```

## 입력 JSON 형식

본편마다 아래 두 파일을 UTF-8로 저장한다. 파일명에서 `scenes_`와 `compare_` 뒤의 이름이 같아야 한다. 예시는 가상의 본편 `demo`를 사용한다. 경로와 실행 명령은 모두 저장소 루트 기준이다.

### 1. 장면 분석 결과

`data/scenes/scenes_demo.json`에 다음 형태로 저장한다. 모든 시각은 **본편 시작을 0으로 한 밀리초 정수**다. 예를 들어 두 번째 장면의 대사는 본편 22초에 시작하므로 `start_ms`가 `22000`이다.

```json
{
  "summary": {
    "description": "종이 다리가 책 몇 권을 버티는지 실험한다.",
    "persons": [{"person_id": "P01"}]
  },
  "data": [
    {
      "scene_id": "scene-01",
      "start_ms": 0,
      "end_ms": 20000,
      "scene_name": "종이 다리 만들기",
      "description": "종이를 접어 두 받침대 사이에 놓는다.",
      "persons": [],
      "speeches": []
    },
    {
      "scene_id": "scene-02",
      "start_ms": 20000,
      "end_ms": 60000,
      "scene_name": "하중 실험",
      "description": "진행자가 다리 위에 책을 세 권 올린다.",
      "persons": [{"person_id": "P01"}],
      "speeches": [
        {
          "speaker_id": "A",
          "start_ms": 22000,
          "end_ms": 25000,
          "text": "책 세 권을 올려도 버팁니다."
        }
      ],
      "is_fallback": false
    }
  ]
}
```

| 필드 | 자료형 | 필수 여부 | 작성 기준 |
| --- | --- | --- | --- |
| `summary` | 객체 | 필수 | 본편 전체 정보 |
| `summary.persons` | 객체 배열 | 필수 | 본편 인물 목록. 인물이 없으면 `[]` |
| `summary.description` | 문자열 또는 `null` | 선택 | v2~v4에서 사용한다. 누락되거나 비어 있으면 ‘(요약 없음)’을 사용한다. |
| `data` | 객체 배열 | 필수 | 장면을 본편 시간 순으로 나열한다. 배열 순서대로 `S01`, `S02` 등의 번호가 붙는다. |
| `data[].scene_id` | 문자열 | 필수 | 본편 안에서 장면을 구분하는 원본 ID |
| `data[].scene_name`, `data[].description` | 문자열 | 필수 | 장면 제목과 설명 |
| `data[].start_ms`, `data[].end_ms` | 정수 | 필수 | 장면 시작·종료 시각. `0 ≤ start_ms < end_ms` |
| `data[].persons` | 객체 배열 | 필수 | 해당 장면의 인물 목록. 인물이 없으면 `[]` |
| `summary.persons[].person_id`, `data[].persons[].person_id` | 문자열 | 인물마다 필수 | 같은 인물은 두 목록에서 같은 ID를 사용한다. |
| `data[].speeches` | 객체 배열 | 필수 | 장면의 대사 목록. 대사가 없으면 `[]` |
| `data[].speeches[].start_ms`, `data[].speeches[].end_ms` | 정수 | 대사마다 필수 | 본편 기준 대사 시작·종료 시각. `0 ≤ start_ms < end_ms` |
| `data[].speeches[].text` | 문자열 | 대사마다 필수 | 발화 내용 |
| `data[].speeches[].speaker_id` | 문자열 | 선택 | 화자 식별자 |
| `data[].is_fallback` | 불리언 | 선택 | 임시 장면이면 `true`. 모든 장면이 임시이거나 장면 목록이 비어 있으면 기본 실행 대상에서 빠진다. |

### 2. 본편 정보

`data/compare/compare_demo.json`에는 본편 ID와 제목을 저장한다. 두 필드 모두 필수 문자열이다. `youtube_id`는 실행할 때 `--videos`에 넘기는 값이다.

```json
{
  "youtube_id": "demo",
  "title": "종이 다리 실험"
}
```

## 실제 장면으로 실행하기

### 입력 확인

두 파일을 저장한 뒤 다음 명령으로 API 호출 없이 입력을 확인한다. [목록 생성 도구](../tools/make_scenes_index.py)는 파일명 끝부분이 같은 두 JSON을 연결해 `data/scenes_index.json`을 만든다. 두 번째 명령은 예시에서 장면 두 개와 대사를 출력한다. 본인 자료를 사용할 때는 `demo`를 해당 `youtube_id`로 바꾼다.

```sh
python tools/make_scenes_index.py
python generator/src/load.py demo
```

### 모델 호출

가상환경에서 `python -m pip install -r generator/requirements.txt`로 패키지를 설치한다. 환경변수 또는 로컬 `generator/.env`에 `ANTHROPIC_API_KEY`를 설정한다. 실험 당시의 모델명과 [비용 추정 단가](src/api.py)를 기록했으므로 실행 환경에서 모델 사용 가능 여부와 적용 단가를 확인한다.

아래 명령은 **장면 정보를 외부 API에 전송한다.** 첫 줄은 채점 입력 토큰을 추정한다. 출력과 v4 재정렬 비용은 빠진다. 둘째 줄은 유료 생성 요청을 보낸다.

```sh
python generator/src/run.py --version v4 --videos demo --repeats 1 --count-only
python generator/src/run.py --version v4 --videos demo --repeats 1 --direct
```

[실행기](src/run.py)에서 `--direct`를 빼면 Batch를 사용한다. `--videos`와 `--repeats`도 생략하면 기본 대상 전체에 설정된 반복 횟수를 적용한다. 같은 조건으로 다시 실행하면 저장된 결과는 건너뛰고 대기 중인 Batch를 이어서 처리한다. 입력이나 채점 조건을 바꿀 때는 기존 결과와 섞이지 않도록 새 버전을 사용한다.

### 평가기로 넘기기

[내보내기](src/export.py)는 `generator/outputs/` 아래에 결과를 쓴다. 다음 명령은 각각 독립적으로 사용한다.

```sh
python generator/src/export.py --version v4
python generator/src/export.py --version v4 --candidate-repeat 1
python generator/src/export.py --ranked v1 v2 v3 v4
python generator/src/export.py --costs
```

| 출력 | 용도 |
| --- | --- |
| `v4/v4_shorts.jsonl` | 한 줄에 후보 하나. 본편 ID, 버전·회차·순위, 원본 구간(ms), 장면 ID, 점수를 보관한다. |
| `v4/v4_r1_candidates.csv` | [3단계 입력 준비](../pipeline/03_evaluation/README.md)의 `--candidate-csv`에 한 회차를 전달한다. 본편 기록, 시험지와 참조 자료는 따로 준비한다. |
| `generator.csv` | 지정한 버전들의 저장된 회차를 합친다. 예제와 같은 여섯 열이며, 같은 본편의 같은 구간은 여러 회차에서 같은 ID를 쓴다. 비교할 때는 버전과 회차를 분리한다. |
| 비용표 | `generator/logs/calls.jsonl`에 기록된 호출 통계를 터미널에 출력한다. |

## 구간이 얼마나 겹쳤나

분석 대상 본편 89편 중 모든 장면이 임시 장면인 1편을 제외한 88편에서 후보 8,173개를 얻었다. v4 1회차의 682개도 여기에 포함된다. 60초는 목표 길이다. 기록된 구간 중 3개는 60.1~60.2초였다.

아래는 VPICK 후보가 있는 **공통 본편 86편**에 대해 각 방식이 고른 후보를 모두 사용한 결과다. [검수 SQL](../data/vpick_reference_links.sql)의 병합 구간을 본편별로 모아 겹치는 시각을 한 번만 센다.

| 방식 | 참조 커버리지 | 최고 시간 IoU | 평균 후보 수 | 후보 합집합 길이 | 커버리지 0%인 본편 |
| --- | ---: | ---: | ---: | ---: | ---: |
| VPICK | 75.85% | 0.354 | 9.6 | 487.5초 | 7편 |
| v1 | 64.11% | 0.282 | 7.7 | 426.4초 | 13편 |
| v2 | 62.07% | 0.274 | 7.8 | 428.2초 | 13편 |
| v3 | 63.76% | 0.284 | 7.8 | 426.5초 | 12편 |
| v4 | 64.40% | 0.288 | 7.8 | 433.3초 | 9편 |

- **참조 커버리지**는 참조 시간 중 후보 하나 이상이 포함한 시간의 비율이다. **최고 시간 IoU**는 후보 하나와 참조 구간 전체의 교집합 길이를 합집합 길이로 나눈 값 중 최댓값이다. 생성기는 본편별로 3회 결과를 먼저 평균한 뒤 본편마다 같은 가중치를 준다. 반올림은 최종 표에서 한다.
- v4의 커버리지는 v1보다 약 0.29%p 높았다. VPICK은 v4보다 본편당 평균 1.8개 더 많은 후보로 약 54초를 더 덮었다. 후보 총길이가 길면 참조를 포함할 기회도 늘어난다. 최종보고서의 76편 비교는 후보 수를 맞추고 문항 평가까지 수행한 별도 실험이다.

[검산 도구](../tools/compare_generator.py)는 로컬 VPICK 비교용 CSV와 생성기 결과가 있을 때 실행한다. 위 표의 86편 비교에는 별도의 VPICK 후보 자료가 필요하다. 생성기 결과는 [구간 SQL에서 CSV로 내보내거나](../data/README.md#평가용-csv-저장) 직접 생성할 수 있다. CSV는 한 행에 연속 구간 하나를 담으며 `youtube_id`, `rank`, `segments_ms`(또는 `start_sec`, `end_sec`)가 필요하다. 생성기 CSV에는 `version`, `repeat`도 필요하다. `--generated`에는 버전별 JSONL 여러 개를 줄 수도 있다.

```sh
python tools/compare_generator.py --generated generator/outputs/generator.csv --vpick data/vpick_shortforms.csv
```
