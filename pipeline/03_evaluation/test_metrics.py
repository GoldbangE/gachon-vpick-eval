"""Offline checks for the published pair-union protocol, using only invented values."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import dataset
import demo
import evaluate
import metrics
import prepare


def short(sid, spans, eligible):
    return {"short_id": sid, "segments_sec": spans, "eligible_ids": eligible}


class PairTests(unittest.TestCase):
    def test_sweep_counts_repeated_segments_once(self):
        self.assertEqual(metrics.partition([(7, 8), (0, 3), (1, 4)], [(1, 2), (2, 5)]),
                         ([(0, 1), (7, 8)], [(1, 4)], [(4, 5)]))
        with self.assertRaises(ValueError):
            metrics.partition([(2, 1)], [(0, 1)])

    def test_frame_boundary_and_whole_intervals(self):
        self.assertTrue(metrics.covered((2, 2), [(2, 5)]))
        self.assertFalse(metrics.covered((5, 5), [(2, 5)]))
        self.assertTrue(metrics.covered((2, 5), [(2, 5)]))
        self.assertFalse(metrics.covered((1, 4), [(0, 2), (3, 5)]))

    def test_any_link_selects_but_all_support_must_be_local(self):
        exam = [{"id": "q", "record_ids": ["a", "b"]}]
        self.assertEqual(metrics.eligible_ids(exam, ["a"]), {"q"})
        r, c = short("r", [(0, 6)], ["q"]), short("c", [(4, 10)], [])
        both = {"r": {"q"}, "c": {"q"}}
        result = metrics.pair_metrics(r, c, both, {"q": [(0, 1), (4, 5)]})
        self.assertEqual(result["information_iou"], 1)
        self.assertEqual(result["hybrid"], 0.2)
        self.assertEqual(metrics.pair_metrics(r, c, both, {"q": [(0, 1)]})["hybrid"], 0.6)
        with self.assertRaises(ValueError):
            metrics.pair_metrics(r, c, both, {})

    def test_disjoint_overlapping_and_empty_answers(self):
        r, c = short("r", [(0, 2)], ["q"]), short("c", [(3, 6)], [])
        for answers, expected in [({"r": {"q"}, "c": {"q"}}, 1),
                                  ({"r": set(), "c": set()}, 0)]:
            result = metrics.pair_metrics(r, c, answers, {"q": [(0, 1)]})
            self.assertEqual(result["time_iou"], 0)
            self.assertEqual(result["information_iou"], expected)
            self.assertEqual(result["hybrid"], expected)
        c["segments_sec"] = [(0, 2)]
        result = metrics.pair_metrics(r, c, {"r": set(), "c": set()}, {"q": [(0, 1)]})
        self.assertEqual((result["time_iou"], result["information_iou"], result["hybrid"]), (1, 0, 1))

    def test_other_reference_cannot_change_this_pairs_mask(self):
        r, c = short("r", [(0, 2)], ["x"]), short("c", [(3, 6)], ["y"])
        result = metrics.pair_metrics(r, c, {"r": {"x", "z"}, "c": {"y", "z"}},
                                      {"x": [(0, 1)], "y": [(3, 4)], "z": [(7, 8)]})
        self.assertEqual((result["exam_size"], result["union"], result["intersection"]), (2, 2, 0))

    def test_top_k_and_invalid_ranks(self):
        vpick = [{"rank": 2, "shortform_id": "v2"}, {"rank": 1, "shortform_id": "v1"}]
        gen = [{"rank": 1, "version": "a", "repeat": 1, "shortform_id": "g"}]
        runs, reason = metrics.matched_rounds(vpick, gen, {("a", 1)})
        self.assertIsNone(reason)
        self.assertEqual(runs[0]["vpick"], ["v1"])
        self.assertEqual(metrics.matched_rounds([], gen, {("a", 1)})[1], "insufficient_vpick_candidates")
        self.assertEqual(metrics.matched_rounds(vpick, gen, {("a", 1), ("a", 2)})[1],
                         "missing_generator_round")
        with self.assertRaises(ValueError):
            metrics.ranked_ids(vpick * 2)

    def test_best_is_metric_specific(self):
        table = {("r", "a"): dict(candidate="a", time_iou=1, information_iou=0, hybrid=1),
                 ("r", "b"): dict(candidate="b", time_iou=0, information_iou=0.6, hybrid=0.6)}
        result = metrics.best_scores(["r"], ["a", "b"], table)
        self.assertEqual(result["scores"], {"time_iou": 1, "information_iou": 0.6, "hybrid": 1})

    def test_same_weight_per_video(self):
        def video(values):
            runs = []
            for value in values:
                side = {"scores": dict.fromkeys(metrics.METRICS, value)}
                runs.append({"version": "sample", "vpick": side, "generator": side})
            return {"status": "complete", "rounds": runs}
        means = metrics.aggregate([video([1, 0]), video([1]), {"status": "incomplete"}], True)
        self.assertEqual(means["sample"]["generator"]["hybrid"], 0.75)


class PipelineTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_offline_demo_and_missing_response(self):
        with redirect_stdout(StringIO()):
            report = demo.run(self.root, ranked=True)
        scores = report["mean_scores"]["sample"]
        self.assertEqual(scores["vpick"], {"time_iou": 0.2, "information_iou": 1 / 3, "hybrid": 0.4})
        self.assertEqual(scores["generator"], dict.fromkeys(metrics.METRICS, 1.0))
        inputs, out = self.root / "prepared", self.root / "results"
        plan = evaluate.load_plan(inputs, out, "synthetic-offline", "none")
        g = plan["groups"][0]
        self.assertEqual([len(s["question_ids"]) for s in g["shorts"]], [4, 3, 2])
        with patch.object(evaluate, "call_api", side_effect=AssertionError):
            self.assertEqual(evaluate.run_short(inputs, out, g, g["shorts"][1],
                                                "synthetic-offline", "none", "", 1), "cached")
        (out / "responses" / "demo" / "cand.json").unlink()
        report = evaluate.report(inputs, out, plan)
        self.assertEqual(report["completed_longforms"], 0)
        self.assertIsNone(report["mean_scores"])
        self.assertEqual(report["groups"][0]["missing"][0]["reason"], "missing_response")

    def test_screen_and_draft_gate(self):
        root = self.root
        demo.synthetic_files(root)
        demo.synthetic_intervals(root)
        status = dataset.build_exam(root / "drafts", root / "exam")
        self.assertEqual((status["included_questions"], status["excluded_questions"]), (4, 1))
        with self.assertRaisesRegex(ValueError, "final_for_evaluation"):
            prepare.prepare(root / "source", root / "exam", root / "candidates.csv",
                            root / "pairs.csv", root / "spans.csv", root / "prepared")
        draft = evaluate.read_json(root / "drafts" / "demo.json")
        for key, value in (("correct_option", ""), ("correct_option", "AB"), ("informed", "error")):
            with self.assertRaises(ValueError):
                dataset.screen([{**draft[0], key: value}])
        with self.assertRaises(ValueError):
            evaluate.validate_answers({"answers": [{"id": "Q1", "selected": "AB",
                                                     "evidence_record_numbers": []}]}, draft[:1], 1)

    def test_empty_candidate_skips_call_and_keeps_time(self):
        root = self.root
        demo.synthetic_files(root)
        demo.synthetic_intervals(root)
        demo.write_csv(root / "empty.csv", ["youtube_id", "shortform_id", "segments_ms"],
                       ["demo", "empty", "0-500"])
        dataset.build_exam(root / "drafts", root / "exam", finalize=True)
        inputs, out = root / "prepared", root / "results"
        prepare.prepare(root / "source", root / "exam", root / "empty.csv",
                        root / "pairs.csv", root / "spans.csv", inputs)
        plan = evaluate.load_plan(inputs, out, "synthetic-offline", "none")
        self.assertEqual(plan["planned_calls"], 1)
        g = plan["groups"][0]
        with patch.object(evaluate, "call_api", side_effect=demo.mock_answer) as mock:
            for s in g["shorts"]:
                evaluate.run_short(inputs, out, g, s, plan["model"], "none", "", 1)
            self.assertEqual(mock.call_count, 1)
        scores = evaluate.report(inputs, out, plan)["mean_scores"]
        self.assertAlmostEqual(scores["time_iou"], 1 / 12)
        self.assertEqual(scores["information_iou"], 0)
        self.assertEqual(scores["hybrid"], scores["time_iou"])


if __name__ == "__main__":
    unittest.main()
