"""Text-only request contracts for the numbered sections of PROMPTS.md."""
from __future__ import annotations

import math
from pathlib import Path
import re


def obj(**properties):
    return {"type": "object", "properties": properties, "required": list(properties),
            "additionalProperties": False}


def array(items):
    return {"type": "array", "items": items}


def enum(*values):
    return {"type": "string", "enum": list(values)}


TEXT = {"type": "string"}
FIELDS = ("content", "verbatim", "recipient_or_object", "source_actor_id")
EVIDENCE = array(obj(source_record_id=TEXT, field=enum(*FIELDS), quote=TEXT))
QUESTION = dict(id=TEXT, question=TEXT, answer=TEXT, evidence=EVIDENCE, source_uncertainty=TEXT)
CITATIONS = array(obj(record_id=TEXT, field=TEXT, quote=TEXT))
SPLIT = obj(question=TEXT, answer=TEXT, answer_format=enum("short_answer", "sentence"), evidence=CITATIONS)
SCREEN = obj(choice=enum(*"ABCDEU"), reason=TEXT)
SCHEMAS = {
    "qa": obj(items=array(obj(**QUESTION)),
              deferred=array(obj(id=TEXT, source_record_ids=array(TEXT), content=TEXT, reason=TEXT)),
              coverage=array(obj(source_record_id=TEXT, question_ids=array(TEXT),
                                 deferred_ids=array(TEXT), note=TEXT)),
              removed_easy=array(obj(**QUESTION, shortcut_type=enum(
                  "general_knowledge", "question_leakage", "stereotypical_completion"), reason=TEXT))),
    "free_solve": obj(answer=TEXT),
    "free_grade": obj(items=array(obj(id=TEXT, verdict=enum("correct", "incorrect", "uncertain"), reason=TEXT))),
    "content": obj(items=array(obj(id=TEXT, route=enum("pass", "review", "split", "background_exclude"),
                                   flags=array(enum("unsupported_premise", "ambiguous_target", "ambiguous_scope",
                                                    "non_atomic", "incidental_background", "insufficient_context")),
                                   reason=TEXT, evidence=CITATIONS, splits=array(SPLIT)))),
    "split_audit": obj(accepted={"type": "boolean"}, reason=TEXT, problem_children=array({"type": "integer"})),
    "distractors": obj(items=array(obj(id=TEXT, distractors=array(TEXT)))),
    "mcq_blind": SCREEN,
    "mcq_informed": SCREEN,
}


def prompts():
    raw = Path(__file__).with_name("PROMPTS.md").read_text(encoding="utf-8-sig")
    blocks = re.findall(r"^## ([1-8])\. [^\n]+\n.*?^```text\n(.*?)\n```", raw, re.S | re.M)
    if [number for number, _ in blocks] != list("12345678"):
        raise ValueError("Expected one numbered prompt per stage in PROMPTS.md")
    return {name: body for name, (_, body) in zip(SCHEMAS, blocks)}


def source_document(source):
    """Expose only usable content, scoped context and timing. Never forward local paths or decisions."""
    records, seen = {}, set()
    duration = float(source["duration_sec"])
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("Invalid duration")
    scenes, persons = [], []
    for collection, target, keys in [
        ("scenes", scenes, ("id", "start_sec", "end_sec", "title", "person_ids", "context")),
        ("persons", persons, ("id", "visual_description", "identification_uncertainty")),
    ]:
        for row in source.get(collection, []):
            block = row.get("chunk_id") or row.get("source", {}).get("chunk_id") or row.get("source_block")
            target.append(dict({k: row[k] for k in keys if k in row}, source_block=block))
    blocks = {s["id"]: s["source_block"] for s in scenes}
    for row in source["records"]:
        rid = row["id"]
        if not isinstance(rid, str) or not rid.strip() or rid in seen:
            raise ValueError("Empty or duplicate record ID")
        seen.add(rid)
        content = row.get("content")
        status = row.get("verification", {})
        if not content or not content.strip() or str(status.get("disposition", "")).startswith("exclude"):
            continue
        raw = row["source"]
        spans = [{"start_sec": float(s["start_sec"]), "end_sec": float(s["end_sec"])}
                 for s in raw["support_intervals"]]
        if not spans or not all(0 <= s["start_sec"] <= s["end_sec"] <= duration for s in spans):
            raise ValueError(f"Invalid or missing support interval for {rid}")
        scene = row.get("scene_id")
        block = row.get("chunk_id") or raw.get("chunk_id") or blocks.get(scene) or rid
        records[rid] = {
            "id": rid, "scene_id": scene, "chunk": block, "content": content,
            "verbatim": "" if status.get("excluded_details") else raw.get("verbatim") or "",
            "source_actor_id": row.get("actor_id") or "",
            "recipient_or_object": row.get("recipient_or_object") or "",
            "source_modality": raw.get("modality") or row.get("type") or "unknown",
            "status": status.get("upstream_model_status") or "unverified",
            "uncertainty": status.get("uncertainty", ""),
            "outside_context_dependency": status.get("outside_context_dependency", ""),
            "support_intervals": spans,
        }
    if not records:
        raise ValueError("No usable records")
    return {"video_id": source["video_id"], "duration_sec": duration, "records": list(records.values()),
            "scenes": scenes, "persons": persons}


