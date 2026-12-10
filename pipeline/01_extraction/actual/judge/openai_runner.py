"""Single-request Responses API transport for the direct comparison judge."""
import base64
from http.client import HTTPSConnection, HTTPException
import json
import os
from pathlib import Path
import re


def api_key():
    key = os.environ.get("OPENAI_API_KEY", "").strip()
    if key:
        return key
    settings = Path(__file__).resolve().parent.parent / ".env"
    if settings.is_file():
        for line in settings.read_text(encoding="utf-8-sig").splitlines():
            match = re.fullmatch(r"""\s*(?:export\s+)?OPENAI_API_KEY\s*=\s*(?:"([^"]+)"|'([^']+)'|([^#\s]+))\s*(?:#.*)?""", line)
            if match:
                return next(value for value in match.groups() if value is not None)
    raise ValueError("Set OPENAI_API_KEY in the environment or project .env")


def run_api(prompt, evidence, images, schema, model):
    if not model:
        raise ValueError("The API backend requires --model")
    response_schema = direct_schema(schema, evidence)
    return structured_call(prompt, evidence, images, response_schema, model)


def direct_schema(schema, evidence):
    response_schema = json.loads(schema.read_text(encoding="utf-8"))
    item_fields = response_schema["properties"]["items"]["items"]["properties"]
    for role, clip in evidence.items():
        item_fields[f"{role}_evidence"]["items"]["enum"] = [entry["id"] for entry in clip["timeline"]]
    return response_schema


def structured_call(prompt, evidence, images, response_schema, model, on_response=None, max_output_tokens=None,
                    reasoning_effort="none", timeout_seconds=120, service_tier=None,
                    cache_shared_instructions=False, on_request=None):
    content = [{"type": "input_text", "text": json.dumps(evidence, ensure_ascii=False)}]
    mime_types = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
    for frame in images:
        encoded = base64.b64encode(frame.read_bytes()).decode("ascii")
        content.append({"type": "input_image", "image_url": f"data:{mime_types[frame.suffix.lower()]};base64,{encoded}"})
    request = {
        "model": model, "instructions": prompt, "input": [{"role": "user", "content": content}],
        "store": False, "reasoning": {"effort": reasoning_effort},
        "text": {"format": {"type": "json_schema", "name": "direct_judgment", "strict": True,
                            "schema": response_schema}},
    }
    if max_output_tokens is not None:
        request.update(max_output_tokens=max_output_tokens, service_tier="default")
    if service_tier is not None:
        request["service_tier"] = service_tier
    if cache_shared_instructions:
        request.pop('instructions')
        request['input'].insert(0,dict(role='developer',content=[dict(type='input_text',text=prompt,
            prompt_cache_breakpoint=dict(mode='explicit',ttl='30m'))]))
        request['prompt_cache_options']=dict(mode='explicit',ttl='30m')
    if on_request is not None:
        on_request(request)
    connection = HTTPSConnection("api.openai.com", timeout=timeout_seconds)
    try:
        connection.request("POST", "/v1/responses", body=json.dumps(request).encode("utf-8"),
                           headers={"Content-Type": "application/json", "Authorization": "Bearer " + api_key()})
        response = connection.getresponse()
        if response.status != 200:
            # API error messages can echo credential fragments or input data.
            body = response.read()
            try:
                error = json.loads(body).get("error", {})
            except (ValueError, UnicodeError):
                error = {}
            code = error.get("code") or error.get("type")
            safe_code = code if isinstance(code, str) and re.fullmatch(r"[a-zA-Z0-9_-]+", code) else "unknown"
            raise ValueError(f"OpenAI API returned HTTP {response.status} ({safe_code})")
        data = json.loads(response.read())
    except HTTPException as exc:
        raise OSError(f"OpenAI connection error: {type(exc).__name__}") from None
    finally:
        connection.close()
    if on_response is not None:
        on_response(data)
    if data.get("status") != "completed":
        if data.get("status") == "incomplete":
            reason=(data.get("incomplete_details") or {}).get("reason")
            if reason in ("content_filter","max_output_tokens"):
                raise ValueError(f"Incomplete response ({reason})")
        raise ValueError(f"Incomplete response ({data.get('status')})")
    messages = [entry for entry in data["output"] if entry.get("type") == "message"]
    parts = messages[-1]["content"] if messages else []
    if any(part.get("type") == "refusal" for part in parts):
        raise ValueError("Model declined to return a judgment")
    result = json.loads("".join(part["text"] for part in parts if part.get("type") == "output_text"))
    return result, {"runner": "openai-responses", "model": data["model"], "reasoning_effort": reasoning_effort,
                    "response_id": data["id"], "usage": data["usage"]}
