"""In-memory contract checks; no videos, dataset files, or API calls."""
import unittest

from evaluate import digest, exam_for_model, pair_score, score_matches, validate_answers


EXAM = [{"id": "Q1", "question": "무엇인가?", "options": {
    "A": "가", "B": "나", "C": "다", "D": "라", "E": "마"},
    "correct_option": "B", "evidence": []}]


class EvaluationContractTest(unittest.TestCase):
    def test_answer_key_and_evidence_are_not_in_model_exam(self):
        self.assertEqual(exam_for_model(EXAM), [{"id": "Q1", "question": "무엇인가?",
            "options": EXAM[0]["options"]}])

    def test_duplicate_question_rejected(self):
        with self.assertRaisesRegex(ValueError, "duplicate"):
            exam_for_model(EXAM * 2)

    def test_missing_and_duplicate_answers_rejected(self):
        with self.assertRaises(ValueError):
            validate_answers({"answers": []}, EXAM, 1)
        with self.assertRaises(ValueError):
            validate_answers({"answers": [{"id": "Q1", "selected": "A",
                "evidence_record_numbers": []}] * 2}, EXAM, 1)

    def test_answer_and_record_number_contract(self):
        rows = [{"id": "Q1", "selected": "B", "evidence_record_numbers": [1]}]
        self.assertEqual(validate_answers({"answers": rows}, EXAM, 1), rows)
        rows[0]["evidence_record_numbers"] = [2]
        with self.assertRaises(ValueError):
            validate_answers({"answers": rows}, EXAM, 1)

    def test_pair_jaccard_and_empty_union(self):
        self.assertEqual(pair_score({"a", "b"}, {"b", "c"})["score"], 1 / 3)
        self.assertIsNone(pair_score(set(), set())["score"])

    def test_model_changes_request_identity(self):
        common = {"payload": {"exam": ["Q1"]}, "prompt": "fixed"}
        self.assertNotEqual(digest({**common, "model": "first"}),
                            digest({**common, "model": "second"}))

    def test_each_reference_uses_its_best_candidate(self):
        refs = ["r_a", "r_b"]
        a_only = {"r_a": {"a"}, "r_b": {"b"},
                  "c_1": {"a"}, "c_2": {"a"}}
        diverse = {**a_only, "c_2": {"b"}}
        pairs_a, best_a, mean_a = score_matches(refs, ["c_1", "c_2"], a_only)
        pairs_b, best_b, mean_b = score_matches(refs, ["c_1", "c_2"], diverse)
        self.assertEqual(len(pairs_a), 4)
        self.assertEqual(len(pairs_b), 4)
        self.assertEqual(mean_a, 0.5)
        self.assertEqual(mean_b, 1.0)
        self.assertEqual(best_b["r_b"]["candidate"], "c_2")
        self.assertEqual(best_a["r_a"]["candidate"], "c_1")


if __name__ == "__main__":
    unittest.main()
