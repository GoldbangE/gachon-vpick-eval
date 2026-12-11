"""Prepare private evaluator inputs from reviewed exams and source intervals."""
from __future__ import annotations

import argparse
from collections import defaultdict
import csv
from hashlib import sha256
import json
from pathlib import Path

from evaluate import safe_id, write_json
from segments import build_input, parse_reference_spans, parse_segments_ms


def rows(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def file_hash(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def prepare(source_dir: Path, exam_dir: Path, candidate_csv: Path,
            reference_pairs_csv: Path, reference_spans_csv: Path, out: Path,
            video_ids: set[str] | None = None) -> dict:
    if (out / "manifest.json").exists():
        raise FileExistsError("Prepared manifest already exists; choose another --out")
    finality_path = exam_dir / "finality.json"
    finality = read(finality_path)
    if finality.get("status") != "final_for_evaluation":
        raise ValueError("Exam dataset is not marked final_for_evaluation")
    candidates = defaultdict(list)
    for row in rows(candidate_csv):
        candidates[row["youtube_id"]].append(row)
    references = defaultdict(list)
    for row in rows(reference_pairs_csv):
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
    groups = []
    all_shorts = set()
    input_hashes = {str(path.resolve()): file_hash(path) for path in
                    (candidate_csv, reference_pairs_csv, reference_spans_csv)}
    for exam_path in exam_files:
        video_id = safe_id(exam_path.parent.name)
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
        write_json(out / "exams" / f"{video_id}.json", exam)
        input_hashes[str(source_path.resolve())] = file_hash(source_path)
        input_hashes[str(exam_path.resolve())] = file_hash(exam_path)
        shorts = []
        for kind, entries in (("reference", references[video_id]),
                              ("candidate", candidates[video_id])):
            for row in entries:
                short_id = safe_id(row["short_id"] if kind == "reference"
                                   else row["shortform_id"])
                if short_id in all_shorts:
                    raise ValueError(f"Duplicate short ID: {short_id}")
                all_shorts.add(short_id)
                cuts = (parse_reference_spans(spans[row["slot"]]) if kind == "reference"
                        else parse_segments_ms(row["segments_ms"]))
                material, audit = build_input(source, cuts, short_id=short_id)
                write_json(out / "inputs" / f"{short_id}.json", material)
                write_json(out / "audits" / f"{short_id}.json", audit)
                shorts.append({"short_id": short_id, "kind": kind})
        groups.append({"video_id": video_id, "shorts": shorts,
                       "human_review_complete": all(item.get("human_review_complete", False)
                                                    for item in raw_exam),
                       "question_count": len(exam)})
    manifest = {"protocol": "prepared_common_exam_v1", "groups": groups,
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
    parser.add_argument("--reference-pairs-csv", type=Path, required=True)
    parser.add_argument("--reference-spans-csv", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--video-id", action="append")
    args = parser.parse_args()
    manifest = prepare(args.source_dir, args.exam_dir, args.candidate_csv,
                       args.reference_pairs_csv, args.reference_spans_csv, args.out,
                       set(args.video_id) if args.video_id else None)
    print(json.dumps({"longforms": len(manifest["groups"]),
                      "shorts": sum(len(g["shorts"]) for g in manifest["groups"]),
                      "dataset_status": manifest["dataset_status"],
                      "all_items_human_reviewed": all(g["human_review_complete"]
                                                     for g in manifest["groups"])},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
