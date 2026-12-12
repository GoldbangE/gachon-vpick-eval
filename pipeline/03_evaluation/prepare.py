"""Prepare private evaluator inputs from reviewed exams and source intervals."""
from __future__ import annotations

import argparse
from collections import defaultdict
import csv
from hashlib import sha256
import json
from pathlib import Path

from evaluate import exam_for_model, safe_id, write_json
from metrics import eligible_ids, matched_rounds
from segments import build_input, number, parse_reference_spans, parse_segments_ms, support_intervals


def rows(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def file_hash(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def attach_evidence(exam, qa, source):
    """Freeze only scoring metadata, never the evidence quotes or original QA body."""
    questions = {item["id"]: item for item in qa}
    if len(qa) != len(questions) or set(questions) != {q["id"] for q in exam}:
        raise ValueError("QA and multiple-choice IDs must match exactly")
    duration = number(source["duration_sec"])
    records = {r["id"]: r for r in source["records"]}
    if len(records) != len(source["records"]):
        raise ValueError("Duplicate source record")
    for q in exam:
        qid = q["id"]
        ids = sorted({item["source_record_id"] for item in questions[qid]["evidence"]})
        if not ids or any(r not in records for r in ids):
            raise ValueError(f"Missing evidence record: {qid}")
        spans = [support_intervals(records[r], duration) for r in ids]
        if not all(spans):
            raise ValueError(f"Missing evidence time: {qid}")
        q["record_ids"] = ids
        q["support_sec"] = [[float(lo), float(hi)] for group in spans for lo, hi in group]


def compared_candidates(baseline, generated, expected):
    rounds, reason = matched_rounds(baseline, generated, expected)
    if reason:
        return [], [], reason
    if {s["shortform_id"] for s in baseline} & {s["shortform_id"] for s in generated}:
        raise ValueError("Use distinct IDs for VPICK and generated shorts")
    selected = {sid for row in rounds for side in ("vpick", "generator") for sid in row[side]}
    unique = {}
    for row in baseline + generated:
        sid = row["shortform_id"]
        if sid in selected:
            if sid in unique and unique[sid]["segments_ms"] != row["segments_ms"]:
                raise ValueError(f"Different segments for the same short ID: {sid}")
            unique[sid] = row
    return list(unique.values()), rounds, None


def prepare(source_dir: Path, exam_dir: Path, candidate_csv: Path,
            reference_pairs_csv: Path, reference_spans_csv: Path, out: Path,
            video_ids: set[str] | None = None, *, generator_csv: Path | None = None,
            full_exam: bool = False) -> dict:
    if generator_csv and full_exam:
        raise ValueError("Ranked comparisons require the pair-union protocol")
    if (out / "manifest.json").exists():
        raise FileExistsError("Prepared manifest already exists; choose another --out")
    finality_path = exam_dir / "finality.json"
    finality = read(finality_path)
    if finality.get("status") != "final_for_evaluation":
        raise ValueError("Exam dataset is not marked final_for_evaluation")
    candidates = defaultdict(list)
    for row in rows(candidate_csv):
        candidates[row["youtube_id"]].append(row)
    generated = defaultdict(list)
    expected = set()
    if generator_csv:
        for row in rows(generator_csv):
            if int(row["repeat"]) < 1 or not row["version"].strip():
                raise ValueError("A generator entry needs a version and positive repeat")
            expected.add((row["version"], int(row["repeat"])))
            generated[row["youtube_id"]].append(row)
        if not expected:
            raise ValueError("Empty generator CSV")
    references = defaultdict(list)
    slots = set()
    for row in rows(reference_pairs_csv):
        if not row["slot"] or row["slot"] in slots:
            raise ValueError("Missing or duplicate reference slot")
        slots.add(row["slot"])
        references[row["long_id"]].append(row)
    spans = defaultdict(list)
    for row in rows(reference_spans_csv):
        spans[row["slot"]].append(row)
    exam_files = sorted((exam_dir / "mcq_items" / "videos").glob("*/items.json"))
    if len(exam_files) != finality.get("videos"):
        raise ValueError("Finality manifest and exam video count differ")
    if sum(len(read(path)) for path in exam_files) != finality.get("included_questions"):
        raise ValueError("Finality manifest and exam question count differ")
    if video_ids is not None:
        found = {path.parent.name for path in exam_files}
        if not video_ids <= found:
            raise ValueError(f"Unknown video IDs: {sorted(video_ids - found)}")
        exam_files = [path for path in exam_files if path.parent.name in video_ids]
    if not exam_files:
        raise ValueError("No exam files")
    groups, excluded = [], []
    all_shorts = set()
    input_hashes = {str(path.resolve()): file_hash(path) for path in
                    (candidate_csv, reference_pairs_csv, reference_spans_csv)}
    if generator_csv:
        input_hashes[str(generator_csv.resolve())] = file_hash(generator_csv)
    for exam_path in exam_files:
        video_id = safe_id(exam_path.parent.name)
        entries_to_score = candidates[video_id]
        rounds = []
        if not full_exam:
            reason = None
            if not references[video_id]:
                reason = "no_reference"
            elif not entries_to_score:
                reason = "no_candidate"
            elif generator_csv:
                entries_to_score, rounds, reason = compared_candidates(
                    entries_to_score, generated[video_id], expected)
            if reason:
                excluded.append({"video_id": video_id, "reason": reason})
                continue
        source_path = source_dir / f"{video_id}.json"
        source = read(source_path)
        if source["video_id"] != video_id:
            raise ValueError(f"Source ID differs from exam: {video_id}")
        raw_exam = read(exam_path)
        if not raw_exam:
            raise ValueError(f"Empty exam: {video_id}")
        exam = [{"id": item["source_question_id"], "question": item["question"],
                 "options": item["options"], "correct_option": item["correct_option"]}
                for item in raw_exam]
        exam_for_model(exam)
        if not full_exam:
            qa_path = exam_dir / "qa_items" / "videos" / video_id / "items.json"
            attach_evidence(exam, read(qa_path), source)
            input_hashes[str(qa_path.resolve())] = file_hash(qa_path)
        input_hashes[str(source_path.resolve())] = file_hash(source_path)
        input_hashes[str(exam_path.resolve())] = file_hash(exam_path)
        shorts, prepared = [], []
        empty_reference = False
        for kind, entries in (("reference", references[video_id]),
                              ("candidate", entries_to_score)):
            for row in entries:
                short_id = safe_id(row["short_id"] if kind == "reference"
                                   else row["shortform_id"])
                if short_id in all_shorts:
                    raise ValueError(f"Duplicate short ID: {short_id}")
                all_shorts.add(short_id)
                cuts = (parse_reference_spans(spans[row["slot"]]) if kind == "reference"
                        else parse_segments_ms(row["segments_ms"]))
                material, audit = build_input(source, cuts, short_id=short_id)
                if generator_csv and kind == "reference" and not material["records"]:
                    empty_reference = True
                    break
                short = {"short_id": short_id, "kind": kind}
                if not full_exam:
                    included = audit["included_record_ids_in_payload_order"]
                    short["eligible_ids"] = sorted(eligible_ids(exam, included))
                    short["segments_sec"] = audit["effective_segments_sec"]
                shorts.append(short)
                prepared.append((short_id, material, audit))
            if empty_reference:
                break
        if empty_reference:
            excluded.append({"video_id": video_id, "reason": "empty_reference"})
            continue
        write_json(out / "exams" / f"{video_id}.json", exam)
        for sid, material, audit in prepared:
            write_json(out / "inputs" / f"{sid}.json", material)
            write_json(out / "audits" / f"{sid}.json", audit)
        groups.append({"video_id": video_id, "shorts": shorts, "rounds": rounds,
                       "human_review_complete": all(item.get("human_review_complete") is True
                                                    for item in raw_exam),
                       "question_count": len(exam)})
    manifest = {"protocol": "prepared_common_exam_v1" if full_exam else "prepared_pair_union_v2",
                "groups": groups, "ranked": bool(generator_csv), "excluded": excluded,
                "source_sha256": input_hashes,
                "exam_finality_sha256": file_hash(finality_path),
                "dataset_status": finality["status"]}
    write_json(out / "manifest.json", manifest)
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument("--exam-dir", type=Path, required=True)
    parser.add_argument("--candidate-csv", type=Path, required=True)
    parser.add_argument("--generator-csv", type=Path, help="Match VPICK top-k to each generator round")
    parser.add_argument("--full-exam", action="store_true", help="Legacy full-exam information-only run")
    parser.add_argument("--reference-pairs-csv", type=Path, required=True)
    parser.add_argument("--reference-spans-csv", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--video-id", action="append")
    args = parser.parse_args()
    manifest = prepare(args.source_dir, args.exam_dir, args.candidate_csv,
                       args.reference_pairs_csv, args.reference_spans_csv, args.out,
                       set(args.video_id) if args.video_id else None,
                       generator_csv=args.generator_csv, full_exam=args.full_exam)
    print(json.dumps({"longforms": len(manifest["groups"]), "excluded": len(manifest["excluded"]),
                      "shorts": sum(len(g["shorts"]) for g in manifest["groups"]),
                      "dataset_status": manifest["dataset_status"],
                      "all_items_human_reviewed": all(g["human_review_complete"]
                                                     for g in manifest["groups"])},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