def cited_ids(q):
    return list(dict.fromkeys(e["source_record_id"] for e in q["evidence"]))


def validate_question(q, bank):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", q["id"]):
        raise ValueError("Question IDs must use letters, digits, underscore or hyphen")
    if not q["question"].strip() or not q["answer"].strip() or not q["evidence"]:
        raise ValueError(f"Empty question, answer or evidence: {q['id']}")
    for evidence in q["evidence"]:
        record = bank.get(evidence["source_record_id"])
        field, quote = evidence["field"], evidence["quote"]
        if (not record or field not in FIELDS or not isinstance(record[field], str)
                or not quote.strip() or quote not in record[field]):
            raise ValueError(f"Unknown record or nonliteral evidence: {q['id']}")


def generated(result, bank):
    items, removed, deferred = result["items"], result["removed_easy"], result["deferred"]
    ids = [q["id"] for q in items + removed + deferred]
    if len(set(ids)) != len(ids):
        raise ValueError("Duplicate question IDs")
    for q in items + removed:
        validate_question(q, bank)
    for q in deferred:
        if not q["source_record_ids"] or not set(q["source_record_ids"]) <= bank.keys():
            raise ValueError("Unknown deferred record")
    coverage = result["coverage"]
    if len(coverage) != len(bank) or {r["source_record_id"] for r in coverage} != bank.keys():
        raise ValueError("Incomplete or duplicate record coverage")
    for rows, key in ((items, "question_ids"), (deferred, "deferred_ids")):
        if {qid for r in coverage for qid in r[key]} != {q["id"] for q in rows}:
            raise ValueError(f"Invalid coverage: {key}")


def answer_format(q):
    return "short_answer" if len(q["answer"]) <= 60 and len(q["answer"].split()) <= 12 else "sentence"


def context(doc, bank, q, *, whole_chunk):
    ids = set(cited_ids(q))
    chunks = {bank[rid]["chunk"] for rid in ids}
    records = ([r for r in doc["records"] if r["chunk"] in chunks] if whole_chunk
               else [bank[rid] for rid in sorted(ids)])
    scene_ids = {r["scene_id"] for r in records}
    scenes = [s for s in doc["scenes"] if s["source_block"] in chunks
              and (whole_chunk or s["id"] in scene_ids)]
    actors = {(s["source_block"], pid) for s in scenes for pid in s.get("person_ids", [])}
    actors.update((r["chunk"], r["source_actor_id"]) for r in records)
    people = [p for p in doc["persons"] if p["source_block"] in chunks
              and (whole_chunk or (p["source_block"], p["id"]) in actors)]
    return {"records": records, "scenes": scenes, "persons": people}


def review_payload(doc, bank, questions):
    payload = {"questions": [], "record_bank": {}, "scene_bank": {}, "person_bank": {}}
    for q in questions:
        group = context(doc, bank, q, whole_chunk=False)
        row = {"id": q["id"], "question": q["question"], "reference_answer": q["answer"],
               "answer_format": answer_format(q), "original_evidence": q["evidence"]}
        for name, key in (("record", "allowed_record_ids"), ("scene", "allowed_scene_keys"),
                          ("person", "allowed_person_keys")):
            row[key] = []
            for rec in group[name + "s"]:
                ident = rec["id"] if name == "record" else f"{rec['source_block']}:{rec['id']}"
                payload[name + "_bank"][ident] = rec
                row[key].append(ident)
        payload["questions"].append(row)
    return payload
