"""Claude 호출 공통 부분: 설정, 비용 계산, 응답에서 JSON 꺼내기, 호출 로그.

score.py(장면 채점)와 rerank.py(v4 리랭킹)가 같이 쓴다.
"""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOG_PATH = ROOT / "logs" / "calls.jsonl"
KST = timezone(timedelta(hours=9))

# 실험 당시 비용 추정에 쓴 100만 토큰당 달러 단가(입력, 출력, 캐시 읽기). 현재 요금과 다를 수 있다.
PRICE_PER_MTOK = {"claude-opus-5-5": (4.0, 20.0, 0.20), "claude-sonnet-5-5": (2.0, 10.0, 0.20)}


def load_config() -> dict:
    with open(ROOT / "config.json", encoding="utf-8") as f:
        return json.load(f)


def version_cfg(cfg: dict, version: str) -> dict:
    """config.json versions 항목. 버전마다 프롬프트 파일, 요약 사용 여부, 리랭킹 여부만 다르다."""
    if version not in cfg["versions"]:
        raise KeyError(f"config.json versions에 {version}이 없습니다 ({', '.join(cfg['versions'])})")
    return cfg["versions"][version]


def read_prompt(name: str) -> str:
    return (ROOT / "prompts" / name).read_text(encoding="utf-8")


def usage_dict(usage) -> dict:
    return {
        "input_tokens": usage.input_tokens,
        "output_tokens": usage.output_tokens,
        "cache_creation_input_tokens": usage.cache_creation_input_tokens or 0,
        "cache_read_input_tokens": usage.cache_read_input_tokens or 0,
    }


def estimate_cost(model: str, u: dict, batch: bool = False) -> float:
    in_price, out_price, cache_read_price = PRICE_PER_MTOK[model]
    cost = (
        u.get("input_tokens", 0) * in_price
        + u.get("cache_creation_input_tokens", 0) * in_price * 1.25
        + u.get("cache_read_input_tokens", 0) * cache_read_price
        + u.get("output_tokens", 0) * out_price
    ) / 1e6
    return cost * 0.5 if batch else cost


def message_log(stage: str, youtube_id: str, version: str, repeat: int, mode: str,
                message, elapsed_sec: float | None) -> dict:
    """응답 1건의 기록. 거절(refusal)·잘림(max_tokens)도 그대로 남긴다."""
    u = usage_dict(message.usage)
    log = {
        "stage": stage,
        "youtube_id": youtube_id,
        "version": version,
        "repeat": repeat,
        "mode": mode,
        "time": datetime.now(KST).isoformat(timespec="seconds"),
        "model": message.model,
        "stop_reason": message.stop_reason,
        **u,
        "elapsed_sec": None if elapsed_sec is None else round(elapsed_sec, 2),
        "cost_usd": round(estimate_cost(message.model, u, batch=(mode == "batch")), 6),
    }
    if message.stop_reason == "refusal":
        log["refusal"] = {
            "category": getattr(message.stop_details, "category", None),
            "explanation": getattr(message.stop_details, "explanation", None),
        }
    return log


def message_json(message) -> dict | None:
    """structured output 응답의 text 블록을 JSON으로 읽는다. 거절·잘림·형식 오류면 None."""
    if message.stop_reason != "end_turn":
        return None
    text = next((b.text for b in message.content if b.type == "text"), None)
    if text is None:
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return None


def error_log(stage: str, youtube_id: str, version: str, repeat: int, mode: str, error: str) -> dict:
    """응답 자체를 못 받은 경우 (Batch errored/expired/canceled 등)."""
    return {
        "stage": stage,
        "youtube_id": youtube_id,
        "version": version,
        "repeat": repeat,
        "mode": mode,
        "time": datetime.now(KST).isoformat(timespec="seconds"),
        "error": error,
    }


def write_log(log: dict) -> None:
    LOG_PATH.parent.mkdir(exist_ok=True)
    with open(LOG_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(log, ensure_ascii=False) + "\n")


def save_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)


def output_path(version: str, kind: str, youtube_id: str, repeat: int) -> Path:
    """outputs/{버전}/{scores|candidates|rerank|shorts}/{유튜브 ID}_r{반복}.json"""
    return ROOT / "outputs" / version / kind / f"{youtube_id}_r{repeat}.json"
