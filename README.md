# VPICK 숏폼 평가

> **배포 규정에 따른 공개 범위**
>
> 배포 규정에 따라 [크리에이터 참조 데이터](data/vpick_reference_links.sql)는 **사용한 본편·숏폼의 영상 ID와 링크, 두 영상에서 같은 장면이 겹치는 구간의 시작·종료 시각**까지만 공개한다. [자체 생성기 결과](data/generator_segments.sql)는 본편 ID와 버전·회차·순위별 선택 시각을 별도로 제공한다.
>
> 연구에 사용한 원본 영상과 음성, 프레임, 전사·자막 원문, 장면 분석 JSON, 추출 기록, 시험지·정답표, VPICK 서비스의 후보 목록과 실제 답안은 배포하지 않는다.
>
> **같은 영상으로 다시 실행해도 연구팀의 결과와 달라질 수 있다.** 사람이 영상의 대응 구간을 확정하고 추출 기록을 보정하며 문항을 수정하거나 제외했다. 검수자의 판단과 모델 응답에 따라 남는 기록과 문항, 최종 점수가 달라진다.

크리에이터와 자동 생성기가 본편에서 선택한 장면을 비교한다. **시간 IoU**는 원본에서 선택한 시간의 겹침을 측정한다. **정보 IoU**는 한쪽 이상이 맞힌 문항 중 양쪽이 모두 맞힌 문항의 비율이다. **하이브리드**는 공통 시간을 인정하고 나머지 구간의 내용 일치를 추가로 반영한다.

