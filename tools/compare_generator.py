"""본편별 참조 구간 커버리지와 후보 한 개의 최고 시간 IoU를 검산한다.

입력은 구간 CSV 두 개 또는 생성기 JSONL과 VPICK 구간 CSV다.
공개 SQL에 있는 병합 후 참조 구간을 사용한다. 문항 평가는 별도 단계다.
"""
import argparse
import csv
import json
import sqlite3
import sys
from collections import defaultdict
from contextlib import closing
from decimal import Decimal
from pathlib import Path
from statistics import mean

SQL = Path(__file__).resolve().parents[1] / "data" / "vpick_reference_links.sql"


def union(intervals):
    result = []
    for start, end in sorted(intervals):
        if not 0 <= start < end:
            raise ValueError(f"잘못된 구간 {start}, {end}")
        if result and start <= result[-1][1]:
            result[-1] = result[-1][0], max(result[-1][1], end)
        else:
            result.append((start, end))
    return result


def length(intervals):
    return sum(end - start for start, end in intervals)


def metrics(reference, candidates):
    """시간 단위는 초. 중복된 시각은 한 번만 센다."""
    ref = union(reference)
    if not ref or not candidates:
        raise ValueError("참조와 후보 구간이 모두 필요합니다.")

    def overlap(cuts):
        return sum(max(0, min(b, d) - max(a, c)) for a, b in ref for c, d in cuts)

    covered = union(candidates)
    coverage = overlap(covered) / length(ref)
    best = max(overlap([cut]) / length(union(ref + [cut])) for cut in candidates)
    return coverage, best, len(candidates), length(covered)


def references():
    intervals = defaultdict(list)
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript(SQL.read_text(encoding="utf-8-sig"))
        for video, start, end in db.execute("""
            SELECT longform_id, longform_start_s, longform_end_s
            FROM video_pairs JOIN reference_segments USING (sample_no)
        """):
            intervals[video].append((Decimal(str(start)), Decimal(str(end))))
    return intervals


def read_rows(path, baseline=False):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        if not baseline and path.suffix.lower() == ".jsonl":
            for line in stream:
                row = json.loads(line)
                # 생성기는 후보 하나에 연속 구간 하나를 출력한다.
                [(start, end)] = row["segments"]
                yield (row["longform_id"], row["version"], int(row["repeat"]),
                       int(row["rank"]), (Decimal(start) / 1000, Decimal(end) / 1000))
        else:
            for row in csv.DictReader(stream):
                version, repeat = ("VPICK", 1) if baseline else (row["version"], int(row["repeat"]))
                if row.get("segments_ms"):
                    start, end = row["segments_ms"].split("-")
                    cut = Decimal(start) / 1000, Decimal(end) / 1000
                else:
                    cut = Decimal(row["start_sec"]), Decimal(row["end_sec"])
                yield row["youtube_id"], version, repeat, int(row["rank"]), cut


def compare(generated, vpick):
    refs = references()
    groups = defaultdict(lambda: defaultdict(lambda: defaultdict(dict)))
    for path, baseline in [(vpick, True)] + [(p, False) for p in generated]:
        for video, version, repeat, rank, cut in read_rows(path, baseline):
            if not baseline and version == "VPICK":
                raise ValueError("VPICK은 비교 기준 이름입니다.")
            ranked = groups[version][video][repeat]
            if rank in ranked or rank < 1 or repeat < 1:
                raise ValueError(f"중복 또는 잘못된 순위·회차 {video} {version} {repeat} {rank}")
            ranked[rank] = cut

    if len(groups) < 2 or "VPICK" not in groups:
        raise ValueError("비교할 생성기 결과와 VPICK 결과가 필요합니다.")
    videos = set(refs).intersection(*(set(group) for group in groups.values()))
    if not videos:
        raise ValueError("공통 본편이 없습니다.")
    print(f"공통 본편 {len(videos)}편 · 제공된 후보 전체 사용")
    print("방식 | 반복 | 커버리지 | 최고 IoU | 후보 수 | 합집합 길이(초) | 커버 0% 본편 수")
    for version, group in sorted(groups.items()):
        repeats = set().union(*group.values())
        per_video = []
        for video in sorted(videos):
            if set(group[video]) != repeats:
                raise ValueError(f"{video} {version}의 반복 결과가 빠졌습니다.")
            for ranked in group[video].values():
                if sorted(ranked) != list(range(1, len(ranked) + 1)):
                    raise ValueError(f"{video} {version}의 순위가 빠졌습니다.")
            trials = [metrics(refs[video], list(ranked.values())) for ranked in group[video].values()]
            per_video.append(tuple(map(mean, zip(*trials))))
        coverage, iou, count, seconds = map(mean, zip(*per_video))
        zero = sum(row[0] == 0 for row in per_video)
        print(f"{version} | {len(repeats)} | {coverage:.2%} | {iou:.3f} | "
              f"{count:.1f} | {seconds:.1f} | {zero}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--generated", type=Path, nargs="+", required=True)
    parser.add_argument("--vpick", type=Path, required=True)
    args = parser.parse_args()
    compare(args.generated, args.vpick)
