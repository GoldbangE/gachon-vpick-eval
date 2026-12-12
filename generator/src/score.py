"""Claude로 장면별 점수를 매긴다 (생성기 1단계).

python src/score.py VIDEO_ID --version v1 --count-only   # 토큰 수와 예상 비용만 확인 (API 키 필요)
python src/score.py VIDEO_ID --version v1               # 1건 실제 호출 (점검용). 전체 실행은 run.py

모델·effort·max_tokens는 config.json에서 읽고 모든 버전에 똑같이 쓴다.
모델 고정이 실험 조건이라 refusal 시 다른 모델로 넘기는 fallback은 쓰지 않고, 거절 건은 로그에 남긴다.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import anthropic

from api import (ROOT, estimate_cost, load_config, message_json, message_log, output_path,
                 read_prompt, save_json, version_cfg, write_log)
from load import load_scenes, scene_table, to_prompt_text

STAGE = "score"

# structured output 스키마 (output_config.format). Batch에서도 그대로 쓰려고 Pydantic 대신 JSON 스키마로 둔다
SCORE_SCHEMA = {
    "type": "object",
    "properties": {
        "scores": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "sid": {"type": "string", "description": "장면 ID (예: S01)"},
                    "score": {"type": "number", "description": "0~10점"},
                    "reason": {"type": "string"},
                },
                "required": ["sid", "score", "reason"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["scores"],
    "additionalProperties": False,
}


def build_params(youtube_id: str, version: str, cfg: dict) -> dict:
    """messages.create / Batch 요청에 그대로 넣는 파라미터. 같은 영상이면 반복 회차와 상관없이 똑같다."""
    vc = version_cfg(cfg, version)
    raw = load_scenes(youtube_id)
    scenes_text = to_prompt_text(raw, include_summary=vc["summary"])
    return {
        "model": cfg["model"],
        "max_tokens": cfg["max_tokens"],
        "system": read_prompt(vc["prompt"]),
        # 반복 3회가 같은 입력이라 장면 목록 끝에 캐시 지점을 둔다
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": scenes_text, "cache_control": {"type": "ephemeral"}}
        ]}],
        "output_config": {"effort": cfg["effort"], "format": {"type": "json_schema", "schema": SCORE_SCHEMA}},
    }


def handle(youtube_id: str, version: str, repeat: int, mode: str, message, elapsed_sec) -> dict:
    """응답 1건을 검사해 로그를 남기고, 정상이면 outputs/{버전}/scores/에 저장한다."""
    log = message_log(STAGE, youtube_id, version, repeat, mode, message, elapsed_sec)
    result = message_json(message)
    if result is not None:
        expected = {s["sid"] for s in scene_table(load_scenes(youtube_id))}
        got = [s["sid"] for s in result["scores"]]
        log["missing_sids"] = sorted(expected - set(got))
        log["unknown_sids"] = sorted(set(got) - expected)
        log["duplicate_sids"] = sorted({s for s in got if got.count(s) > 1})
        save_json(output_path(version, "scores", youtube_id, repeat), result)
    elif message.stop_reason != "refusal":
        log["error"] = "응답 JSON을 읽지 못함"
    write_log(log)
    return log


def count_only(client: anthropic.Anthropic, params: dict) -> int:
    res = client.messages.count_tokens(
        model=params["model"], system=params["system"], messages=params["messages"],
        output_config=params["output_config"],
    )
    cost = estimate_cost(params["model"], {"input_tokens": res.input_tokens})
    print(f"입력 토큰: {res.input_tokens:,}  (입력만 약 ${cost:.4f}, Batch면 ${cost / 2:.4f}, {params['model']})")
    return res.input_tokens


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser()
    p.add_argument("youtube_id")
    p.add_argument("--version", default="v1")
    p.add_argument("--repeat", type=int, default=1)
    p.add_argument("--count-only", action="store_true")
    args = p.parse_args()

    import anthropic
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
    cfg = load_config()
    client = anthropic.Anthropic()
    params = build_params(args.youtube_id, args.version, cfg)

    if args.count_only:
        count_only(client, params)
        return
    t0 = time.time()
    message = client.messages.create(**params)
    log = handle(args.youtube_id, args.version, args.repeat, "direct", message, time.time() - t0)
    print(json.dumps(log, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
