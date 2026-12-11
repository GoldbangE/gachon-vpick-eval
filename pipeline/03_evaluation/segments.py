"""Select short-form text from time-aligned long-form records.

Adapted from the project's actual segment_text_input.py. This module never
reads the exam or answer key and makes no model call.
"""
from __future__ import annotations

from collections import Counter
from decimal import Decimal, InvalidOperation
import hashlib
import json
import re
from pathlib import Path
MAX_END_OVERRUN = Decimal("0.050")  # At most about one final video frame.


def number(value: object) -> Decimal:
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"Invalid time: {value!r}") from exc
    if not result.is_finite():
        raise ValueError(f"Non-finite time: {value!r}")
    return result


def seconds(value: Decimal) -> float:
    return float(value.quantize(Decimal("0.000001")))


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def parse_segments_ms(value: str) -> list[tuple[Decimal, Decimal]]:
    """Preserve CSV playback order; do not sort by source time."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Empty source segments")
    segments = []
    for part in re.split(r"[;,|]+", value):
        match = re.fullmatch(r"\s*(\d+)\s*-\s*(\d+)\s*", part)
        if not match:
            raise ValueError(f"Invalid source segment: {part!r}")
        start_ms, end_ms = (int(x) for x in match.groups())
        if end_ms <= start_ms:
            raise ValueError(f"Empty/reversed source segment: {part!r}")
        segments.append((Decimal(start_ms) / 1000, Decimal(end_ms) / 1000))
    return segments


def parse_reference_spans(rows: list[dict]) -> list[tuple[Decimal, Decimal]]:
    """Use verified fine spans, never merged reference_segments with gaps."""
    ordered = sorted(rows, key=lambda r: int(r["span_index"]))
    if [int(r["span_index"]) for r in ordered] != list(range(1, len(ordered) + 1)):
        raise ValueError("Missing or duplicate reference span index")
    spans = []
    for row in ordered:
        start, end = number(row["long_start_s"]), number(row["long_end_s"])
        if start < 0 or end <= start:
            raise ValueError(f"Invalid reference span: {row}")
        spans.append((start, end))
    if not spans:
        raise ValueError("Reference has no verified fine span")
    return spans


def ordered_runs(segments: list[tuple[Decimal, Decimal]], duration: Decimal):
    """Merge only seamless segments that are adjacent *in playback order*."""
    if not segments:
        raise ValueError("A short must have at least one source segment")
    runs = []
    offset = Decimal(0)
    for start, end in segments:
        if start < 0 or end <= start or end > duration:
            raise ValueError(f"Segment outside source duration: {start}-{end}/{duration}")
        if runs and runs[-1][1] == start:
            runs[-1] = (runs[-1][0], end, runs[-1][2])
        else:
            runs.append((start, end, offset))
        offset += end - start
    return runs, offset


def normalize_final_cut(segments, duration):
    """Trim a <=50 ms end overrun; disclose it instead of hiding it."""
    normalized = []
    corrections = []
    for index, (start, end) in enumerate(segments):
        if end > duration and end - duration <= MAX_END_OVERRUN and start < duration:
            corrections.append({"segment_index": index, "original_end_sec": seconds(end),
                                "effective_end_sec": seconds(duration),
                                "trimmed_sec": seconds(end - duration)})
            end = duration
        normalized.append((start, end))
    return normalized, corrections


def support_intervals(record: dict, duration: Decimal):
    raw = record.get("source", {}).get("support_intervals") or []
    if not raw:
        return []
    spans = []
    for item in raw:
        start, end = number(item["start_sec"]), number(item["end_sec"])
        if start < 0 or end < start or end > duration:
            raise ValueError(f"Invalid support span for {record.get('id')}: {start}-{end}")
        spans.append((start, end))
    return spans


def span_in_run(span, run) -> bool:
    start, end = span
    left, right, _ = run
    if start == end:  # A sampled frame at the cut end is not visible.
        return left <= start < right
    return left <= start and end <= right


def overlaps(span, run) -> bool:
    start, end = span
    left, right, _ = run
    if start == end:
        return left <= start < right
    return start < right and left < end


def selection_status(record: dict, runs, duration: Decimal):
    if not isinstance(record.get("content"), str) or not record["content"].strip():
        return "no_content", []
    if record.get("verification", {}).get("outside_context_dependency"):
        return "outside_context_dependency", []
    spans = support_intervals(record, duration)
    if not spans:
        return "missing_support_time", []
    placements = []
    partial = False
    outside = False
    for span in spans:
        run = next((r for r in runs if span_in_run(span, r)), None)
        if run is None:
            if any(overlaps(span, r) for r in runs):
                partial = True
            else:
                outside = True
        else:
            placements.append((span[0] - run[0] + run[2], span[1] - run[0] + run[2]))
    if partial:
        return "boundary_or_partial_support", []
    if outside:
        return "partly_outside" if placements else "outside", []
    source_order = sorted(range(len(spans)), key=lambda i: (spans[i][0], i))
    playback_order = sorted(range(len(spans)), key=lambda i: (placements[i][0], i))
    if source_order != playback_order:
        return "reordered_support", []
    return "included", placements


def build_input(source: dict, segments: list[tuple[Decimal, Decimal]], *, short_id: str):
    duration = number(source["duration_sec"])
    effective_segments, corrections = normalize_final_cut(segments, duration)
    runs, short_duration = ordered_runs(effective_segments, duration)
    seen = set()
    records = []
    audit = []
    for record in source["records"]:
        source_id = record["id"]
        if source_id in seen:
            raise ValueError(f"Duplicate source record: {source_id}")
        seen.add(source_id)
        status, placements = selection_status(record, runs, duration)
        verification = record.get("verification", {})
        scoped = bool(verification.get("excluded_details"))
        audit.append({"source_record_id": source_id, "status": status,
                      "verbatim_suppressed": scoped if status == "included" else False})
        if status != "included":
            continue
        source_info = record.get("source", {})
        # Human-scoped records retain the old quote for audit. Reintroducing
        # that quote here would undo the narrowed human decision.
        item = {
            "mapped_relative_support_sec": [[seconds(a), seconds(b)] for a, b in placements],
            "content": record["content"].strip(),
            "verbatim": "" if scoped else (source_info.get("verbatim") or ""),
            "modality": source_info.get("modality") or "unknown",
            "uncertain": verification.get("upstream_model_status") != "supported",
        }
        # Never copy full-source persons, scenes, relations, source IDs,
        # outside-context notes, absolute times, or question-specific metadata.
        block = re.split(r"[_-]", source_id, maxsplit=1)[0]
        records.append((min(a for a, _ in placements), source_id, block, item))
    records.sort(key=lambda row: (row[0], row[1]))
    person_aliases = {}
    person_code = re.compile(r"(?<![A-Za-z0-9_])P\d{1,3}(?![A-Za-z0-9_])")
    for _, _, block, item in records:
        def replace_person(match):
            key = (block, match.group(0))
            if key not in person_aliases:
                person_aliases[key] = f"인물 {len(person_aliases) + 1}"
            return person_aliases[key]
        item["content"] = person_code.sub(replace_person, item["content"])
        item["verbatim"] = person_code.sub(replace_person, item["verbatim"])
    payload = {
        "timebase": "concatenated_source_segments_not_full_rendered_short",
        "mapped_source_duration_sec": seconds(short_duration),
        "records": [item for _, _, _, item in records],
    }
    report = {
        "source_video_id": source["video_id"],
        "short_id": short_id,
        "source_segments_sec": [[seconds(a), seconds(b)] for a, b in segments],
        "effective_segments_sec": [[seconds(a), seconds(b)] for a, b in effective_segments],
        "final_cut_corrections": corrections,
        "counts": dict(Counter(item["status"] for item in audit)),
        "verbatim_suppressed": sum(item["verbatim_suppressed"] for item in audit),
        "input_valid_for_solving": bool(records),
        "record_decisions": audit,
        # Audit-only identity map for matching frozen question evidence to the
        # exact record order shown to the solver. Never enters model_input.json.
        "included_record_ids_in_payload_order": [source_id for _, source_id, _, _ in records],
    }
    return payload, report
