"""Judge 팀 전달 파일과 비용표를 만든다.

python src/export.py --version v1        # outputs/v1/v1_shorts.jsonl (쇼츠 1개 = 1줄)
python src/export.py --version v1 --candidate-repeat 1  # 3단계 평가용 후보 CSV
python src/export.py --ranked v1 v2 v3 v4  # 버전별·회차별 순위가 있는 통합 CSV
python src/export.py --costs             # logs/calls.jsonl 기준 버전·단계별 비용표

전달 형식:
  longform_id, version, repeat, rank, segments[[start_ms, end_ms], ...], scene_ids, score
  시간은 브이픽과 같은 ms. 정답 데이터셋은 초 단위라 비교할 때 맞춰야 한다.
"""
import argparse
import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

from api import LOG_PATH, ROOT, load_config, version_cfg

COLUMNS = ["youtube_id", "shortform_id", "segments_ms", "version", "repeat", "rank"]


def export(version: str, candidate_repeat: int | None = None) -> None:
    version_cfg(load_config(), version)
    src_dir = ROOT / "outputs" / version / "shorts"
    files = sorted(src_dir.glob("*.json"))
    if not files:
        raise SystemExit(f"{src_dir}에 결과가 없습니다. 먼저 run.py --version {version}")
    if candidate_repeat is not None:
        out = src_dir.parent / f"{version}_r{candidate_repeat}_candidates.csv"
        export_candidates([version], out, candidate_repeat)
        return
    out = ROOT / "outputs" / version / f"{version}_shorts.jsonl"
    n = 0
    with open(out, "w", encoding="utf-8") as f:
        for p in files:
            d = json.loads(p.read_text(encoding="utf-8"))
            for s in d["shorts"]:
                row = {
                    "longform_id": d["longform_id"],
                    "version": d["version"],
                    "repeat": d["repeat"],
                    "rank": s["rank"],
                    "segments": s["segments"],
                    "scene_ids": s["scene_ids"],
                    "score": s["score"],
                }
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
                n += 1
    print(f"{out.relative_to(ROOT)}: 결과 파일 {len(files)}개, 쇼츠 {n}개")


def candidate_row(video_id: str, version: str, repeat: int, short: dict) -> dict:
    segments = ";".join(f"{a}-{b}" for a, b in short["segments"])
    return {
        "youtube_id": video_id,
        "shortform_id": f"gen_{video_id}_{segments.replace(';', '_')}",
        "segments_ms": segments,
        "version": version,
        "repeat": repeat,
        "rank": short["rank"],
    }


def export_candidates(versions: list[str], out: Path, repeat: int | None = None) -> None:
    """같은 본편의 같은 구간은 버전이나 회차가 달라도 같은 ID로 내보낸다."""
    cfg = load_config()
    rows = []
    seen = set()
    for version in versions:
        version_cfg(cfg, version)
        src = ROOT / "outputs" / version / "shorts"
        files = sorted(src.glob("*.json" if repeat is None else f"*_r{repeat}.json"))
        if not files:
            raise SystemExit(f"{version}에 조건에 맞는 후보가 없습니다.")
        for path in files:
            item = json.loads(path.read_text(encoding="utf-8"))
            video, r = item["longform_id"], item["repeat"]
            key = (video, version, r)
            if (item["version"] != version or r < 1 or path.name != f"{video}_r{r}.json"
                    or key in seen or not item["shorts"]):
                raise ValueError(f"빈 결과, 잘못된 파일명 또는 중복 회차 {path.name}")
            seen.add(key)
            group = [candidate_row(video, version, r, short) for short in item["shorts"]]
            if ([row["rank"] for row in group] != list(range(1, len(group) + 1))
                    or len({row["shortform_id"] for row in group}) != len(group)):
                raise ValueError(f"잘못된 순위 또는 중복 구간 {path.name}")
            rows.extend(group)
    with out.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    print(f"{out.relative_to(ROOT)}: 후보 {len(rows)}개")


def costs() -> None:
    if not LOG_PATH.exists():
        print("logs/calls.jsonl이 없습니다")
        return
    rows = defaultdict(lambda: defaultdict(float))
    for line in LOG_PATH.read_text(encoding="utf-8").splitlines():
        log = json.loads(line)
        r = rows[(log["version"], log["stage"], log["mode"])]
        r["calls"] += 1
        if "error" in log and "stop_reason" not in log:
            r["errors"] += 1
            continue
        if log["stop_reason"] == "refusal":
            r["refusals"] += 1
        elif "error" in log:
            r["errors"] += 1
        for k in ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens",
                  "cost_usd"):
            r[k] += log.get(k, 0)
        if log.get("elapsed_sec") is not None:
            r["elapsed_sec"] += log["elapsed_sec"]

    head = ["버전", "단계", "방식", "호출", "거절", "오류", "입력", "출력", "캐시쓰기", "캐시읽기", "비용($)", "시간(초)"]
    print(" | ".join(head))
    print(" | ".join("---" for _ in head))
    for (version, stage, mode), r in sorted(rows.items()):
        print(" | ".join([
            version, stage, mode, f"{int(r['calls'])}", f"{int(r['refusals'])}", f"{int(r['errors'])}",
            f"{int(r['input_tokens']):,}", f"{int(r['output_tokens']):,}",
            f"{int(r['cache_creation_input_tokens']):,}", f"{int(r['cache_read_input_tokens']):,}",
            f"{r['cost_usd']:.4f}", "-" if mode == "batch" else f"{r['elapsed_sec']:.0f}",
        ]))
    print("\nBatch는 건별 시간이 없어서 logs/batches.jsonl의 보낸 시각·끝난 시각으로 계산한다")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser()
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--version")
    mode.add_argument("--ranked", nargs="+", metavar="VERSION", help="버전별 후보를 통합 CSV로 저장")
    p.add_argument("--candidate-repeat", type=int, help="해당 회차만 평가용 CSV로 저장")
    p.add_argument("--costs", action="store_true")
    args = p.parse_args()
    if args.candidate_repeat is not None and (not args.version or args.candidate_repeat < 1):
        p.error("--candidate-repeat에는 --version과 양의 회차 번호가 필요합니다.")
    if args.version:
        export(args.version, args.candidate_repeat)
    if args.ranked:
        export_candidates(args.ranked, ROOT / "outputs" / "generator.csv")
    if args.costs:
        costs()
    if not (args.version or args.ranked or args.costs):
        p.print_help()


if __name__ == "__main__":
    main()
