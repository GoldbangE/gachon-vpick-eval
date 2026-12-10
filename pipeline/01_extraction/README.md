# 1. 본편 영상 정보 추출·정제

본편 영상에서 최종 내용 JSON을 만드는 데 사용한 코드와 프롬프트를 모았다. 화면·전사 추출, 모호한 내용의 추가 확인, 검수 결과 반영까지가 이 폴더의 범위다. 시험지 생성과 쇼츠 평가는 다음 단계에서 다룬다. 코드 13개의 출처와 변경 사항은 [소스 대응표](SOURCE_MAP.md)에 정리했다.

## VideoJSON에서 참고한 부분

[VideoJSON §3.1](https://arxiv.org/html/2611.28167v1)은 영상을 시간 단위의 JSON으로 미리 기록해 이후 질문에 재사용한다. 우리도 본편을 먼저 시간·근거가 붙은 기록으로 만든다. 기록은 `persons`, `scenes`, `records`, `relations`로 나누고, 불확실한 내용의 추가 확인과 개별 검수를 더했다. 논문의 코드 에이전트 검색 방식은 사용하지 않았으며, 논문의 성능 수치는 우리 결과가 아니다.

## 처리 흐름

```mermaid
flowchart LR
    A[본편 목록·영상] --> B[프레임·미검증 ASR 준비<br/>코드 + 로컬 ASR]
    B --> C[구간별 내용 기록<br/>Terra medium]
    C --> D[형식·근거 ID 검사와 보강 대상 분류<br/>코드]
    D --> E[화면으로 확인 가능한 모호함 보강<br/>Terra medium / 선택적 Sol high]
    D --> F[개별 검수·전사 보정이 필요한 사례<br/>사람]
    E --> G[저장된 판정 반영·표현 정리<br/>코드]
    F --> G
    G --> H[시간·출처·확인 상태가 분리된 JSON]
```

단계별 입출력과 담당은 [PIPELINE.md](PIPELINE.md), 필요한 로컬 파일은 [INPUTS.md](INPUTS.md)에 적었다. 프롬프트와 스키마는 [prompts/](prompts/)에서 볼 수 있다. 검수 대기 목록이나 모델의 `supported`·`resolved` 표시는 인간 검수 완료 기록이 아니다.

## 코드와 호출 조건

| 기능 | 코드 | 실행 조건 |
| --- | --- | --- |
| 영상 추출·화면 보강 | `actual/judge/full_video_extraction.py` | `gpt-6.1-terra`, medium; 기본 1fps·60초 구간, 긴 영상은 적응형 샘플링 |
| `FRAME_GAP` 추가 확인 | `actual/judge/sol_frame_gap_review.py` | `gpt-6-sol`, high; 대상 주변 화면 재추출 |
| 검수 자료 묶음 | `actual/judge/prepare_human_review.py` | 모델 호출 없음; 검수 대상·구간 묶음을 생성 |
| 최종 텍스트 구성 | `actual/experiment_records/concise_information_20261206_v1/build.py`, `normalize.py` | 저장된 보정·검수 판정 반영; 새 모델 호출 없음 |
| CLI 호출·캐시 | `actual/judge/codex_cache_runner.py` | 독립 Codex CLI 호출; 동일 요청의 완료 응답만 로컬 재사용 |
| 선택적 API | `actual/judge/extraction_api_budget.py`, `openai_runner.py` | Responses API 슬롯을 지정할 때만 시도; 당시 장부·단가 설정 포함 |

원음은 모델 입력에 포함하지 않았다. 전사는 로컬 `faster-whisper small`로 만들었고 CPU `int8`, `beam_size=1`, VAD를 사용했다. 화자 분리는 하지 않았다. 화면과 전사에 시각을 붙였으며, 추가 화면 확인은 시각 근거로 답할 수 있는 항목에만 적용했다. 프롬프트 전문은 `.txt`, JSON 스키마는 `.schema.json`으로 따로 실었다. 실행 코드는 Python 상수를 읽으므로 텍스트 파일만 수정해서는 호출 내용이 바뀌지 않는다.

## 실행 조건과 명령

코드는 당시 작업공간 경로와 87편 배치 조건을 유지한다. 실제 영상과 검수 결과는 포함되지 않으므로, 실행에 필요한 로컬 파일은 [INPUTS.md](INPUTS.md)에 맞춰 준비해야 한다.

Windows PowerShell에서 `actual/`로 이동해 실행한다. FFmpeg, 로컬 ASR 모델, `faster-whisper`·`numpy`, 로그인된 Codex CLI가 필요하다. 아래 명령은 로컬 입력을 준비한 뒤 사용한다.

```powershell
cd actual
python judge/full_video_extraction.py --help
python judge/full_video_extraction.py --workers 2 --adaptive-frames

# 해당 보강 입력이 준비된 후
python judge/sol_frame_gap_review.py
python judge/prepare_human_review.py

# 필요한 개별 검수·전사 보정의 저장 결과를 준비한 후
python experiment_records/concise_information_20261206_v1/build.py
```

기본 호출은 ChatGPT 로그인 Codex CLI의 `codex exec`다. `--api-slots 1`을 주면 Responses API를 시도하고, 슬롯이 없거나 호출이 실패하면 CLI로 이어질 수 있다. API 키는 환경변수 또는 로컬 `.env`에서 읽는다. `extraction_api_budget.py`의 30달러 한도와 단가는 당시 실험값이다.

각 호출의 모델·추론 수준·프롬프트·입력 및 이미지 해시·스키마·응답·사용량을 로컬에 기록한다. 완료된 동일 요청의 응답을 재사용하는 기능은 서비스의 입력 토큰 캐시와 별개다. 호출과 재개 조건은 [PIPELINE.md](PIPELINE.md)에 적었다.

## 공개 범위

이 폴더에는 코드와 실행 설명만 공개한다. 영상·음성·프레임·전사·추출 내용·개별 검수 결과·시험지·모델 응답·인증 정보는 포함하지 않는다. 코드 검사 결과는 [validation.json](validation.json)에 있으며, 추출 내용의 정확도와 인간 검수 범위는 이 검사 대상이 아니다.
