"""Build a screened, editable draft for one local longform. No video or answer files are bundled."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
import random
import re
import sys

import exam_spec as spec

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

COLORS = ["red", "blue", "green", "white", "black"]
LETTERS = "ABCDE"
EDITABLE = ("question", "answer", "evidence")


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def write(path, value):
    path.parent.mkdir(exist_ok=True, parents=True)
    temp = path.with_suffix(".json.tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


def freeze(path, value):
    if path.exists():
        if read(path) != value:
            raise ValueError(f"Changed frozen input or output: {path.name}. Use a new work/output path.")
    else:
        write(path, value)


class Paused(Exception):
    """No export until the user finishes review or continues a bounded run."""


def check_work_directory(work):
    """Reject a foreign or malformed review before creating files or sending model requests."""
    if (work / "config.json").exists():
        raise ValueError("This looks like an extraction directory. Use a separate --work for exam generation.")
    form = work / "review.json"
    if not form.exists():
        return
    try:
        rows = read(form)
    except (OSError, ValueError) as error:
        raise ValueError("Cannot read exam review.json. Check --work and the JSON format.") from error
    fields = {"id", "version", "action", "reason", "checks", "times", *EDITABLE}
    if (not isinstance(rows, list) or not rows
            or not all(isinstance(row, dict) and set(row) == fields for row in rows)
            or not (work / "manifest.json").is_file() or not (work / "generated.json").is_file()):
        raise ValueError("Unexpected review.json. Use a separate --work for each video's exam generation.")


def check_synthetic(source, bank):
    expected = {f"R{i}": f"Marker {i if i < 5 else 1}: {color}"
                for i, color in enumerate(COLORS[:4] + ["red"], 1)}
    if (source.get("synthetic") is not True or source["video_id"] != "demo"
            or {key: value["content"] for key, value in bank.items()} != expected):
        raise ValueError("--mock is only for the marked synthetic stage-one demo")


def synthetic(name, payload, bank, qid):
    """Fixed responses for the demo clip, never evidence of model quality."""
    if name == "qa":
        items, coverage = [], []
        for i in range(1, 6):
            rid, ident = f"R{i}", f"Q{i}"
            n = i if i < 5 else 1
            items.append({"id": ident, "question": f"What color is marker {n}?",
                          "answer": COLORS[n-1], "source_uncertainty": "",
                          "evidence": [{"source_record_id": f"R{n}", "field": "content",
                                        "quote": bank[f"R{n}"]["content"]}]})
            linked = ["Q1", "Q5"] if i == 1 else [ident] if i < 5 else []
            coverage.append({"source_record_id": rid, "question_ids": linked,
                             "deferred_ids": [], "note": "synthetic repetition" if i == 5 else ""})
        return {"items": items, "coverage": coverage, "deferred": [], "removed_easy": []}
    if name == "free_solve":
        return {"answer": "unknown"}
    if name == "free_grade":
        return {"items": [dict(id=q["id"], verdict="incorrect", reason="synthetic") for q in payload["items"]]}
    if name == "content":
        return {"items": [dict(id=q["id"], route="pass", flags=[], reason="synthetic", evidence=[],
                               splits=[]) for q in payload["questions"]]}
    if name == "distractors":
        return {"items": [dict(id=q["id"], distractors=[c for c in COLORS if c != q["correct_answer"]][:4])
                          for q in payload["items"]]}
    if name == "mcq_blind":
        return {"choice": "A" if qid == "Q5" else "U", "reason": "synthetic"}
    if name == "mcq_informed":
        return {"choice": "A" if qid == "Q5" else LETTERS[int(qid[1:])-1], "reason": "synthetic"}
    raise ValueError("Unknown synthetic step")


def indexed(response, questions):
    rows = response["items"]
    by_id = {row["id"]: row for row in rows}
    if len(rows) != len(by_id) or set(by_id) != {q["id"] for q in questions}:
        raise ValueError("Missing, extra or duplicate model output IDs")
    return by_id


def validate_response(name, response, payload, bank):
    if name == "qa":
        spec.generated(response, bank)
    elif name in ("free_grade", "content", "distractors"):
        questions = payload["questions" if name == "content" else "items"]
        rows = indexed(response, questions)
        for question in questions:
            item = rows[question["id"]]
            if name == "free_grade" and item["verdict"] not in ("correct", "incorrect", "uncertain"):
                raise ValueError("Unknown free-answer verdict")
            if name == "distractors":
                options = item["distractors"] + [question["correct_answer"]]
                normalized = {"".join(x.split()).casefold() for x in options}
                if len(options) != 5 or len(normalized) != 5 or "" in normalized:
                    raise ValueError("Need four distinct, nonempty distractors")
            if name == "content":
                route = item["route"]
                if (route not in ("pass", "split", "review", "background_exclude")
                        or bool(item["flags"]) != (route != "pass")
                        or (len(item["splits"]) < 2 if route == "split" else bool(item["splits"]))):
                    raise ValueError("Invalid review route or proposed splits")
                for proposal in [item, *item["splits"]]:
                    for e in proposal["evidence"]:
                        rid = e["record_id"]
                        value = bank.get(rid, {}).get(e["field"])
                        if (rid not in question["allowed_record_ids"] or not isinstance(value, str)
                                or not e["quote"].strip() or e["quote"] not in value):
                            raise ValueError("Invalid review citation")
    elif name in ("mcq_blind", "mcq_informed") and response["choice"] not in tuple("ABCDEU"):
        raise ValueError("Invalid answer choice")
    elif name == "free_solve" and not response["answer"].strip():
        raise ValueError("Empty free answer")


class Generator:
    def __init__(self, args):
        self.args = args
        source = read(args.source)
        self.doc = spec.source_document(source)
        self.video = self.doc["video_id"]
        if not re.fullmatch(r"[A-Za-z0-9_-]+", self.video) or self.video != args.source.stem:
            raise ValueError("Source filename must match a safe video ID")
        self.bank = {row["id"]: row for row in self.doc["records"]}
        if args.mock:
            check_synthetic(source, self.bank)
        self.work = args.work
        self.prompts = spec.prompts()
        self.calls = 0
        self.manifest = {
            "video_id": self.video, "source_sha256": digest(source), "prompts_sha256": digest(self.prompts),
            "schema_sha256": digest(spec.SCHEMAS), "review_all": args.review_all,
            "max_questions": args.max_questions,
            "backend": "synthetic" if args.mock else args.backend, "model": args.model,
            "screen_model": args.screen_model or args.model, "review_model": args.review_model or args.model,
        }
        if args.work.resolve() == args.out.resolve():
            raise ValueError("Keep work files separate from the draft directory")
        check_work_directory(self.work)
        freeze(self.work / "manifest.json", self.manifest)

    def call(self, name, payload, qid="", context=None):
        if self.args.mock:
            result = synthetic(name, payload, self.bank, qid)
            validate_response(name, result, payload, self.bank)
            return result
        from model_api import request_json

        if name in ("qa", "distractors"):
            model = self.manifest["model"]
        elif name in ("content", "split_audit"):
            model = self.manifest["review_model"]
        else:
            model = self.manifest["screen_model"]
        instructions = self.prompts[name]
        if context is not None:
            instructions = instructions.replace("{해당 질문 근거가 속한 본편 추출 묶음 JSON}",
                                                json.dumps(context, ensure_ascii=False, sort_keys=True))
        request = dict(model=model, backend=self.args.backend, schema=spec.SCHEMAS[name],
                       effort={"qa": "high", "distractors": "low"}.get(name, "medium"),
                       instructions=instructions, payload=payload)
        # Keep question identity local. Neither its ID nor its key belongs in single-item screens.
        cache = self.work / "private" / f"{name}-{digest([qid, request])}.json"
        if cache.exists():
            result = read(cache)
        else:
            limit = self.args.max_new_calls
            if limit is not None and self.calls >= limit:
                raise Paused("call_limit")
            self.calls += 1
            result = request_json(**request, env_file=self.args.env_file, timeout=self.args.timeout)
        validate_response(name, result, payload, self.bank)
        if not cache.exists():
            write(cache, result)
        return result

    def assess(self, questions):
        answers, grades, reviews, splits = {}, {}, {}, {}
        for q in questions:
            payload = {"question": q["question"], "answer_format": spec.answer_format(q)}
            answers[q["id"]] = self.call("free_solve", payload, q["id"])["answer"]
        for start in range(0, len(questions), 16):
            batch = questions[start:start+16]
            payload = {"items": [{"id": q["id"], "question": q["question"],
                                  "reference_answer": q["answer"], "response_answer": answers[q["id"]]}
                                 for q in batch]}
            grades.update(indexed(self.call("free_grade", payload), batch))
            review = spec.review_payload(self.doc, self.bank, batch)
            reviews.update(indexed(self.call("content", review), batch))
            for q in batch:
                proposal = reviews[q["id"]]
                if proposal["route"] == "split":
                    scope = spec.review_payload(self.doc, self.bank, [q])
                    splits[q["id"]] = self.call("split_audit", {**scope, "proposal": proposal})
        return {key: {"blind_answer": answers[key], "grade": grades[key], "review": reviews[key],
                      "split_audit": splits.get(key)} for key in answers}

    def review(self, questions):
        accepted, revision = {}, 1
        remaining = questions
        while remaining:
            observations = self.assess(remaining)
            items = []
            for q in remaining:
                record = observations[q["id"]]
                needs_review = (self.args.review_all or revision > 1 or record["grade"]["verdict"] != "incorrect"
                                or record["review"]["route"] != "pass")
                items.append({"id": q["id"], "version": digest([self.manifest, q, record]),
                              "action": "pending" if needs_review else "auto", "reason": "",
                              **{k: q[k] for k in EDITABLE}, "checks": record,
                              "times": {rid: self.bank[rid]["support_intervals"] for rid in spec.cited_ids(q)}})
            path = self.work / ("review.json" if revision == 1 else f"review-{revision}.json")
            if not path.exists():
                write(path, items)
            decisions = indexed({"items": read(path)}, remaining)
            edits, pending, skipped = [], False, False
            for q, original in zip(remaining, items):
                row = decisions[q["id"]]
                if set(row) != set(original) or any(row[k] != original[k] for k in ("version", "checks", "times")):
                    raise ValueError(f"Stale review or changed metadata: {q['id']}")
                action = row["action"]
                changed = any(row[k] != q[k] for k in EDITABLE)
                if action == "pending":
                    if self.args.drop_pending and not changed and not row["reason"]:
                        row.update(action="drop", reason="Example only: omitted without human review.")
                        skipped = True
                    else:
                        pending = True
                    continue
                if action not in ("keep", "edit", "drop", "auto") or (action == "auto" and original["action"] != "auto"):
                    raise ValueError(f"Invalid or unresolved review: {q['id']}")
                if changed != (action == "edit"):
                    raise ValueError(f"Use edit only for changed question, answer or evidence: {q['id']}")
                if action == "drop":
                    continue
                if action == "edit":
                    updated = {**q, **{k: row[k] for k in EDITABLE}}
                    spec.validate_question(updated, self.bank)
                    edits.append(updated)
                else:
                    accepted[q["id"]] = {**q, "human_review_complete": action == "keep"}
            if skipped:
                write(path, [decisions[q["id"]] for q in remaining])
            if pending:
                raise Paused(path.name)
            remaining = edits
            revision += 1
        return [accepted[q["id"]] for q in questions if q["id"] in accepted]

    def multiple_choice(self, questions):
        drafts = []
        for start in range(0, len(questions), 12):
            batch = questions[start:start+12]
            request = {"items": [{"id": q["id"], "question": q["question"], "correct_answer": q["answer"]}
                                 for q in batch]}
            distractors = indexed(self.call("distractors", request), batch)
            for q in batch:
                qid = q["id"]
                choices = [q["answer"], *distractors[qid]["distractors"]]
                if self.args.mock:
                    choices.sort(key=lambda s: COLORS.index(s) if s in COLORS else len(COLORS))
                else:
                    random.Random(digest([self.video, qid, q["question"], q["answer"], q["evidence"]])).shuffle(choices)
                options = dict(zip(LETTERS, choices))
                payload = {"question": q["question"], "options": options}
                blind = self.call("mcq_blind", payload, qid)
                context = spec.context(self.doc, self.bank, q, whole_chunk=True)
                informed = self.call("mcq_informed", payload, qid, context)
                drafts.append({"id": qid, **payload, "correct_option": LETTERS[choices.index(q["answer"])],
                               "blind": blind["choice"], "informed": informed["choice"],
                               "record_ids": spec.cited_ids(q), "human_review_complete": q["human_review_complete"]})
        return drafts

    def run(self):
        generated = self.call("qa", self.doc)
        freeze(self.work / "generated.json", generated)
        selected = generated["items"][:self.args.max_questions]
        questions = self.review(selected)
        if not questions:
            raise ValueError("No questions left after generation or review")
        drafts = self.multiple_choice(questions)
        passed = sum(d["blind"] != d["correct_option"] == d["informed"] for d in drafts)
        freeze(self.args.out / f"{self.video}.json", drafts)
        return {"state": "drafts_ready", "video_id": self.video, "synthetic": self.args.mock,
                "generated": len(generated["items"]), "selected": len(selected),
                "drafts": len(drafts), "passed": passed,
                "new_calls": self.calls}


def arguments(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("source", "work", "out"):
        parser.add_argument("--" + key, type=Path, required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--mock", action="store_true", help="Only for the marked synthetic demo clip")
    mode.add_argument("--model", help="Model for QA generation and distractors")
    parser.add_argument("--screen-model", help="Model for blind, grading and informed checks")
    parser.add_argument("--review-model", help="Model for content review and split audits")
    parser.add_argument("--backend", choices=["api", "codex"], default="api")
    parser.add_argument("--env-file", type=Path)
    review = parser.add_mutually_exclusive_group()
    review.add_argument("--review-all", action="store_true")
    review.add_argument("--drop-pending", action="store_true",
                        help="Demo only: drop untouched pending items instead of pausing for review")
    parser.add_argument("--max-new-calls", type=int, help="Pause before exceeding this many new requests")
    parser.add_argument("--max-questions", type=int, help="Smoke test only: check the first N generated questions")
    parser.add_argument("--timeout", type=int, default=900)
    args = parser.parse_args(argv)
    if args.timeout < 1 or (args.max_new_calls is not None and args.max_new_calls < 0):
        parser.error("Use positive timeout and nonnegative max-new-calls")
    if args.max_questions is not None and args.max_questions < 1:
        parser.error("Use a positive max-questions")
    return args


def main():
    generator = Generator(arguments())
    try:
        summary = generator.run()
    except Paused as pause:
        print(json.dumps({"state": "paused", "reason": str(pause), "new_calls": generator.calls}))
        raise SystemExit(2)
    print(json.dumps(summary))


if __name__ == "__main__":
    main()
