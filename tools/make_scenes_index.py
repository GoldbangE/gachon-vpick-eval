"""생성기 입력 목록 data/scenes_index.json을 만든다 (유튜브 ID → scenes 파일).

data/compare/compare_{name}.json의 youtube_id로 같은 이름의 data/scenes/scenes_{name}.json을 찾는다.

is_fallback 장면(브이픽이 분석 못 한 임시 장면)이 전부인 영상은 skip=true로 표시한다 (생성기 기본 실행에서 빠짐).
사용: python tools/make_scenes_index.py
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COMPARE = ROOT / "data" / "compare"
SCENES = ROOT / "data" / "scenes"
OUT = ROOT / "data" / "scenes_index.json"


def main() -> None:
    index = {}
    for p in sorted(COMPARE.glob("compare_*.json")):
        c = json.loads(p.read_text(encoding="utf-8"))
        name = p.stem[len("compare_"):]
        scenes_path = SCENES / f"scenes_{name}.json"
        if not scenes_path.exists():
            print("scenes 없음:", name)
            continue
        data = json.loads(scenes_path.read_text(encoding="utf-8"))["data"]
        n_fallback = sum(1 for s in data if s.get("is_fallback"))
        index[c["youtube_id"]] = {
            "file": scenes_path.name,
            "title": c["title"],
            "n_scenes": len(data),
            "n_fallback": n_fallback,
            "skip": n_fallback == len(data),
        }
    index = dict(sorted(index.items()))
    if not index:
        raise SystemExit("대응하는 compare와 scenes 파일이 없습니다. 기존 목록을 유지합니다.")
    OUT.write_text(json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")
    skipped = [v["title"] for v in index.values() if v["skip"]]
    partial = [f'{v["title"][:20]} ({v["n_fallback"]}/{v["n_scenes"]})' for v in index.values()
               if v["n_fallback"] and not v["skip"]]
    print(f"{OUT.relative_to(ROOT)}: {len(index)}편, 생성기 대상 {len(index) - len(skipped)}편")
    print("빠짐 (장면 전부 임시):", skipped)
    print("일부 임시 장면:", partial)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
