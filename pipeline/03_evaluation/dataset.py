"""Build local evaluation inputs from verified times or privately screened questions."""
from __future__ import annotations

import argparse
from collections import Counter
import csv
from pathlib import Path
import sqlite3

from evaluate import exam_for_model, read_json, safe_id, write_json

SQL = Path(__file__).resolve().parents[2] / "data" / "vpick_reference_links.sql"


def export_reference(out: Path):
    """Export only the verified fine spans, preserving playback order."""
    queries = {
        "pairs.csv": """SELECT sample_no AS slot, short_id, longform_id AS long_id
                        FROM video_pairs ORDER BY sample_no""",
        "verified_spans.csv": """SELECT sample_no AS slot, span_no AS span_index,
                        longform_start_s AS long_start_s, longform_end_s AS long_end_s
                        FROM verified_spans ORDER BY sample_no, span_no""",
    }
    db = sqlite3.connect(":memory:")
    try:
        db.executescript(SQL.read_text(encoding="utf-8-sig"))
        if db.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("Invalid reference links")
        out.mkdir(parents=True, exist_ok=False)
        for name, query in queries.items():
            cursor = db.execute(query)
            with (out / name).open("x", encoding="utf-8", newline="") as stream:
                writer = csv.writer(stream)
                writer.writerow([col[0] for col in cursor.description])
                writer.writerows(cursor)
    finally:
        db.close()


def screen(items):
    """Process a single immutable draft with two independently collected answer labels."""
    exam_for_model(items)
    mcq, qa = [], []
    counts = Counter()
    for item in items:
        if len({label.strip() for label in item["options"].values()}) != 5:
            raise ValueError("Expected five distinct options")
        blind, informed = item["blind"], item["informed"]
        if any(v not in tuple("ABCDEU") for v in (blind, informed)):
            raise ValueError("Expected A-E or U for both screens. Retry failed calls first.")
        key = item["correct_option"]
        if blind == key or informed != key:
            counts["excluded"] += 1
            continue
        records = item["record_ids"]
        if (not isinstance(records, list) or not records
                or not all(isinstance(r, str) and r.strip() for r in records)):
            raise ValueError("Each included question needs at least one evidence record ID")
        qa.append({"id": item["id"], "evidence": [{"source_record_id": r} for r in records]})
        mcq.append({"source_question_id": item["id"], "question": item["question"],
                    "options": item["options"], "correct_option": key,
                    "human_review_complete": item.get("human_review_complete") is True})
        counts["included"] += 1
    if not mcq:
        raise ValueError("No eligible questions for this video")
    return mcq, qa, counts


def build_exam(drafts: Path, out: Path, finalize: bool = False):
    """The caller confirms dataset-level finality explicitly, independent of individual reviews."""
    files = sorted(drafts.glob("*.json"))
    if not files:
        raise ValueError("Expected one screened JSON array per video")
    counts = Counter()
    output = {}
    for path in files:
        vid = safe_id(path.stem)
        mcq, qa, totals = screen(read_json(path))
        counts.update(totals)
        output[vid] = mcq, qa
    out.mkdir(parents=True, exist_ok=False)
    for vid, (mcq, qa) in output.items():
        for name, items in (("mcq_items", mcq), ("qa_items", qa)):
            write_json(out / name / "videos" / vid / "items.json", items)
    status = {"status": "final_for_evaluation" if finalize else "draft",
              "videos": len(files), "included_questions": counts["included"],
              "excluded_questions": counts["excluded"]}
    write_json(out / "finality.json", status)
    return status


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    reference = commands.add_parser("reference", help="Export the bundled reference SQL to two CSV files")
    reference.add_argument("--out", type=Path, required=True)
    exam = commands.add_parser("exam", help="Apply the blind/informed screen to private drafts")
    exam.add_argument("--drafts", type=Path, required=True)
    exam.add_argument("--out", type=Path, required=True)
    exam.add_argument("--finalize", action="store_true", help="Confirm this selection for evaluation")
    args = parser.parse_args()
    if args.command == "reference":
        export_reference(args.out)
    else:
        print(build_exam(args.drafts, args.out, args.finalize))
