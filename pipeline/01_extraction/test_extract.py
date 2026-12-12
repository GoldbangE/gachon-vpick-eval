"""Offline, private-data-free checks for extraction and human review."""
import argparse
from contextlib import redirect_stderr
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import extract
from extraction_schema import EXTRACTION
from model_api import validate
import video_input


def fixture():
    payload = {"chunk_id": "L001", "frames_sec": {f"R{i + 1}": i for i in range(12)},
               "transcript_unverified": {}}
    response = extract.simulated_result(payload)
    return payload, response


def draft():
    _, result = fixture()
    for row in result["records"]:
        row["chunk_id"] = "L001"
    return {"video_id": "clip", "source_sha256": "test", "duration_sec": 12, "synthetic": False,
            "input_limitations": [], **result}


class ExtractionTests(unittest.TestCase):
    def test_sampling_and_context(self):
        self.assertEqual(video_input.sampling(64), (1, [(0, 64)]))
        self.assertEqual(video_input.sampling(65)[1], [(0, 60), (60, 65)])
        self.assertEqual(video_input.sampling(1200)[0], 0.5)
        self.assertEqual(len(video_input.sampling(1200)[1]), 10)
        self.assertEqual(len(video_input.sampling(1200, False)[1]), 20)
        speech = {"T1": [57, 58, "old"], "T2": [59, 63, "new"]}
        self.assertEqual(extract.overlap(speech, 58, 62), {"T2": speech["T2"]})

    def test_reject_bad_transcript_and_paths(self):
        for entries in ([1], {"A": [0, 1, "hi"]}, {"T1": [2, 4, "hi"]},
                        {"T1": [0, False, "hi"]}, {"T1": [0, 2, " "]}):
            with self.assertRaises(ValueError):
                video_input.checked_transcript(entries, 3)
        with self.assertRaises(ValueError):
            extract.check_id("../source")

    def test_response_contract(self):
        payload, result = fixture()
        validate(result, EXTRACTION)
        extract.validate_links(result, payload, 12)
        result["records"][0]["evidence_ids"] = ["R999"]
        with self.assertRaisesRegex(ValueError, "evidence"):
            extract.validate_links(result, payload, 12)
        del result["records"][1]["support_intervals"]
        with self.assertRaisesRegex(ValueError, "fields"):
            validate(result, EXTRACTION)

    def test_review_and_draft_binding(self):
        raw = draft()
        raw["records"][0]["status"] = "uncertain"
        form = extract.review_form(raw)
        for decision in ["pending", "auto"]:
            form["entries"][0]["decision"] = decision
            with self.assertRaises(ValueError):
                extract.reviewed_source(raw, form)
        form["entries"][0]["decision"] = "auto_defer"
        skipped = extract.reviewed_source(raw, form)["records"][0]
        self.assertIsNone(skipped["content"])
        self.assertFalse(skipped["verification"]["human_reviewed"])
        form["entries"][0]["decision"] = "keep"
        self.assertTrue(extract.reviewed_source(raw, form)["records"][0]["verification"]["human_reviewed"])
        raw["records"][0]["content"] = "later revision"
        with self.assertRaisesRegex(ValueError, "draft"):
            extract.reviewed_source(raw, form)

    def test_invalid_evidence_never_enters_cache(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            video = root / "clip.mp4"
            video.touch()
            args = argparse.Namespace(out=root / "work", video=video, video_id="clip", one_fps=False,
                                      ffmpeg="ffmpeg", ffprobe=None, backend="api", model="stub",
                                      gap_model=None, reasoning_effort="medium", no_speech=True,
                                      transcript=None, followup=False, env_file=None)
            payload, valid = fixture()
            invalid = fixture()[1]
            invalid["records"][0]["evidence_ids"] = ["R999"]
            cache = args.out / "calls" / "L001.json"
            with (patch.object(extract, "executable", return_value="ffmpeg"),
                  patch.object(extract, "duration", return_value=12),
                  patch.object(extract, "sample_frames", return_value=payload["frames_sec"]),
                  patch.object(extract, "file_hash", return_value="mock"),
                  patch.object(extract, "request_with_metadata", side_effect=[(invalid, {}), (valid, {})]) as call):
                with self.assertRaisesRegex(ValueError, "evidence"):
                    extract.build_draft(args)
                self.assertFalse(cache.exists())
                self.assertEqual(extract.build_draft(args)["records"], 5)
                self.assertEqual(call.call_count, 2)
                self.assertEqual(extract.read(cache)["result"], valid)

    def test_old_invalid_cache_replaced_only_after_valid_response(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            args = argparse.Namespace(out=root, model="stub", backend="api", reasoning_effort="medium",
                                      env_file=None)
            payload, valid = fixture()
            invalid = fixture()[1]
            invalid["records"][0]["support_intervals"][0]["end_sec"] = 13
            cache = root / "calls" / "L001.json"
            config = dict(backend="api", model="stub", effort="medium", instructions="extract",
                          payload=payload, schema=EXTRACTION)
            signature = extract.digest([config, ["frame"] * len(payload["frames_sec"])])
            extract.save(cache, {"request_sha256": signature, "result": invalid})

            def request(prompt="extract"):
                return extract.request(args, "L001", prompt, payload, root, EXTRACTION,
                                       check_links=lambda r: extract.validate_links(r, payload, 12))

            with (patch.object(extract, "file_hash", return_value="frame"),
                  patch.object(extract, "request_with_metadata", side_effect=[(invalid, {}), (valid, {})]) as call,
                  redirect_stderr(StringIO())):
                with self.assertRaisesRegex(ValueError, "outside"):
                    request()
                self.assertEqual(extract.read(cache)["result"], invalid)
                self.assertEqual(request(), valid)
                self.assertEqual(extract.read(cache)["request_sha256"], signature)
                self.assertEqual(request(), valid)
                with self.assertRaisesRegex(ValueError, "Inputs changed"):
                    request("changed")
                self.assertEqual(call.call_count, 2)

    def test_narrowing_and_exclusion(self):
        raw = draft()
        raw["records"][0]["verbatim_if_available"] = "old quote"
        form = extract.review_form(raw)
        form["entries"][0].update(decision="narrow", replacement_content="One marker",
                                   replacement_intervals=[{"start_sec": 1, "end_sec": 1.5}], note="partial view")
        form["entries"][1]["decision"] = "exclude"
        out = extract.reviewed_source(raw, form)["records"]
        self.assertFalse(out[0]["source"]["verbatim"])
        self.assertEqual(out[0]["source"]["support_intervals"][0]["end_sec"], 1.5)
        self.assertEqual(out[0]["content"], "One marker")
        self.assertIsNone(out[1]["content"])
        self.assertFalse(out[2]["verification"]["human_reviewed"])
        form["entries"][0]["replacement_intervals"][0]["end_sec"] = 13
        with self.assertRaises(ValueError):
            extract.reviewed_source(raw, form)

    def test_demo_and_real_entrypoint_without_model_network(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            args = argparse.Namespace(out=root / "work", source_dir=root / "source", ffmpeg="ffmpeg")
            def dummy_frames(video, folder, *_):
                folder.mkdir()
                return fixture()[0]["frames_sec"]
            with (patch.object(extract, "executable", return_value="ffmpeg"),
                  patch.object(extract, "duration", return_value=12),
                  patch.object(extract, "sample_frames", side_effect=dummy_frames),
                  patch.object(extract.subprocess, "run", side_effect=lambda cmd, **kw: Path(cmd[-1]).touch()),
                  patch.object(extract, "request") as call):
                self.assertEqual(extract.demo(args)["retained"], 5)
                call.assert_not_called()
                self.assertTrue(extract.read(root / "source/demo.json")["synthetic"])
                args.video_id, args.backend, args.model = "clip", "api", "stub"
                args.out, args.transcript = root / "clip", None
                call.return_value = fixture()[1]
                self.assertEqual(extract.build_draft(args)["records"], 5)
                call.assert_called_once()
                result = extract.finalize(args.out, root / "source")
                self.assertEqual(result["human_reviewed"], 0)
                source = json.loads((root / "source/clip.json").read_bytes())
                self.assertFalse(source["synthetic"])
                self.assertEqual(source["records"][0]["scene_id"], source["scenes"][0]["id"])
                self.assertEqual(source["records"][0]["id"], "L001_R1")

    def test_followup_cannot_automatically_verify_a_record(self):
        raw = draft()
        row = raw["records"][0]
        row.update(status="uncertain", uncertainty_codes=["FRAME_GAP"])
        args = argparse.Namespace(out=Path("unused"), video=Path("unused"), ffmpeg="unused")
        answer = {"items": [{"id": row["id"], "new_evidence_ids": ["N1"], "decision": "resolved"}]}
        with (patch.object(extract, "sample_frames", return_value={"N1": 1.2}),
              patch.object(extract, "request", return_value=answer)):
            extract.followup(args, raw, {}, "regular", "gap")
            self.assertEqual(row["followup"]["times_sec"], {"N1": 1.2})
            self.assertEqual(extract.review_form(raw)["entries"][0]["decision"], "pending")
            answer["items"][0]["new_evidence_ids"] = ["N2"]
            with self.assertRaisesRegex(ValueError, "Unknown"):
                extract.validate_followup(answer, {"targets": [row], "frames_sec": {"N1": 1.2}})


if __name__ == "__main__":
    unittest.main()
