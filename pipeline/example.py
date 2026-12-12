"""Run all stages on either a synthetic video (offline) or the public Chowbus cooking example."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

from preview import generate

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "03_evaluation"))
from demo import score_synthetic, write_csv

COOKING_HASH = "e19c1654bbdb7f2354a85ae4624cac04ed9d48dfa8e9f373522ce6f76ac26c8f"


def run(script, *args):
    code = subprocess.call([sys.executable, "-B", "-X", "utf8", str(HERE / script),
                            *(str(arg) for arg in args)])
    if code:
        raise SystemExit(code)


def offline(root, ffmpeg):
    clip = root / "extract" / "demo.mp4"
    run("01_extraction/extract.py", "demo", "--out", root / "extract",
        "--source-dir", root / "source", "--ffmpeg", ffmpeg)
    run("02_exam_generation/generate.py", "--source", root / "source/demo.json",
        "--work", root / "question_work", "--out", root / "drafts", "--mock")
    score_synthetic(root, ranked=True)
    return clip, "demo"


def cooking(root, args):
    # Only the verified public clip can use these illustrative reference/candidate cuts.
    clip = args.cooking_video.resolve(strict=True)
    if hashlib.sha256(clip.read_bytes()).hexdigest() != COOKING_HASH:
        raise ValueError("Use the linked Chowbus WebM example. Use the separate stages for other files.")
    if clip.drive.lower() != root.drive.lower():
        raise ValueError("Place the video and the output directory on the same drive")
    common = ["--model", args.model, "--backend", args.backend]
    if args.env_file:
        common += ["--env-file", args.env_file]
    config = {"id": "cooking", "source_sha256": COOKING_HASH, "model": args.model, "backend": args.backend}
    settings = root / "example.json"
    if settings.exists():
        if json.loads(settings.read_text(encoding="utf-8")) != config:
            raise ValueError("Choose a new output directory for a changed configuration")
    else:
        if any(root.iterdir()):
            raise ValueError("Use a new directory for the example")
        settings.write_text(json.dumps(config), encoding="utf-8")
    work, source = root / "extract", root / "source"
    review = work / "review.json"
    if not review.exists():
        run("01_extraction/extract.py", "extract", "--video", clip, "--video-id", "cooking",
            "--no-speech", "--out", work, "--ffmpeg", args.ffmpeg, *common)
    form = json.loads(review.read_text(encoding="utf-8-sig"))
    pending = [entry for entry in form["entries"] if entry["decision"] == "pending"]
    if pending:
        if not args.defer_uncertain:
            print(f"Review the flagged extraction records in {review}, then repeat this command.")
            raise SystemExit(2)
        for entry in pending:
            entry["decision"] = "auto_defer"
            entry["note"] = "Example only: omitted without human review."
        temp = review.with_suffix(".json.tmp")
        temp.write_text(json.dumps(form, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temp.replace(review)
        print(f"Automatically deferred {len(pending)} uncertain records without human review.")
    # Rebuild in memory and compare the full snapshot before reusing questions.
    run("01_extraction/extract.py", "finalize", "--work", work, "--source-dir", source)
    drafts, exam = root / "drafts", root / "exam"
    review_flags = ["--drop-pending"] if args.defer_uncertain else []
    run("02_exam_generation/generate.py", "--source", source / "cooking.json",
        "--work", root / "question_work", "--out", drafts, *review_flags, *common)
    if not (exam / "finality.json").exists():
        run("03_evaluation/dataset.py", "exam", "--drafts", drafts, "--out", exam, "--finalize")
    inputs, out = root / "prepared", root / "results"
    if not (inputs / "manifest.json").exists():
        if not (root / "pairs.csv").exists():
            write_csv(root / "pairs.csv", ["slot", "short_id", "long_id"], [1, "reference", "cooking"])
        if not (root / "spans.csv").exists():
            write_csv(root / "spans.csv", ["slot", "span_index", "long_start_s", "long_end_s"],
                      [1, 1, 7, 18], [1, 2, 35, 44])
        if not (root / "candidates.csv").exists():
            write_csv(root / "candidates.csv", ["youtube_id", "shortform_id", "segments_ms", "rank"],
                      ["cooking", "candidate", "12000-22000;42000-52000", 1])
        run("03_evaluation/prepare.py", "--source-dir", source, "--exam-dir", exam,
            "--reference-pairs-csv", root / "pairs.csv", "--reference-spans-csv", root / "spans.csv",
            "--candidate-csv", root / "candidates.csv", "--out", inputs)
    for command in ("prepare", "run", "report"):
        run("03_evaluation/evaluate.py", command, "--input-root", inputs, "--out", out, *common)
    return clip, "cooking"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--ffmpeg", default="ffmpeg")
    parser.add_argument("--cooking-video", type=Path, help="Use the public Chowbus cooking video and real model calls")
    parser.add_argument("--defer-uncertain", action="store_true",
                        help="Omit pending records and questions without claiming human review")
    parser.add_argument("--backend", choices=("api", "codex"))
    parser.add_argument("--model")
    parser.add_argument("--env-file", type=Path)
    args = parser.parse_args()
    root = args.out.resolve()
    if root.is_relative_to(HERE.parent):
        parser.error("Keep the example output outside the repository")
    if args.cooking_video:
        if not args.model or not args.backend:
            parser.error("--cooking-video requires an explicit --backend and --model")
        root.mkdir(parents=True, exist_ok=True)
        video, vid = cooking(root, args)
    else:
        if args.backend or args.model or args.env_file or args.defer_uncertain:
            parser.error("The synthetic example does not use a model or credentials")
        root.mkdir(parents=True, exist_ok=False)
        video, vid = offline(root, args.ffmpeg)
    generate(video, root / "source" / f"{vid}.json", root / "preview.html",
             root / "drafts" / f"{vid}.json", root / "results/report.json")
    print(root / "preview.html")


if __name__ == "__main__":
    main()
