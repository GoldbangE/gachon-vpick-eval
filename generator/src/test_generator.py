"""Offline checks with synthetic scenes. No credentials or model requests."""
import csv
import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import api
import demo
import export
import load
import rerank
import run
import score
import segment

sys.path.insert(0, str(api.ROOT.parent / "tools"))
import compare_generator


class GeneratorTests(unittest.TestCase):
    def test_versions(self):
        cfg = api.load_config()
        with patch.object(score, "load_scenes", return_value=demo.example()):
            params = [score.build_params("demo", v, cfg) for v in ("v1", "v2", "v3", "v4")]
        inputs = [p["messages"][0]["content"][0]["text"] for p in params]
        self.assertNotIn("[영상 전체 요약]", inputs[0])
        self.assertIn("[영상 전체 요약]", inputs[1])
        self.assertEqual(inputs[1:], [inputs[1]] * 3)
        self.assertNotEqual(params[1]["system"], params[2]["system"])
        self.assertEqual(params[2], params[3])

    def test_empty_description(self):
        raw = demo.example()
        raw["summary"]["description"] = None
        self.assertIn("(요약 없음)", load.to_prompt_text(raw, True))
        self.assertIn("(요약 없음)", rerank.candidates_text(raw, [], True))

    def test_short_scenes_are_not_reused(self):
        scenes = load.scene_table(demo.example())
        candidates = segment.make_shorts(scenes, {"S02": 9, "S01": 8, "S03": 6}, 8, 60000)
        self.assertEqual([c["sids"] for c in candidates], [["S01", "S02"], ["S03"]])
        self.assertEqual([c["segments"] for c in candidates], [[[0, 60000]], [[80000, 140000]]])

    def test_rerank_repair(self):
        order, fixes = rerank.fix_order([{"cid": c} for c in ["C02", "C09", "C02"]], 3)
        self.assertEqual(order, [1, 0, 2])
        self.assertEqual(fixes, {"unknown_cids": ["C09"], "duplicate_cids": ["C02"],
                                 "missing_cids": ["C01", "C03"]})

    def test_demo_order_and_limit(self):
        first, second = demo.demo()
        self.assertEqual(first["scene_ids"], ["demo-3"])
        self.assertEqual(first["candidate_rank"], 2)
        self.assertEqual(second["scene_ids"], ["demo-1", "demo-2"])
        selected = run.select_shorts([first, second], {"S03": "demo-3"}, 1)
        self.assertEqual(len(selected), 1)
        self.assertNotIn("candidate_rank", selected[0])

    def test_coverage_does_not_double_count(self):
        result = compare_generator.metrics([(0, 6), (4, 10)], [(0, 4), (2, 8)])
        self.assertEqual(result, (0.8, 0.6, 2, 8))

    def test_offline_pipeline_and_exports(self):
        cfg = api.load_config()
        tmp = Path(self.enterContext(TemporaryDirectory()))
        # Only synthetic files may enter this test. Keep real inputs and outputs untouched.
        self.enterContext(patch.object(api, "ROOT", tmp))
        self.enterContext(patch.object(api, "LOG_PATH", tmp / "calls.jsonl"))
        self.enterContext(patch.object(export, "ROOT", tmp))
        self.enterContext(patch.object(load, "DATA_DIR", tmp))
        self.enterContext(patch.object(load, "INDEX_PATH", tmp / "index.json"))
        api.save_json(tmp / "config.json", cfg)
        api.save_json(tmp / "index.json", {"demo": {"file": "demo.json", "skip": False}})
        api.save_json(tmp / "demo.json", demo.example())
        (tmp / "prompts").mkdir()
        for path in Path(__file__).resolve().parents[1].joinpath("prompts").glob("*.txt"):
            (tmp / "prompts" / path.name).write_bytes(path.read_bytes())

        def message(payload):
            usage = SimpleNamespace(input_tokens=1, output_tokens=1,
                                    cache_creation_input_tokens=0, cache_read_input_tokens=0)
            block = SimpleNamespace(type="text", text=json.dumps(payload))
            return SimpleNamespace(content=[block], stop_reason="end_turn", usage=usage, model=cfg["model"])

        videos = load.all_videos()
        for version in ("v1", "v2", "v3", "v4"):
            with self.subTest(version=version), redirect_stdout(io.StringIO()):
                for job in run.score_jobs(version, videos, 2, cfg):
                    scores = [{"sid": f"S{i:02d}", "score": value, "reason": "demo"}
                              for i, value in enumerate([8, 9, 6], 1)]
                    run.on_score(job, message({"scores": scores}), "batch", None)
                self.assertEqual(run.score_jobs(version, videos, 2, cfg), [])
                run.run_segment(version, videos, 2, cfg)
                if version == "v4":
                    self.assertEqual(len(run.finalize(version, videos, 2, cfg)), 2)
                    for job in run.rerank_jobs(version, videos, 2, cfg):
                        ranking = [{"cid": c, "reason": "demo"} for c in ("C02", "C01")]
                        run.on_rerank(job, message({"ranking": ranking}), "batch", None)
                self.assertEqual(run.finalize(version, videos, 2, cfg), [])
                export.export(version)
                export.export(version, 1)
                folder = tmp / "outputs" / version
                rows = list(compare_generator.read_rows(folder / f"{version}_shorts.jsonl"))
                self.assertEqual(len(rows), 4)
                with (folder / f"{version}_r1_candidates.csv").open(encoding="utf-8", newline="") as f:
                    csv_rows = list(csv.DictReader(f))
                self.assertEqual(len(csv_rows), 2)
                expected = "80000-140000" if version == "v4" else "0-60000"
                self.assertEqual(csv_rows[0]["shortform_id"], f"gen_demo_{expected}")
                self.assertEqual(csv_rows[0]["segments_ms"], expected)
        combined = tmp / "outputs" / "generator.csv"
        with redirect_stdout(io.StringIO()):
            export.export_candidates(["v1", "v2", "v3", "v4"], combined)
        with combined.open(encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 16)
        self.assertEqual(len({r["shortform_id"] for r in rows}), 2)
        self.assertEqual({r["repeat"] for r in rows}, {"1", "2"})
        self.assertEqual(len(list(compare_generator.read_rows(combined))), 16)


if __name__ == "__main__":
    unittest.main()
