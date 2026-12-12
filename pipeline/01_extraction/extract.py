"""Extract one local longform, review it, then export a time-aligned source JSON."""
from __future__ import annotations

import argparse
from collections import defaultdict
import hashlib
import json
import math
from pathlib import Path
import re
import subprocess
import sys

from extraction_schema import EXTRACTION, FOLLOWUP
from video_input import checked_transcript, duration, executable, sample_frames, sampling, transcribe

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from model_api import request_with_metadata, validate


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                         encoding="utf-8")
    temporary.replace(path)


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def file_hash(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def check_id(vid):
    if not isinstance(vid, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", vid):
        raise ValueError("Use only A-Z, a-z, 0-9, underscore or hyphen in --video-id")
    return vid


def prompts():
    source = (HERE / "PROMPTS.md").read_text(encoding="utf-8")
    blocks = re.findall(r"`{3}text\n(.*?)`{3}", source, flags=re.DOTALL)
    if len(blocks) != 5:
        raise ValueError("Unexpected extraction prompt layout")
    return blocks[0], blocks[2], blocks[3]


def overlap(transcript, lo, hi):
    return {k: v for k, v in transcript.items() if v[1] > lo and v[0] < hi}


def verify_spans(spans, seconds):
    if not isinstance(spans, list) or not spans:
        raise ValueError("Every retained record needs evidence times")
    for span in spans:
        start, end = span["start_sec"], span["end_sec"]
        if (any(type(t) not in (float, int) or not math.isfinite(t) for t in (start, end))
                or not 0 <= start <= end <= seconds):
            raise ValueError("Evidence outside source duration")


def validate_links(result, payload, seconds):
    for collection in ("persons", "scenes", "records", "relations"):
        ids = [item["id"] for item in result[collection]]
        if len(set(ids)) != len(ids) or any(not sid.strip() for sid in ids):
            raise ValueError(f"Duplicate or empty {collection} ID in {payload['chunk_id']}")
    available = set(payload["frames_sec"]) | set(payload["transcript_unverified"])
    scenes = {s["id"] for s in result["scenes"]}
    records = {r["id"] for r in result["records"]}
    for scene in result["scenes"]:
        verify_spans([scene], seconds)
        if not set(scene["evidence_ids"]) <= available:
            raise ValueError("Unknown scene evidence")
    for row in result["records"]:
        if not (row["content"].strip() and row["scene_id"] in scenes
                and row["evidence_ids"] and set(row["evidence_ids"]) <= available):
            raise ValueError(f"Invalid record or evidence link in {payload['chunk_id']}")
        verify_spans(row["support_intervals"], seconds)
    for link in result["relations"]:
        if not set(link["record_ids"]) <= records or not set(link["evidence_ids"]) <= available:
            raise ValueError("Unknown relation target")


def validate_followup(result, payload):
    targets = payload["targets"]
    items = result["items"]
    if len(items) != len(targets) or {x["id"] for x in items} != {row["id"] for row in targets}:
        raise ValueError("Follow-up IDs do not match the target batch")
    if any(not set(item["new_evidence_ids"]) <= set(payload["frames_sec"]) for item in items):
        raise ValueError("Unknown follow-up frame ID")


def request(args, name, prompt, payload, image_dir, schema, *, check_links, gap=False):
    model = (args.gap_model or args.model) if gap else args.model
    effort = "high" if gap else args.reasoning_effort
    images = [image_dir / f"{fid}.jpg" for fid in payload["frames_sec"]]
    config = dict(backend=args.backend, model=model, effort=effort, instructions=prompt,
                  payload=payload, schema=schema)
    signature = digest([config, [file_hash(image) for image in images]])
    path = args.out / "calls" / f"{name}.json"

    def checked(result):
        validate(result, schema)
        check_links(result)
        return result

    if path.exists():
        previous = read(path)
        if previous["request_sha256"] != signature:
            raise ValueError(f"Inputs changed for {name}. Choose a new --out directory.")
        try:
            return checked(previous.get("result"))
        except ValueError:
            # Older runs cached before checking links. Replace only after a valid response.
            print(f"Ignoring invalid cached output for {name}. Requesting it again.", file=sys.stderr)
    result, metadata = request_with_metadata(**config, images=images, env_file=args.env_file)
    checked(result)
    save(path, {"request_sha256": signature, "payload": payload, "result": result,
                "model": model, "effort": effort, "backend": args.backend, "metadata": metadata})
    return result


def followup(args, draft, transcript, regular_prompt, gap_prompt):
    """Provide optional visual evidence to the reviewer. Never silently change a claim."""
    batches = defaultdict(list)
    for row in draft["records"]:
        codes = set(row["uncertainty_codes"])
        if row["status"] != "uncertain":
            continue
        gap = "FRAME_GAP" in codes and row["type"] != "speech"
        visible = bool(codes & {"VISUAL_UNCLEAR", "ENTITY_AMBIGUOUS", "BOUNDARY_CONTEXT"})
        if gap or (visible and row["visual_followup_possible"] and row["visual_followup_question"].strip()):
            start = min(item["start_sec"] for item in row["support_intervals"])
            batches[gap, int(start // 30)].append(row)
    for (gap, bucket), targets in sorted(batches.items()):
        name = f"{'gap' if gap else 'visual'}-{bucket:04d}"
        spans = [s for row in targets for s in row["support_intervals"]]
        lo = max(0, min(s["start_sec"] for s in spans) - 2)
        hi = min(draft["duration_sec"], max(s["end_sec"] for s in spans) + 2)
        folder = args.out / "frames" / name
        frames = sample_frames(args.video, folder, args.ffmpeg, lo, hi, 4 if gap else 2, 960,
                               "N" if gap else "R")
        ids = list(frames)
        chosen = ids[::math.ceil(len(ids) / 100)]
        if chosen[-1] != ids[-1]:
            chosen.append(ids[-1])
        payload = {"frames_sec": {fid: frames[fid] for fid in chosen},
                   "transcript_unverified": overlap(transcript, lo, hi), "persons": draft["persons"],
                   "targets": [{**row, "allowed_frame_ids": chosen} for row in targets] if gap else targets}
        result = request(args, name, gap_prompt if gap else regular_prompt, payload, folder, FOLLOWUP,
                         check_links=lambda result: validate_followup(result, payload), gap=gap)
        items = {x["id"]: x for x in result["items"]}
        for row in targets:
            revision = items[row["id"]]
            row["followup"] = {**revision, "frame_batch": name, "times_sec": {
                fid: frames[fid] for fid in revision["new_evidence_ids"]}}


def append_chunk(draft, result, chunk, synthetic=False):
    """Namespace local IDs and retain the original IDs in the per-call result."""
    def tagged(identifier):
        return identifier if synthetic or identifier.startswith(chunk + "_") else f"{chunk}_{identifier}"
    for key in ("persons", "scenes", "records", "relations"):
        for row in result[key]:
            entry = {**row, "chunk_id": chunk}
            if key != "persons":
                entry["id"] = tagged(row["id"])
            if key == "records":
                entry["scene_id"] = tagged(row["scene_id"])
            if key == "relations":
                entry["record_ids"] = [tagged(rid) for rid in row["record_ids"]]
            draft[key].append(entry)
    draft["input_limitations"].extend(result["input_limitations"])


def review_form(draft):
    entries = []
    for record in draft["records"]:
        pending = (record["status"] == "uncertain" or bool(record["uncertainty"].strip())
                   or bool(record["uncertainty_codes"]))
        entries.append({"id": record["id"], "decision": "pending" if pending else "auto",
                        "original_content": record["content"], "issue": record["uncertainty"],
                        "evidence_ids": record["evidence_ids"], "support_intervals": record["support_intervals"],
                        "visual_suggestion": record.get("followup"), "replacement_content": "",
                        "replacement_intervals": [], "note": ""})
    return {"draft_sha256": digest(draft), "entries": entries}


def build_draft(args, synthetic=False):
    check_id(args.video_id)
    if not args.video.is_file():
        raise ValueError("--video must point to a local video file")
    args.ffmpeg = executable(args.ffmpeg)
    seconds = duration(args.video, args.ffmpeg, args.ffprobe)
    fps, chunks = sampling(seconds, not args.one_fps)
    prompt, follow_prompt, gap_prompt = prompts()
    if fps != 1:
        prompt = prompt.replace("시각이 붙은 약 초당 1프레임 화면", f"시각이 붙은 약 {1/fps:.2f}초 간격의 화면")
        prompt += ("\n화면이 드문 탓에 행동 전 과정이나 대상을 확인할 수 없으면 FRAME_GAP을 기록하고 "
                   "근거 시간대를 남긴다. 프레임 사이에서 일어난 일을 확정하지 않는다.")
    options = {"video_id": args.video_id, "source_sha256": file_hash(args.video),
               "duration_sec": seconds, "synthetic": synthetic, "fps": fps, "backend": args.backend,
               "model": args.model, "reasoning_effort": args.reasoning_effort, "followup": args.followup,
               "gap_model": args.gap_model, "transcript_sha256": file_hash(args.transcript)
               if args.transcript else None, "no_speech": args.no_speech,
               "asr": None if args.transcript or args.no_speech else args.asr_model}
    config = args.out / "config.json"
    if config.exists():
        if read(config) != options:
            raise ValueError("Source or settings changed. Supply a new --out directory.")
        if (args.out / "review.json").exists():
            raise ValueError("Review already exists. Use finalize or supply a new --out directory.")
    else:
        if args.out.exists() and any(args.out.iterdir()) and not synthetic:
            raise ValueError("Choose an empty work directory")
        save(config, options)
    if args.no_speech:
        transcript = {}
    elif args.transcript:
        transcript = read(args.transcript)
        if transcript == []:
            transcript = {}
    elif (args.out / "transcript.json").exists():
        transcript = read(args.out / "transcript.json")
    else:
        transcript = transcribe(args.video, args.asr_model, seconds)
    checked_transcript(transcript, seconds)
    save(args.out / "transcript.json", transcript)
    folder = args.out / "frames"
    frames = sample_frames(args.video, folder, args.ffmpeg, 0, seconds, fps, 480)
    save(args.out / "frames.json", frames)
    draft = {**options, "persons": [], "records": [], "scenes": [], "relations": [], "input_limitations": []}
    registry = {}
    for i, (start, end) in enumerate(chunks, 1):
        chunk = f"L{i:03d}"
        lo, hi = max(0, start - 2), min(seconds, end + 2)
        payload = {"chunk_id": chunk, "core_span_sec": [start, end],
                   "frames_sec": {k: t for k, t in frames.items() if lo <= t <= hi},
                   "transcript_unverified": overlap(transcript, lo, hi),
                   "previous_person_registry": list(registry.values())}
        if synthetic:
            result = simulated_result(payload)
            validate(result, EXTRACTION)
            validate_links(result, payload, seconds)
        else:
            result = request(args, chunk, prompt, payload, folder, EXTRACTION,
                             check_links=lambda result: validate_links(result, payload, seconds))
        append_chunk(draft, result, chunk, synthetic)
        for person in result["persons"]:
            registry.setdefault(person["id"], person)
    if not draft["records"]:
        raise ValueError("No usable records returned for this video")
    for key in ("records", "scenes", "relations"):
        if len({r["id"] for r in draft[key]}) != len(draft[key]):
            raise ValueError(f"Duplicate {key} IDs after extraction")
    if args.followup:
        followup(args, draft, transcript, follow_prompt, gap_prompt)
    form = review_form(draft)
    save(args.out / "draft.json", draft)
    save(args.out / "review.json", form)
    return {"records": len(draft["records"]), "pending": sum(r["decision"] == "pending" for r in form["entries"])}


def reviewed_source(draft, form):
    if form["draft_sha256"] != digest(draft):
        raise ValueError("Review does not correspond to this draft")
    entries = {item["id"]: item for item in form["entries"]}
    if len(entries) != len(form["entries"]) or set(entries) != {r["id"] for r in draft["records"]}:
        raise ValueError("One review entry is required per original record")
    source = {k: draft[k] for k in ("video_id", "duration_sec", "synthetic", "persons", "scenes",
                                    "input_limitations", "source_sha256")}
    source["records"] = []
    source["review_sha256"] = digest(form)
    for row, original in zip(draft["records"], review_form(draft)["entries"]):
        entry = entries[row["id"]]
        if any(entry.get(k) != original[k] for k in ("original_content", "support_intervals", "evidence_ids")):
            raise ValueError("Use replacement_content and replacement_intervals for changes")
        decision = entry["decision"]
        if decision not in ("auto", "keep", "revise", "narrow", "defer", "exclude", "auto_defer"):
            raise ValueError(f"Review not complete for {row['id']}")
        if decision == "auto" and original["decision"] != "auto":
            raise ValueError("An uncertain record requires an explicit review decision")
        changed = decision in ("revise", "narrow")
        removed = decision in ("exclude", "defer", "auto_defer")
        if changed and not (entry["replacement_content"].strip() and entry["note"].strip()):
            raise ValueError("Revisions require replacement_content and a note")
        if not changed and (entry["replacement_content"] or entry["replacement_intervals"]):
            raise ValueError("Use revise or narrow to replace content or evidence times")
        spans = entry["replacement_intervals"] or row["support_intervals"]
        verify_spans(spans, draft["duration_sec"])
        content = entry["replacement_content"].strip() if changed else row["content"]
        record = {k: row[k] for k in ("id", "chunk_id", "scene_id", "type")}
        record["actor_id"] = "UNKNOWN" if changed or removed else row["actor_id"]
        record["recipient_or_object"] = "" if changed or removed else row["recipient_or_object"]
        record["content"] = None if removed else content
        record["source"] = {"modality": row["source_modality"], "support_intervals": spans,
                            "evidence_ids": row["evidence_ids"],
                            "verbatim": "" if changed or removed else row["verbatim_if_available"]}
        record["verification"] = {"upstream_model_status": row["status"], "human_decision": decision,
                                  "human_reviewed": decision not in ("auto", "auto_defer") and not draft["synthetic"],
                                  "excluded_details": changed or removed,
                                  "outside_context_dependency": row["outside_context_dependency"],
                                  "uncertainty_codes": row["uncertainty_codes"], "uncertainty": row["uncertainty"]}
        source["records"].append(record)
    unchanged = {r["id"] for r in source["records"] if not r["verification"]["excluded_details"]}
    source["relations"] = [r for r in draft["relations"] if set(r["record_ids"]) <= unchanged]
    if not any(r["content"] for r in source["records"]):
        raise ValueError("No retained content for exam generation")
    return source


def finalize(work, source_dir):
    source = reviewed_source(read(work / "draft.json"), read(work / "review.json"))
    target = source_dir / (check_id(source["video_id"]) + ".json")
    if target.exists() and read(target) != source:
        raise ValueError("Existing source differs. Use a new --source-dir for the revised version.")
    save(target, source)
    return {"video_id": source["video_id"], "synthetic": source["synthetic"],
            "retained": sum(bool(r["content"]) for r in source["records"]),
            "human_reviewed": sum(r["verification"]["human_reviewed"] for r in source["records"])}


MARKERS = [(1, 1, "red"), (5, 2, "blue"), (7, 3, "green"), (11, 4, "white"), (8, 1, "red")]


def simulated_result(payload):
    """Known clip labels, never inferred from real video. Only the demo calls this."""
    rows = []
    for index, (start, marker, color) in enumerate(MARKERS, 1):
        frame = next(fid for fid, t in payload["frames_sec"].items() if start <= t < start + 1)
        rows.append({"id": f"R{index}", "scene_id": "S1", "type": "state", "actor_id": "UNKNOWN",
                     "recipient_or_object": "", "content": f"Marker {marker}: {color}",
                     "verbatim_if_available": "", "evidence_ids": [frame],
                     "support_intervals": [{"start_sec": start, "end_sec": start + 1, "reason": "synthetic"}],
                     "source_modality": "visual", "status": "supported", "uncertainty": "",
                     "outside_context_dependency": "", "uncertainty_codes": [],
                     "visual_followup_possible": False, "visual_followup_question": ""})
    return {"persons": [], "records": rows, "relations": [], "input_limitations": ["synthetic"],
            "scenes": [{"id": "S1", "start_sec": 0, "end_sec": 12, "title": "Markers",
                        "context": "Synthetic markers", "person_ids": [], "evidence_ids": ["R1"]}]}


def demo(args):
    args.ffmpeg = executable(args.ffmpeg)
    args.out.mkdir(parents=True, exist_ok=True)
    if any(args.out.iterdir()):
        raise ValueError("Use a new or empty directory for the demo")
    args.video_id, args.video = "demo", args.out / "demo.mp4"
    args.transcript = args.out / "transcript.json"
    args.model, args.backend, args.reasoning_effort = "synthetic-offline", "synthetic", "none"
    args.one_fps, args.followup, args.gap_model, args.ffprobe = False, False, None, None
    args.no_speech = True
    filters = [f"drawbox=x={20 + (marker-1)*75}:y=60:w=55:h=55:color={color}:t=fill:"
               f"enable='gte(t,{start})*lt(t,{start+1})'" for start, marker, color in MARKERS]
    options = [args.ffmpeg, "-nostdin", "-loglevel", "error", "-f", "lavfi", "-i",
               "color=black:s=320x180:r=10:d=12", "-vf", ",".join(filters),
               "-pix_fmt", "yuv420p", "-movflags", "+faststart"]
    try:
        subprocess.run(options + ["-c:v", "libx264", "-crf", "18", str(args.video.resolve())],
                       check=True, capture_output=True, timeout=60)
    except subprocess.CalledProcessError as exc:
        if b"Unknown encoder" not in exc.stderr:
            raise
        subprocess.run(options + ["-c:v", "mpeg4", "-q:v", "3", str(args.video.resolve())],
                       check=True, timeout=60)
    save(args.transcript, {})
    build_draft(args, synthetic=True)
    return finalize(args.out, args.source_dir)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("extract", help="Send local frames and text to the selected model")
    run.add_argument("--video-id", required=True)
    run.add_argument("--video", type=Path, required=True)
    run.add_argument("--out", type=Path, required=True)
    run.add_argument("--model", required=True)
    run.add_argument("--backend", choices=("api", "codex"), default="api")
    run.add_argument("--reasoning-effort", default="medium")
    run.add_argument("--env-file", type=Path)
    run.add_argument("--ffmpeg", default="ffmpeg")
    run.add_argument("--ffprobe")
    speech = run.add_mutually_exclusive_group()
    speech.add_argument("--transcript", type=Path)
    speech.add_argument("--no-speech", action="store_true", help="Provide no transcript for silent video")
    speech.add_argument("--asr-model", default="small", help="Local faster-whisper model or cached model name")
    run.add_argument("--one-fps", action="store_true", help="Disable adaptive sampling beyond 600 seconds")
    run.add_argument("--followup", action="store_true", help="Request additional visual reviews of flagged records")
    run.add_argument("--gap-model", help="Optional separate high-effort model for FRAME_GAP records")
    finish = commands.add_parser("finalize", help="Apply human decisions without any model call")
    finish.add_argument("--work", type=Path, required=True)
    finish.add_argument("--source-dir", type=Path, required=True)
    example = commands.add_parser("demo", help="Create and decode an invented video with simulated responses")
    example.add_argument("--out", type=Path, required=True)
    example.add_argument("--source-dir", type=Path, required=True)
    example.add_argument("--ffmpeg", default="ffmpeg")
    args = parser.parse_args()
    try:
        if args.command == "demo":
            result = demo(args)
        elif args.command == "finalize":
            result = finalize(args.work, args.source_dir)
        else:
            result = build_draft(args)
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