[실제 출력 예시](#실제-출력-예시) · [데이터셋 구축](DATASET.md) · [계산식과 검증](pipeline/03_evaluation/README.md) · [지표 구현](pipeline/03_evaluation/metrics.py) · [숏폼 생성기](generator/README.md) · [생성기가 고른 구간 보기](data/README.md#생성기가-고른-구간)

## 평가 구조의 타당성

**왜 공통으로 맞힌 문항을 세는가?** 비교할 사실과 문항이 일대일로 대응하고, 풀이기가 각 숏폼이 전달한 사실에 해당하는 문항만 빠짐없이 맞힌다고 가정하자. 사실을 문항 ID로 바꿔 세어도 교집합과 합집합의 크기는 각각 보존된다. 따라서 합집합이 비어 있지 않으면 **채점 범위 안에서 정답 집합 IoU와 정보 집합 IoU가 같다.**

실제 영상에서는 중복 출제, 기록 누락, 추측이 점수를 바꿀 수 있다. 예를 들어 두 편이 공유하는 사실을 한 번 더 물으면 영상이 그대로여도 점수가 2/4에서 3/5로 오를 수 있다. 하이브리드에 대해서는 별도로 **시간 IoU ≤ 하이브리드 ≤ 1**이 성립한다.

[조건부 동치 증명과 반례](pipeline/03_evaluation/STRUCTURAL_VALIDITY.md) · [합성 입력으로 직접 검산하기](pipeline/03_evaluation/STRUCTURAL_VALIDITY.md#5-직접-검산하기)

## 같은 본편에서 만든 20초짜리 두 편은 얼마나 비슷할까?

[**원본 전체 재생 · 55.823초**](https://upload.wikimedia.org/wikipedia/commons/1/15/Wentworth_Seafood_House%27s_Cantonese_Pork_Coeng_Fan.webm) · [영상과 문항을 직접 비교하는 방법](#실행-순서)

[![왼쪽부터 국자로 반죽 붓기, 숟가락으로 속 얹기, 주걱으로 창펀 말기](cooking.gif)](https://upload.wikimedia.org/wikipedia/commons/1/15/Wentworth_Seafood_House%27s_Cantonese_Pork_Coeng_Fan.webm)

**왼쪽부터 7.1초, 12.5초, 37.5초**에 시작하는 실제 장면이다. 이미지를 누르면 원본 WebM 파일이 열린다.

> 실습에만 사용한 별도 공개 영상 · Chowbus, [Wentworth Seafood House's Cantonese Pork Coeng Fan](https://commons.wikimedia.org/wiki/File:Wentworth_Seafood_House%27s_Cantonese_Pork_Coeng_Fan.webm) · [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/). 원본에서 각각 2.5초를 발췌하고 크기와 프레임률을 줄여 나란히 배치했다.

### 실제 출력 예시

**반죽을 붓는 장면을 잘라내면 색과 도구를 둘 다 맞힐 수 있을까?** 왼쪽 장면을 포함한 참조는 두 질문에 모두 답했다. 후보는 12초부터 시작해 반죽을 붓는 장면이 빠졌다. 후보가 반죽 색을 맞힐 때 인용한 근거는 17초 무렵의 장면이다.

| 본편에서 추출한 기록 | 근거 구간 전체가 남은 편집본 |
| --- | --- |
| **7.007~11.011초** · 긴 국자로 흰색 액체 반죽을 트레이에 붓는다. 반죽이 퍼져 트레이 표면 대부분을 덮는다. | 참조의 1번 기록 |
| **17.017~20.020초** · 흰 액체 반죽 위 여러 곳에 갈색 속 덩어리가 분포해 있다. | 후보의 2번 기록 |

| 첫 번째 장면에서 출제한 질문 | 참조 답안 | 후보 답안 |
| --- | --- | --- |
| Q04 · 트레이에 붓는 액체 반죽은 무슨 색인가? | 흰색 ✓ | 흰색 ✓ |
| Q05 · 흰 액체 반죽을 트레이에 부을 때 어떤 도구를 사용하는가? | 긴 국자 ✓ | 판단 보류 |

<details>
<summary>실제 JSON 보기 · 장면 기록 → 객관식 문항 → 후보 답안</summary>

**1. 본편 기록** · `source/cooking.json`에서 출제에 쓰인 필드만 발췌했다. 시각은 본편 기준 초 단위다.

```json
{
  "id": "L001_R04",
  "type": "action",
  "content": "긴 국자로 흰색 액체 반죽을 트레이에 붓는다. 반죽이 퍼져 트레이 표면 대부분을 덮는다.",
  "source": {
    "support_intervals": [{"start_sec": 7.007, "end_sec": 11.011}],
    "evidence_ids": ["R8", "R9", "R10", "R11", "R12"]
  }
}
```

**2. 객관식 문항** · `drafts/cooking.json`의 Q04다. 정답과 근거는 채점용으로 보관한다. 풀이 모델에는 문항 ID, 질문, 선택지만 편집본의 기록과 함께 보낸다.

```json
{
  "id": "Q04",
  "question": "트레이에 붓는 액체 반죽은 무슨 색인가?",
  "options": {"A": "갈색", "B": "노란색", "C": "연두색", "D": "분홍색", "E": "흰색"},
  "correct_option": "E",
  "blind": "U",
  "informed": "E",
  "record_ids": ["L001_R04"],
  "human_review_complete": false
}
```

문항 선별 단계에서 자료 없이 풀 때(`blind`)는 판단을 보류했고, 본편 기록을 제공했을 때(`informed`)는 정답 E를 골랐다.

**3. 후보가 고른 답** · `results/responses/cooking/candidate.json`의 `answers`에서 두 항목을 발췌했다.

```json
[
  {"id": "Q04", "selected": "E", "evidence_record_numbers": [2]},
  {"id": "Q05", "selected": "U", "evidence_record_numbers": []}
]
```

`[2]`는 후보에 전달한 두 번째 기록을 가리킨다. `U`는 근거가 부족해 판단을 보류했다는 뜻이다. Q05에도 ‘흰’이라는 단서가 있어 Q04의 답을 오직 영상 기록에서 얻었다고 단정할 수 없다.

</details>

[**한 편의 전체 출력 보기**](examples/cooking/README.md) · CLI 기록 13개, 문항 17개의 선별 결과, 두 편집본의 답과 점수, Astra 기록 25개와 추천 편집 구간

### 두 편집본의 기록과 점수

FFmpeg로 55.82초 전체에서 약 1초마다 화면을 추출했다. Codex CLI가 만든 기록 13개 중 작은 상호 표기가 불확실한 1개를 보류했다. 남은 12개로 만든 **17문항 전부**를 검사했다. 자료 없이 맞힌 1문항과 추가 검토가 필요한 3문항을 제외했다. 객관식으로 바꾼 13문항은 모두 자료 없이 풀 때 판단을 보류했고 본편 기록을 주면 맞혔다.

![본편 57프레임을 기록과 문항으로 바꾸고, 두 편집본에서 근거가 온전히 남는 기록을 분류하는 과정](cooking.svg)

설명을 위해 참조는 **7~18초와 35~44초**, 후보는 **12~22초와 42~52초**를 이어 붙였다. 각 편집본에는 근거가 온전히 남은 기록 3개씩을 제공했다. 본편 시험지 13문항 중 **한쪽 이상에 출제 근거가 남은 7문항**을 채점했다. 두 편 모두 맞힌 문항은 반죽 색(Q04), 속을 얹는 도구(Q06), 속의 색(Q07)이다.

| 지표 | 이번 실행값 | 계산 근거 |
| --- | ---: | --- |
| 시간 IoU | **0.2500** | 공통 8초 ÷ 합집합 32초 |
| 정보 IoU | **0.4286** | 참조 정답 6개, 후보 정답 4개 중 공통 3개 ÷ 합집합 7개 |
| 하이브리드 | **0.3250** | (공통 8초 + 참조 전용 12초 × 1/5 + 후보 전용 12초 × 0) ÷ 32초 |

**하이브리드 점수가 시간 IoU보다 높은 이유는 무엇일까?** 반죽을 붓는 장면은 참조에만 있지만, 두 편 모두 반죽 색(Q04)을 맞혔다. 참조 전용 구간에서 나온 정답 2개와 후보 정답 4개 중 공통은 1개, 합집합은 5개다. 그래서 참조 전용 12초 중 1/5인 2.4초를 추가로 인정한다. [하이브리드 계산식](pipeline/03_evaluation/README.md)

이 수치는 공개 요리 영상 한 편을 `gpt-6.1-terra`로 실행한 결과다. 크리에이터·VPICK의 실제 편집 구간이나 아래 76편 실험의 성능으로 해석하지 않는다. 실습에서 자동 보류한 항목은 사람 검수로 표시하지 않았다.

<details>
<summary>같은 원본을 GPT-6.3 Astra와 Video Understanding으로 분석한 결과</summary>

전체 55.823초를 2fps로 살펴본 112장에 개요 10장, 전환부 등 추가 확인 68장, 고해상도 1장을 더했다. 중복을 포함해 191장, 서로 다른 시각은 179개였다. 원본 1,673프레임 전체는 FFmpeg로 장면 전환을 교차 확인하는 데 썼다. 이 실행에서는 25개 기록을 얻었다.

예를 들어 CLI에서 하나였던 접기 동작을 Astra는 **37.1~39.1초**에 가장자리를 밀어 접고, **39.5~41초**에 말린 창펀이 드러나고, **41.5~43.5초**에 들어 올리는 세 기록으로 나눴다. Astra가 찾은 완성 접시 전환은 43.6~43.7초 사이였고, FFmpeg에서 큰 화면 차이가 나타난 시각은 43.611초였다. 접시에 옮기는 동작이나 소스를 붓는 동작은 확인되지 않았다.

Astra가 제안한 20초 편집은 4.3~6.9, 7~9, 14.5~16.2, 22.5~24.5, 27.5~29.5, 37.1~43.6, 43.7~44.9, 49.5~51.5초 순이다. 이 편집안은 위 채점에 사용하지 않았다. 모델과 화면 표본, 기록 작성 방식이 모두 달라 기록 수만으로 성능 우열을 판단할 수 없다. 이 별도 분석에는 Video Understanding 도구를 사용했고 아래 CLI는 첫 번째 실험을 실행한다.

요리 실습을 마친 뒤 다음 명령으로 편집 순서를 확인할 수 있다. 생성된 `edit.html`에는 **CLI로 추출한 기록**과 **Astra가 고른 구간**을 함께 표시한다. 모델을 추가로 호출하지 않는다.

```sh
python pipeline/preview.py --video ../cooking.webm --source ../vpick-cooking/source/cooking.json --out ../vpick-cooking/edit.html --cut 4.3 6.9 --cut 7 9 --cut 14.5 16.2 --cut 22.5 24.5 --cut 27.5 29.5 --cut 37.1 43.6 --cut 43.7 44.9 --cut 49.5 51.5
```

</details>

## 실행 순서

저장소 루트에서 Python 3.11 이상으로 실행한다. 아래 결과 폴더는 저장소 밖에 둔다.

### 1. 비용 없이 흐름 확인

FFmpeg가 있으면 첫 명령으로 가상 표지 영상 생성, 프레임 추출, 모의 출제·풀이, 집계까지 실행한다. 완료 후 `../vpick-demo/preview.html`을 열어 영상의 시각과 연결된 기록·문항을 확인한다.

```sh
python pipeline/example.py --out ../vpick-demo
```

FFmpeg가 없으면 아래 명령으로 가상 기록부터 시작한다. 모델 호출 없이 시간 IoU 0.2, 정보 IoU 1/3, 하이브리드 0.4를 확인할 수 있다.

```sh
python pipeline/03_evaluation/demo.py
```

### 2. 실제 요리 영상으로 전체 실행

[Wikimedia Commons 원본 페이지](https://commons.wikimedia.org/wiki/File:Wentworth_Seafood_House%27s_Cantonese_Pork_Coeng_Fan.webm)의 [원본 WebM](https://upload.wikimedia.org/wikipedia/commons/1/15/Wentworth_Seafood_House%27s_Cantonese_Pork_Coeng_Fan.webm)을 저장소 밖에 `../cooking.webm`으로 저장한다. [예제 실행기](pipeline/example.py)가 파일의 SHA-256을 대조한다. 이 영상에는 오디오 트랙이 없어 전사를 생략한다.

FFmpeg와 로그인된 Codex CLI가 필요하다. FFmpeg가 PATH에 없으면 `--ffmpeg`에 실행 파일 경로를 지정한다. 아래 명령은 **프레임과 텍스트를 모델에 전송하고 계정 사용량을 소모한다.** 계정에서 사용 가능한 이미지 입력·구조화 출력 지원 모델을 선택한다.

```sh
python pipeline/example.py --cooking-video ../cooking.webm --out ../vpick-cooking --backend codex --model gpt-6.1-terra --defer-uncertain
```

1. **전체 검사** · 영상이나 문항 수에 별도 상한을 두지 않는다. `--defer-uncertain`은 불확실한 추출 기록과 검수 대기 중인 미수정 문항을 자동 보류한다. 시험지는 실습용으로 고정한다. 남는 문항이 없으면 채점을 중단한다.
2. **직접 검수** · 새 출력 폴더에서 위 옵션을 빼고 실행한다. 검수 대기 시 [추출 검수표](pipeline/01_extraction/README.md)와 [문항 검수표](pipeline/02_exam_generation/README.md)의 해당 항목을 처리하고 같은 명령을 다시 실행한다. 검수나 모델 응답에 따라 예시와 점수가 달라질 수 있다.
3. **결과 확인** · `../vpick-cooking/preview.html`을 WebM 지원 브라우저에서 연다. **본편 / 참조 / 후보**로 재생할 구간을 고르거나 기록 시각을 눌러 근거 장면으로 이동한다. **이 쌍의 채점 문항**에서 질문을 펼쳐 선택지와 정답, 참조·후보의 답을 확인한다. 영상과 HTML의 상대 위치를 유지한다. [미리보기 코드](pipeline/preview.py)
4. **API 사용** · 별도 결과 폴더에서 `--backend codex --model gpt-6.1-terra`를 `--backend api --model MODEL_ID --env-file ../vpick-private/.env`로 바꾼다.

### 3. 자체 생성기의 후보 구간 확인

[기존 생성 결과](data/README.md#생성기가-고른-구간)에는 본편 88편의 후보 8,173건이 버전·회차·순위별로 담겨 있다. API 키나 장면 분석 파일 없이 참조와 비교할 수 있다. `python generator/src/demo.py`는 가상 장면 세 개에서 고른 두 구간과 평가용 CSV 형식을 보여 준다.

**새로 숏폼 후보를 생성하려면 VPICK 장면 분석 JSON이 필요하다.** [숏폼 후보 생성기](generator/README.md)는 영상 파일이나 YouTube 링크만으로 장면을 분석하지 않는다. [입력 JSON 형식과 예시](generator/README.md#입력-json-형식)에 맞춰 장면 분석 결과와 본편 정보를 준비한다.

## 직접 준비한 영상으로 실행

| 단계 | 실행기와 설명 | 입력 → 결과 |
| --- | --- | --- |
| 0. 쇼츠와 본편 연결 | [매칭 방법과 SQL](data/README.md) · [CSV 변환](pipeline/03_evaluation/dataset.py) | 사람이 검수한 101쌍의 673개 세부 구간 → 구간 CSV. 167묶음은 요약용 |
| 1. 본편 정보 추출 | [영상 처리와 사람 검수](pipeline/01_extraction/README.md) · [코드](pipeline/01_extraction/extract.py) | 영상·전사 → 프레임과 시각별 기록 → 검수 내용을 반영한 본편 JSON |
| 2. 공통 시험지 생성 | [출제와 검토](pipeline/02_exam_generation/README.md) · [코드](pipeline/02_exam_generation/generate.py) | 본편 기록 → 문항과 근거 → 무자료·자료 제공 풀이 → 평가 문항 선별 |
| 3. 풀이와 평가 | [사용법](pipeline/03_evaluation/README.md) · [코드](pipeline/03_evaluation/evaluate.py) | 시험지와 구간 CSV → 쌍별 문항과 세 지표 → 후보 수를 맞춘 비교 |

```sh
python -m unittest discover -s pipeline/01_extraction -v
python -m unittest discover -s pipeline/02_exam_generation -v
python -m unittest discover -s pipeline/03_evaluation -v
```

![본편 기록에서 공통 시험지와 숏폼별 입력을 만들고 쌍별로 채점하는 과정](pipeline_overview.svg)

## 최종 비교의 기준

[생성기 문서](generator/README.md)의 86편 비교는 모든 후보의 시간 겹침을 계산한다. 아래 표는 후보 수를 맞춰 문항까지 평가한 별도 실험이다.

공통 본편 76편에서 자체 생성기 v1~v4를 각 3회 실행했다. 본편·버전·회차마다 자체 생성기의 후보 수에 맞춰 VPICK 상위 5~8개를 사용했다. 지표마다 각 참조의 최고 후보를 찾은 뒤 참조, 회차, 본편 순으로 평균했다.

| 버전 | 시간 IoU | 정보 IoU | 하이브리드 |
| --- | ---: | ---: | ---: |
| v1 | 0.2782 / 0.3100 | 0.2191 / 0.2761 | 0.2835 / 0.3211 |
| v2 | 0.2750 / 0.3138 | 0.2261 / 0.2792 | 0.2805 / 0.3245 |
| v3 | 0.2895 / 0.3100 | 0.2354 / 0.2761 | 0.2954 / 0.3211 |
| v4 | 0.2863 / 0.3100 | 0.2292 / 0.2761 | 0.2949 / 0.3211 |

각 칸은 **자체 생성기 / VPICK** 순서다. v2의 후보 수 구성이 달라 VPICK의 대조값도 달라진다. 표는 최종결과보고서 6.4절의 집계다. 정확히 같은 수치를 재계산하려면 당시의 비공개 입력과 저장 답안이 필요하다. 편집 후의 재미, 화면 잘림, 음성 삭제, 자막 추가 효과는 평가 범위에 포함되지 않는다.
