"""Offline pair metrics and equal-opportunity aggregation. All times are in seconds."""
from __future__ import annotations

from collections import Counter, defaultdict
from math import isfinite
from statistics import fmean

EPS = 1e-7
METRICS = ("time_iou", "information_iou", "hybrid")


def partition(reference, candidate):
    """Return reference-only, shared and candidate-only regions, counting overlaps once."""
    events = defaultdict(Counter)
    for side, spans in enumerate((reference, candidate)):
        if not spans:
            raise ValueError("Each short needs at least one source interval")
        for lo, hi in spans:
            if not (isfinite(lo) and isfinite(hi) and 0 <= lo < hi):
                raise ValueError("Invalid source interval")
            events[lo][side] += 1
            events[hi][side] -= 1
    regions = {1: [], 2: [], 3: []}
    active, prev = Counter(), None
    for t in sorted(events):
        mask = int(active[0] > 0) + 2 * int(active[1] > 0)
        if mask and t - prev > EPS:
            parts = regions[mask]
            if parts and prev - parts[-1][1] <= EPS:
                parts[-1] = (parts[-1][0], t)
            else:
                parts.append((prev, t))
        active.update(events[t])
        prev = t
    return regions[1], regions[3], regions[2]


def covered(span, region):
    """Frame points belong to [start, end). Intervals require full containment."""
    lo, hi = span
    if not (isfinite(lo) and isfinite(hi) and 0 <= lo <= hi):
        raise ValueError("Invalid evidence interval")
    if hi - lo <= EPS:
        return any(x - EPS <= lo < y - EPS for x, y in region)
    return any(x - EPS <= lo and hi <= y + EPS for x, y in region)


def jaccard(left, right):
    union = left | right
    return len(left & right) / len(union) if union else 0.0


def eligible_ids(exam, included_record_ids):
    """Any linked record is sufficient for selecting a question, not for answering it."""
    included = set(included_record_ids)
    return {q["id"] for q in exam if included.intersection(q["record_ids"])}


def pair_metrics(ref, cand, correct, support):
    """Restrict both answer sets to this pair, even for a multi-reference request."""
    mask = set(ref["eligible_ids"]) | set(cand["eligible_ids"])
    r = correct[ref["short_id"]] & mask
    v = correct[cand["short_id"]] & mask
    left, middle, right = partition(ref["segments_sec"], cand["segments_sec"])
    a, b, c = (sum(hi - lo for lo, hi in region) for region in (left, middle, right))
    total = a + b + c
    if total <= EPS:
        raise ValueError("No measurable source time")
    if any(not support.get(q) for q in mask):
        raise ValueError("Missing question support")
    # With no shared time, credit all shared facts, including repeated facts.
    if b:
        ra = {q for q in r if all(covered(s, left) for s in support[q])}
        vc = {q for q in v if all(covered(s, right) for s in support[q])}
    else:
        ra, vc = r, v
    info = jaccard(r, v)
    hybrid = (b + a * jaccard(ra, v) + c * jaccard(vc, r)) / total if b else info
    return {"reference": ref["short_id"], "candidate": cand["short_id"],
            "exam_size": len(mask), "reference_correct": len(r), "candidate_correct": len(v),
            "intersection": len(r & v), "union": len(r | v),
            "reference_only_sec": a, "shared_sec": b, "candidate_only_sec": c,
            "time_iou": b / total, "information_iou": info, "hybrid": hybrid}


def ranked_ids(entries):
    """Rank is a precomputed selection order, never a scoring weight."""
    ordered = sorted(entries, key=lambda row: int(row["rank"]))
    if [int(row["rank"]) for row in ordered] != list(range(1, len(ordered) + 1)):
        raise ValueError("Ranks must be unique and contiguous from 1")
    ids = [row["shortform_id"] for row in ordered]
    if len(set(ids)) != len(ids):
        raise ValueError("Repeated candidate within a ranked list")
    return ids


def matched_rounds(vpick, generated, expected):
    """Build per-video candidate lists before reading any answers."""
    baseline = ranked_ids(vpick)
    by_round = defaultdict(list)
    for row in generated:
        by_round[row["version"], int(row["repeat"])].append(row)
    if set(by_round) != expected:
        return [], "missing_generator_round"
    rounds = []
    for version, repeat in sorted(expected):
        ids = ranked_ids(by_round[version, repeat])
        if len(ids) > len(baseline):
            return [], "insufficient_vpick_candidates"
        rounds.append({"version": version, "repeat": repeat, "k": len(ids),
                       "generator": ids, "vpick": baseline[:len(ids)]})
    return rounds, None


def best_scores(ref_ids, candidates, table):
    """Find a best candidate independently for each reference AND each metric."""
    best = {}
    for rid in ref_ids:
        choices = [table[rid, cid] for cid in candidates]
        best[rid] = {}
        for metric in METRICS:
            row = max(choices, key=lambda item: item[metric])
            best[rid][metric] = {"candidate": row["candidate"], "score": row[metric]}
    return {"best_per_reference": best,
            "scores": {m: fmean(values[m]["score"] for values in best.values()) for m in METRICS}}


def score_video(group, correct, support):
    refs = [s for s in group["shorts"] if s["kind"] == "reference"]
    candidates = [s for s in group["shorts"] if s["kind"] == "candidate"]
    if not refs or not candidates:
        raise ValueError("Missing references or candidates")
    table = {(r["short_id"], c["short_id"]): pair_metrics(r, c, correct, support)
             for r in refs for c in candidates}
    ref_ids = [s["short_id"] for s in refs]
    result = {"pair_scores": list(table.values())}
    if not group.get("rounds"):
        result.update(best_scores(ref_ids, [s["short_id"] for s in candidates], table))
    else:
        result["rounds"] = [
            {**{k: row[k] for k in ("version", "repeat", "k")},
             **{side: best_scores(ref_ids, row[side], table) for side in ("vpick", "generator")}}
            for row in group["rounds"]]
    return result


def aggregate(groups, ranked):
    """Average repeats within each video, then weight each completed video equally."""
    completed = [g for g in groups if g["status"] == "complete"]
    if not completed:
        return None
    if not ranked:
        return {m: fmean(g["scores"][m] for g in completed) for m in METRICS}
    by_version = defaultdict(list)
    for group in completed:
        repeats = defaultdict(list)
        for row in group["rounds"]:
            repeats[row["version"]].append(row)
        for version, runs in repeats.items():
            by_version[version].append({
                side: {m: fmean(row[side]["scores"][m] for row in runs) for m in METRICS}
                for side in ("vpick", "generator")})
    return {version: {side: {m: fmean(g[side][m] for g in videos) for m in METRICS}
                      for side in ("vpick", "generator")}
            for version, videos in by_version.items()}
