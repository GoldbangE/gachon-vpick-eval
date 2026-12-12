"""v4: 구간화로 만든 후보 쇼츠를 Claude가 다시 순위 매긴다 (생성기 3단계, 리랭킹 버전만).

입력: 후보 목록 (segment.make_shorts가 k보다 많이 만든 것). 출력: 후보 ID 순서.
리랭킹 프롬프트에는 Judge 채점 기준표를 쓰지 않는다.
"""
from api import message_json, message_log, output_path, read_prompt, save_json, version_cfg, write_log
from load import load_scenes, scene_table, summary_text

STAGE = "rerank"

RERANK_SCHEMA = {
    "type": "object",
    "properties": {
        "ranking": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "cid": {"type": "string", "description": "후보 ID (예: C01)"},
                    "reason": {"type": "string"},
                },
                "required": ["cid", "reason"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["ranking"],
    "additionalProperties": False,
}


def _sec(ms: int) -> str:
    return f"{ms / 1000:.1f}"


def candidates_text(raw: dict, candidates: list[dict], include_summary: bool) -> str:
    """후보마다 구간 시간과, 구간 안에 들어가는 장면 설명·대사를 보여준다."""
    by_sid = {s["sid"]: s for s in scene_table(raw)}
    lines = []
    if include_summary:
        lines += ["[영상 전체 요약]", summary_text(raw), ""]
    lines.append("[후보 쇼츠 목록]")
    for i, c in enumerate(candidates):
        segs = c["segments"]
        total = sum(e - s for s, e in segs) / 1000
        times = ", ".join(f"{_sec(s)}s ~ {_sec(e)}s" for s, e in segs)
        lines.append(f"## C{i + 1:02d} (총 {total:.1f}초: {times})")
        for sid in c["sids"]:
            sc = by_sid[sid]
            lines.append(f"- {sid} {sc['name']}: {sc['description']}")
            # 잘린 구간이면 그 안에 들어가는 대사만
            speeches = [sp for sp in sc["speeches"]
                        if any(sp["end_ms"] > s and sp["start_ms"] < e for s, e in segs)]
            for sp in speeches:
                lines.append(f"  - 화자{sp['speaker']}: {sp['text']}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def build_params(youtube_id: str, version: str, cfg: dict, candidates: list[dict]) -> dict:
    vc = version_cfg(cfg, version)
    raw = load_scenes(youtube_id)
    return {
        "model": cfg["model"],
        "max_tokens": cfg["max_tokens"],
        "system": read_prompt(vc["rerank_prompt"]),
        "messages": [{"role": "user", "content": candidates_text(raw, candidates, vc["summary"])}],
        "output_config": {"effort": cfg["effort"], "format": {"type": "json_schema", "schema": RERANK_SCHEMA}},
    }


def fix_order(ranking: list[dict], n: int) -> tuple[list[int], dict]:
    """Claude가 준 순서를 후보 번호(0부터) 목록으로 바꾼다.
    없는 ID·중복은 버리고, 빠진 후보는 원래(점수) 순서대로 뒤에 붙인다. 고친 내용은 로그에 남긴다."""
    valid = {f"C{i + 1:02d}": i for i in range(n)}
    order, unknown, dup = [], [], []
    for r in ranking:
        idx = valid.get(r["cid"])
        if idx is None:
            unknown.append(r["cid"])
        elif idx in order:
            dup.append(r["cid"])
        else:
            order.append(idx)
    missing = [i for i in range(n) if i not in order]
    fixes = {"unknown_cids": unknown, "duplicate_cids": dup,
             "missing_cids": [f"C{i + 1:02d}" for i in missing]}
    return order + missing, fixes


def handle(youtube_id: str, version: str, repeat: int, mode: str, message, elapsed_sec,
           n_candidates: int) -> dict:
    log = message_log(STAGE, youtube_id, version, repeat, mode, message, elapsed_sec)
    result = message_json(message)
    if result is not None:
        order, fixes = fix_order(result["ranking"], n_candidates)
        log.update(fixes)
        save_json(output_path(version, "rerank", youtube_id, repeat), {"order": order, **result})
    elif message.stop_reason != "refusal":
        log["error"] = "응답 JSON을 읽지 못함"
    write_log(log)
    return log
