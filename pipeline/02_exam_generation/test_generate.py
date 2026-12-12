"""Offline tests for exam generation, human review and input isolation."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import generate
import exam_spec as spec

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "03_evaluation"))
import dataset


class GenerationTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "source" / "demo.json"
        self.work = self.root / "work"
        self.out = self.root / "drafts"
        records = [
            {"id": f"R{i}", "content": f"Marker {i if i < 5 else 1}: {color}",
             "chunk_id": f"block{i}", "source": {"support_intervals": [
                 {"start_sec": t, "end_sec": t+1}]}}
            for i, (t, color) in enumerate(zip([1, 5, 7, 11, 8], ["red", "blue", "green", "white", "red"]), 1)]
        self.fixture = {"video_id": "demo", "duration_sec": 12, "synthetic": True, "records": records}
        generate.write(self.source, self.fixture)

    def generator(self, *options):
        return generate.Generator(generate.arguments(
            ["--source", str(self.source), "--work", str(self.work), "--out", str(self.out), *options]))

    def test_mock_drafts_feed_final_selection(self):
        result = self.generator("--mock").run()
        self.assertEqual((result["generated"], result["passed"], result["new_calls"]), (5, 4, 0))
        status = dataset.build_exam(self.out, self.root / "exam", finalize=True)
        self.assertEqual(status["included_questions"], 4)
        self.assertEqual(status["excluded_questions"], 1)
        self.assertFalse(any(q["human_review_complete"] for q in generate.read(self.out / "demo.json")))

    def test_demo_drops_flagged_questions_without_marking_human_review(self):
        generator = self.generator("--mock", "--drop-pending")
        assess = generator.assess

        def flagged(questions):
            checks = assess(questions)
            checks["Q2"]["grade"]["verdict"] = "correct"
            return checks

        with patch.object(generator, "assess", side_effect=flagged):
            result = generator.run()
        self.assertEqual((result["selected"], result["drafts"]), (5, 4))
        review = generate.read(self.work / "review.json")
        self.assertEqual(review[1]["action"], "drop")
        drafts = generate.read(self.out / "demo.json")
        self.assertNotIn("Q2", {q["id"] for q in drafts})
        self.assertFalse(any(q["human_review_complete"] for q in drafts))

    def test_mock_requires_marked_synthetic_input(self):
        generate.write(self.source, {**self.fixture, "synthetic": False})
        with self.assertRaisesRegex(ValueError, "synthetic"):
            self.generator("--mock")

    def test_wrong_review_directory_stops_before_model_calls(self):
        self.work.mkdir()
        form = self.work / "review.json"
        with patch("model_api.request_json", side_effect=AssertionError) as request:
            for text in ('{"entries": []}', '[{"id": "Q1"}]', '[]', '{'):
                with self.subTest(text=text):
                    form.write_text(text, encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, "review.json"):
                        self.generator("--model", "writer").run()
                    self.assertEqual(form.read_text(encoding="utf-8"), text)
            generate.write(self.work / "config.json", {"video_id": "demo"})
            with self.assertRaisesRegex(ValueError, "extraction directory"):
                self.generator("--model", "writer").run()
            request.assert_not_called()
            self.assertFalse((self.work / "manifest.json").exists())

    def test_pending_edits_get_a_new_review_and_do_not_overwrite_original(self):
        options = ("--mock", "--review-all", "--max-questions", "3")
        with self.assertRaisesRegex(generate.Paused, "review.json"):
            self.generator(*options).run()
        self.assertFalse((self.out / "demo.json").exists())
        path = self.work / "review.json"
        rows = generate.read(path)
        rows[0]["action"] = "keep"
        rows[1].update(action="edit", question="Which color is marker two?")
        rows[2]["action"] = "drop"
        generate.write(path, rows)
        with self.assertRaisesRegex(generate.Paused, "review-2.json"):
            self.generator(*options).run()
        revised = self.work / "review-2.json"
        pending = generate.read(revised)
        self.assertEqual(len(pending), 1)
        self.assertNotEqual(pending[0]["version"], rows[1]["version"])
        pending[0]["action"] = "keep"
        generate.write(revised, pending)
        self.generator(*options).run()
        drafts = generate.read(self.out / "demo.json")
        self.assertEqual([row["id"] for row in drafts], ["Q1", "Q2"])
        self.assertEqual(drafts[1]["question"], rows[1]["question"])
        self.assertTrue(all(row["human_review_complete"] for row in drafts))
        self.assertNotEqual(generate.read(self.work / "generated.json")["items"][1]["question"],
                            rows[1]["question"])

    def test_keep_cannot_silently_edit_or_forge_evidence(self):
        options = ("--mock", "--review-all", "--max-questions", "1")
        with self.assertRaises(generate.Paused):
            self.generator(*options).run()
        path = self.work / "review.json"
        rows = generate.read(path)
        rows[0]["action"] = "keep"
        rows[0]["evidence"][0]["quote"] = "not in the source"
        generate.write(path, rows)
        with self.assertRaisesRegex(ValueError, "Use edit"):
            self.generator(*options).run()
        rows[0]["action"] = "edit"
        generate.write(path, rows)
        with self.assertRaisesRegex(ValueError, "nonliteral"):
            self.generator(*options).run()
        rows[0]["version"] = "unrelated"
        generate.write(path, rows)
        with self.assertRaisesRegex(ValueError, "Stale review"):
            self.generator(*options).run()
        with self.assertRaisesRegex(ValueError, "Changed frozen"):
            self.generator("--mock", "--review-all")

    def test_context_excludes_private_fields_and_unrelated_chunks(self):
        self.fixture["records"][0]["verification"] = {"excluded_details": True, "notes": "sensitive"}
        self.fixture["records"][0]["source"]["verbatim"] = "sensitive"
        self.fixture["records"].append({"id": "excluded", "content": None,
                                        "source": {"verbatim": "sensitive"}})
        doc = spec.source_document(self.fixture)
        self.assertNotIn("sensitive", json.dumps(doc))
        bank = {r["id"]: r for r in doc["records"]}
        q = generate.synthetic("qa", doc, bank, "")["items"][0]
        context = spec.context(doc, bank, q, whole_chunk=True)
        self.assertEqual([r["id"] for r in context["records"]], ["R1"])

    def test_request_routing_limits_cache_and_no_key_in_screen(self):
        options = ("--model", "writer", "--screen-model", "solver", "--review-model", "reviewer",
                   "--backend", "codex", "--max-questions", "1")
        generator = self.generator(*options)
        calls = []

        def fake_request(**request):
            stage = next(name for name in spec.SCHEMAS if request["instructions"].startswith(
                generator.prompts[name].split("{해당")[0]))
            calls.append((stage, request))
            return generate.synthetic(stage, request["payload"], generator.bank, "Q1")

        with patch("model_api.request_json", side_effect=fake_request):
            with self.assertRaisesRegex(generate.Paused, "call_limit"):
                self.generator(*options, "--max-new-calls", "1").run()
            self.assertEqual(len(calls), 1)
            result = generator.run()
            self.assertEqual(result["new_calls"], 6)
            self.assertEqual(self.generator(*options).run()["new_calls"], 0)
        requests = dict(calls)
        self.assertEqual(requests["content"]["model"], "reviewer")
        self.assertEqual(requests["free_grade"]["model"], "solver")
        self.assertTrue(all(call["backend"] == "codex" for _, call in calls))
        self.assertEqual(set(requests["free_solve"]["payload"]), {"question", "answer_format"})
        for stage in ("mcq_blind", "mcq_informed"):
            self.assertEqual(set(requests[stage]["payload"]), {"question", "options"})
        self.assertNotIn("Marker 1: red", requests["mcq_blind"]["instructions"])
        self.assertIn("Marker 1: red", requests["mcq_informed"]["instructions"])
        self.assertNotIn("Marker 2: blue", requests["mcq_informed"]["instructions"])
        with self.assertRaisesRegex(ValueError, "Changed frozen"):
            self.generator(*options, "--backend", "api")


if __name__ == "__main__":
    unittest.main()
