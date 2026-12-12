"""가상의 장면과 미리 정한 응답으로 구간 선택 및 평가기 입력을 확인한다."""
import csv
import sys

from api import load_config
from export import COLUMNS, candidate_row
from load import scene_table
from rerank import fix_order
from run import select_shorts
from segment import make_shorts


def example():
    """종이 다리 실험을 세 장면으로 구성한 합성 입력. 시각은 밀리초다."""
    scenes = []
    for i, (start, end, title) in enumerate([
        (0, 20000, "종이를 접는 방법"),
        (20000, 60000, "종이 다리 만들기"),
        (60000, 140000, "다리가 버틴 무게 공개"),
    ], 1):
        scenes.append({
            "scene_id": f"demo-{i}", "start_ms": start, "end_ms": end,
            "scene_name": title, "description": title,
            "persons": [], "speeches": [],
        })
    scenes[-1]["speeches"].append({
        "speaker_id": "A", "start_ms": 80000, "end_ms": 135000,
        "text": "책 세 권을 올려도 버팁니다.",
    })
    return {"summary": {"description": "종이 다리 하중 실험", "persons": []}, "data": scenes}


def demo():
    cfg = load_config()
    scenes = scene_table(example())
    scores = {"S01": 8, "S02": 9, "S03": 6}
    candidates = make_shorts(scenes, scores, cfg["candidates"], cfg["target_sec"] * 1000)
    # 실제 API를 호출하지 않고 두 번째 후보를 먼저 고른 응답을 사용한다.
    order, _ = fix_order([{"cid": "C02"}, {"cid": "C01"}], len(candidates))
    ids = {s["sid"]: s["scene_id"] for s in scenes}
    return select_shorts(candidates, ids, cfg["k"], order)


if __name__ == "__main__":
    writer = csv.DictWriter(sys.stdout, fieldnames=COLUMNS, lineterminator="\n")
    writer.writeheader()
    for short in demo():
        writer.writerow(candidate_row("demo", "v4", 1, short))
