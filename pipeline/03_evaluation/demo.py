"""A fully synthetic, offline walk-through. No model, key or project dataset is used."""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import evaluate
from dataset import build_exam
from prepare import prepare


def write_csv(path, *rows):
    with path.open("x", encoding="utf-8", newline="") as f:
        csv.writer(f).writerows(rows)


def synthetic_files(root):
    """Invent a timeline with a repeated fact and a question outside both cuts."""
    records = []
    for i, (time, text) in enumerate([(1, "red"), (5, "blue"), (7, "green"),
                                      (11, "white"), (8, "red")], 1):
        records.append({"id": f"R{i}", "content": f"Marker {i if i != 5 else 1}: {text}",
                        "source": {"support_intervals": [{"start_sec": time, "end_sec": time + 1}]},
                        "verification": {"upstream_model_status": "supported"}})
    evaluate.write_json(root / "source" / "demo.json",
                        {"video_id": "demo", "duration_sec": 12, "records": records})
    options = dict(zip("ABCDE", ["red", "blue", "green", "white", "black"]))
    drafts = [{"id": f"Q{i}", "question": f"What color is marker {i}?", "options": options,
               "correct_option": key, "record_ids": [f"R{i}"], "blind": "U", "informed": key}
              for i, key in enumerate("ABCD", 1)]
    drafts.append({**drafts[0], "id": "Q5", "blind": "A"})  # Discard a blind success.
    evaluate.write_json(root / "drafts" / "demo.json", drafts)


def synthetic_intervals(root):
    write_csv(root / "pairs.csv", ["slot", "short_id", "long_id"], [1, "ref", "demo"])
    write_csv(root / "spans.csv", ["slot", "span_index", "long_start_s", "long_end_s"],
              [1, 1, 0, 6])
    write_csv(root / "candidates.csv", ["youtube_id", "shortform_id", "segments_ms", "rank"],
              ["demo", "cand", "4000-10000", 1])
    write_csv(root / "generator.csv",
              ["youtube_id", "shortform_id", "segments_ms", "version", "repeat", "rank"],
              ["demo", "gen", "0-6000", "sample", 1, 1])


def mock_answer(payload, *_):
    # Chosen responses illustrate the scoring rule, not a model's ability.
    reference = payload["short_material"]["records"][0]["content"].startswith("Marker 1:")
    answers = {"Q1": ("A", [1]), "Q2": ("B", [2])} if reference else {
        "Q1": ("A", [3]), "Q3": ("C", [2])}
    rows = []
    for q in payload["exam"]:
        if set(q) != {"id", "question", "options"}:
            raise ValueError("Unexpected private fields in model question")
        choice, evidence = answers.get(q["id"], ("U", []))
        rows.append({"id": q["id"], "selected": choice, "evidence_record_numbers": evidence})
    return {"answers": rows}, {"synthetic": True}


def run(root: Path, ranked=False):
    synthetic_files(root)
    return score_synthetic(root, ranked)


def score_synthetic(root: Path, ranked=False):
    synthetic_intervals(root)
    status = build_exam(root / "drafts", root / "exam", finalize=True)
    inputs, out = root / "prepared", root / "results"
    prepare(root / "source", root / "exam", root / "candidates.csv",
            root / "pairs.csv", root / "spans.csv", inputs,
            generator_csv=root / "generator.csv" if ranked else None)
    plan = evaluate.load_plan(inputs, out, "synthetic-offline", "none")
    with patch.object(evaluate, "call_api", side_effect=mock_answer):
        for group in plan["groups"]:
            for short in group["shorts"]:
                evaluate.run_short(inputs, out, group, short, plan["model"], "none", "", 1)
    report = evaluate.report(inputs, out, plan)
    print(json.dumps({"synthetic": True, "screen": status, "mean_scores": report["mean_scores"]},
                     indent=2))
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="Keep synthetic files in a new directory")
    parser.add_argument("--ranked", action="store_true", help="Include an equally sized generator list")
    args = parser.parse_args()
    if args.out:
        args.out.mkdir(parents=True, exist_ok=False)
        run(args.out, args.ranked)
    else:
        with TemporaryDirectory() as temp:
            run(Path(temp), args.ranked)
