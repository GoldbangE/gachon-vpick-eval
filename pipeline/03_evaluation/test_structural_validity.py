"""Finite checks and counterexamples for the claims in STRUCTURAL_VALIDITY.md."""
from itertools import product
import unittest

from metrics import METRICS, eligible_ids, pair_metrics


def short(name, span, questions):
    return {"short_id": name, "segments_sec": [span], "eligible_ids": list(questions)}


class StructuralValidityTests(unittest.TestCase):
    def test_information_correspondence_for_every_question_mask(self):
        # Four distinct facts map to deliberately reordered question IDs.
        mapping = {"color": "Q3", "tool": "Q1", "shape": "Q4", "motion": "Q2"}
        subsets = [set(f for f, keep in zip(mapping, bits) if keep)
                   for bits in product((False, True), repeat=len(mapping))]
        support = {qid: [(1, 2)] for qid in mapping.values()}

        def ids(facts):
            return {mapping[f] for f in facts}

        empty = 0
        for x, y, visible in product(subsets, repeat=3):
            # Supply all correct IDs before the pair mask, including unrelated ones.
            r = short("r", (0, 3), ids(visible))
            v = short("v", (0, 3), ids(visible))
            result = pair_metrics(r, v, {"r": ids(x), "v": ids(y)}, support)
            common = len(x & y & visible)
            total = len((x | y) & visible)
            self.assertEqual(result["intersection"], common)
            self.assertEqual(result["union"], total)
            self.assertEqual(result["information_iou"], common / total if total else 0)
            empty += total == 0
        self.assertEqual(empty, 625)  # 5 choices per fact give no observed union.

    def test_all_four_question_answer_pairs(self):
        # A is correct, B is wrong and U is an abstention. The scorer takes ID sets.
        questions = ("Q1", "Q2", "Q3", "Q4")
        profiles = list(product("ABU", repeat=4))
        r = short("r", (0, 6), questions[:3])
        v = short("v", (4, 10), questions[2:])
        support = {"Q1": [(1, 2)], "Q2": [(3, 4)], "Q3": [(4, 5)], "Q4": [(7, 8)]}
        padded = short("v", (4, 10), [*v["eligible_ids"], "Q5"])
        extra_support = {**support, "Q5": [(8, 9)]}

        def correct(profile):
            return {q for q, choice in zip(questions, profile) if choice == "A"}

        empty = 0
        for x, y in product(profiles, repeat=2):
            answers = {"r": correct(x), "v": correct(y)}
            result = pair_metrics(r, v, answers, support)
            # Independent count from aligned choices, without using set operations.
            both = sum(a == b == "A" for a, b in zip(x, y))
            either = sum("A" in pair for pair in zip(x, y))
            empty += either == 0
            self.assertEqual(result["information_iou"], both / either if either else 0)
            self.assertEqual(result["time_iou"], 0.2)
            self.assertLessEqual(result["time_iou"], result["hybrid"])
            self.assertLessEqual(result["hybrid"], 1)
            swapped = pair_metrics(v, r, answers, support)
            abstained = pair_metrics(r, padded, answers, extra_support)
            for key in METRICS:
                self.assertAlmostEqual(result[key], swapped[key])
                self.assertAlmostEqual(result[key], abstained[key])
        self.assertEqual((len(profiles) ** 2 - empty, empty), (6305, 256))

    def test_duplicate_missed_and_filtered_facts(self):
        # Four facts, of which Q2 and Q3 are shared.
        support = {q: [(1, 2)] for q in ("Q1", "Q2", "Q3", "Q4", "copy")}
        r = short("r", (0, 4), ["Q1", "Q2", "Q3"])
        v = short("v", (0, 4), ["Q2", "Q3", "Q4"])
        x, y = set(r["eligible_ids"]), set(v["eligible_ids"])

        def score(left, right):
            return pair_metrics(r, v, {"r": left, "v": right}, support)["information_iou"]

        self.assertEqual(score(x, y), 2 / 4)
        self.assertEqual(score(x, y - {"Q2"}), 1 / 4)
        r["eligible_ids"].append("copy")
        self.assertEqual(score(x | {"copy"}, y | {"copy"}), 3 / 5)
        # Even perfect answers cannot restore a shared fact absent from both link sets.
        r["eligible_ids"] = ["Q1", "Q3"]
        v["eligible_ids"] = ["Q3", "Q4"]
        self.assertEqual(score(x, y), 1 / 3)

    def test_unrelated_extension_can_raise_hybrid(self):
        # p recurs in the reference, but its question cites the candidate's scene.
        exam = [{"id": q, "record_ids": [q]} for q in ("p", "q", "r")]
        support = {"p": [(11, 12)], "q": [(1, 2)], "r": [(13, 14)]}
        ref = short("ref", (0, 11), eligible_ids(exam, ["q"]))

        def evaluate(end, facts):
            candidate = short("cand", (10, end), eligible_ids(exam, facts))
            return pair_metrics(ref, candidate, {"ref": {"p", "q"}, "cand": facts}, support)

        before = evaluate(12, {"p"})
        after = evaluate(22, {"p", "r"})
        self.assertLess(after["time_iou"], before["time_iou"])
        self.assertLess(after["information_iou"], before["information_iou"])
        self.assertAlmostEqual(before["hybrid"], 1 / 8)
        self.assertAlmostEqual(after["hybrid"], 7 / 33)


if __name__ == "__main__":
    unittest.main()
