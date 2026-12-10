# 1. 본편 영상 정보 추출·정제

이 폴더는 프로젝트에서 사용한 **본편 영상 → 시각이 있는 내용 기록 → 보정·검수 판정 반영 → 최종 내용 JSON** 경로의 핵심 코드와 실제 모델 지시를 묶는다. 시험지 생성과 쇼츠 평가는 다음 단계다. 실행 코드 13개를 남겼으며, 파일별 출처와 공개용 변경은 [소스 대응표](SOURCE_MAP.md)에 적었다.

## 참고한 연구와 우리 적용 범위

[VideoJSON §3.1](https://arxiv.org/html/2611.28167v1)은 질문을 받기 전에 영상을 일정한 시간 단위의 JSON으로 인덱싱하고, 시간·사건·인물·발언 등의 정보를 이후 질의에서 재사용한다. 우리는 **본편을 먼저 시간과 근거가 있는 기록으로 만들고 나중에 재사용한다**는 원리를 참고했다. 우리 기록은 `persons`, `scenes`, `records`, `relations`로 구성되며, 모호한 기록의 추가 화면 확인과 개별 검수 입력을 별도로 둔다. VideoJSON의 코드 에이전트 검색, 초장시간 영상 실험, 성능 수치는 우리 구현의 재현 결과가 아니다.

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

[내부 단계와 담당](PIPELINE.md), [비공개 입력 계약](INPUTS.md), [실제 프롬프트·스키마](prompts/)를 함께 본다. 검수 대기 목록은 사람의 검수 완료 기록이 아니다. `supported`와 AI의 `resolved` 역시 인간 확인 완료를 뜻하지 않는다.

## 코드와 호출 조건

| 기능 | 코드 | 실행 조건 |
| --- | --- | --- |
| 추출·일반 화면 보강 | `actual/judge/full_video_extraction.py` | `gpt-6.1-terra`, medium; 기본 1fps·60초 구간, 긴 영상 적응형 샘플링 분기 |
| 지연된 화면 부족 보강 | `actual/judge/sol_frame_gap_review.py` | `gpt-6-sol`, high; `FRAME_GAP` 대상의 인접 화면 |
| 검수 자료 묶음 | `actual/judge/prepare_human_review.py` | 모델 호출 없음; 검수 대상·구간 묶음을 생성 |
| 최종 텍스트 구성 | `actual/experiment_records/concise_information_20261206_v1/build.py`, `normalize.py` | 저장된 보정·검수 판정 반영; 새 모델 호출 없음 |
| CLI 호출·캐시 | `actual/judge/codex_cache_runner.py` | 독립 Codex CLI 호출; 동일 요청의 완료 응답만 로컬 재사용 |
| 선택적 API | `actual/judge/extraction_api_budget.py`, `openai_runner.py` | Responses API 슬롯을 지정할 때만 시도; 당시 장부·단가 설정 포함 |

원음은 모델에 직접 넣지 않았다. 전사는 로컬 `faster-whisper small`의 한국어 결과이며 CPU `int8`, `beam_size=1`, VAD를 사용했다. 화자 분리는 수행하지 않았다. 화면과 전사에는 시각을 붙이고, 추가 화면 검사는 확인 가능한 시각적 질문에만 적용한다. 실제 프롬프트 전문은 열람용 `.txt`, 정확한 JSON 스키마는 `.schema.json`에 있다. **실행기가 읽는 원본은 Python 상수**이므로 `.txt`만 고쳐도 실행 프롬프트가 바뀌지 않는다.

## 실행 조건과 명령

이것은 현재 코드의 작업공간 경로와 내부 87편 배치 조건을 유지한 공개용 핵심 파일 묶음이다. 영상·전사·추출 결과·개별 판정 자료는 포함하지 않는다. 이 파일만으로 내부 최종 JSON을 그대로 재생성할 수는 없다. 필요한 파일 위치와 필드는 [INPUTS.md](INPUTS.md)에 있다.

Windows PowerShell에서 `actual/`을 프로젝트 루트로 두고 실행한다. FFmpeg, 로컬 ASR 모델, `faster-whisper`·`numpy`, 로그인된 Codex CLI가 필요하다. 아래 명령은 **입력을 별도로 준비한 뒤** 사용하는 실행법이며, 이 공개 정리에서는 실제 영상이나 모델을 새로 실행하지 않았다.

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

기본 호출은 ChatGPT 로그인 Codex CLI의 `codex exec`다. `--api-slots 1`을 주면 예산 장부를 거치는 Responses API도 시도하며 슬롯 부족이나 API 실패 시 CLI로 이어질 수 있다. API 키는 환경변수 또는 로컬 `.env`에서 읽는다. 소스에 키를 넣거나 `.env`를 공개하지 않는다. `extraction_api_budget.py`의 30달러 한도와 단가는 당시 실험 설정이며 현재 요금 안내가 아니다.

코드는 입력 해시와 요청 지문, 모델·추론 수준·프롬프트·이미지 해시·스키마, 응답 및 사용량을 로컬 실행 기록에 남긴다. **로컬 완료 결과 재사용**과 서비스의 입력 토큰 캐시 적중은 서로 다른 값이다. 상세 호출·재개 조건은 [PIPELINE.md](PIPELINE.md)에 적었다.

## 공개 범위

이 폴더에는 소스, 일반 지시, JSON 형식, 설명만 둔다. 실제 영상·음성·프레임·전사·추출 본문·개별 검수·시험지·응답·인증 정보는 넣지 않는다. 저장소에 이미 공개한 롱폼–쇼츠 구간 자료와 추출 본문은 별개다. 전체 추출의 의미 정확성이나 모든 기록의 인간 검수 완료를 이 코드 묶음의 구조 검사만으로 주장하지 않는다.
