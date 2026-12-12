"""Structured output contracts from the production extraction and visual follow-up runs."""


def obj(**fields):
    return {"type": "object", "properties": fields, "required": list(fields), "additionalProperties": False}


def array(item):
    return {"type": "array", "items": item}


def enum(*values):
    return {"type": "string", "enum": list(values)}


TEXT = {"type": "string"}
NUMBER = {"type": "number"}
IDS = array(TEXT)
CODES = array(enum("FRAME_GAP", "VISUAL_UNCLEAR", "SPEAKER_UNKNOWN", "TRANSCRIPT_CONFLICT",
                   "ENTITY_AMBIGUOUS", "BOUNDARY_CONTEXT", "INFERENCE_REQUIRED"))
STATUS = enum("supported", "uncertain")
EXTRACTION = obj(
    persons=array(obj(id=TEXT, visual_description=TEXT, identification_uncertainty=TEXT)),
    scenes=array(obj(id=TEXT, start_sec=NUMBER, end_sec=NUMBER, title=TEXT, context=TEXT,
                     person_ids=IDS, evidence_ids=IDS)),
    records=array(obj(
        id=TEXT, scene_id=TEXT, type=enum("speech", "action", "state", "onscreen_text"),
        actor_id=TEXT, recipient_or_object=TEXT, content=TEXT, verbatim_if_available=TEXT,
        evidence_ids=IDS, support_intervals=array(obj(start_sec=NUMBER, end_sec=NUMBER, reason=TEXT)),
        source_modality=enum("visual", "transcript", "onscreen_text", "combined"),
        status=STATUS, uncertainty=TEXT, outside_context_dependency=TEXT, uncertainty_codes=CODES,
        visual_followup_possible={"type": "boolean"}, visual_followup_question=TEXT)),
    relations=array(obj(id=TEXT, record_ids=IDS,
                        type=enum("question_answer", "request_response", "correction", "temporal", "other"),
                        description=TEXT, evidence_ids=IDS, status=STATUS, uncertainty=TEXT)),
    input_limitations=IDS)
FOLLOWUP = obj(
    items=array(obj(id=TEXT, reason_codes=CODES, decision=enum("resolved", "partial", "unresolved"),
                    content=TEXT, actor_id=TEXT, claim_scope=enum("same_information", "narrowed_or_changed"),
                    new_evidence_ids=IDS, new_evidence_explanation=TEXT, remaining_uncertainty=TEXT,
                    human_check=TEXT)),
    batch_limitations=IDS)
