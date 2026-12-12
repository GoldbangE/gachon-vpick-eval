"""One-shot model calls. Credentials, request bodies and CLI event logs are never saved here."""
from __future__ import annotations

import base64
from http.client import HTTPSConnection
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory

SAFE_ID = re.compile(r"[A-Za-z0-9_-]+\Z")


def api_key(env_file: Path | None) -> str:
    key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not key and env_file is not None:
        for line in env_file.read_text(encoding="utf-8-sig").splitlines():
            match = re.fullmatch(r"\s*(?:export\s+)?OPENAI_API_KEY\s*=\s*(?:\"([^\"]+)\"|'([^']+)'|([^#\s]+))\s*(?:#.*)?", line)
            if match:
                key = next(part for part in match.groups() if part is not None)
                break
    if not key:
        raise ValueError("Set OPENAI_API_KEY or pass --env-file")
    return key


def validate(value, schema):
    """Check the strict JSON subset used by all three stages before caching."""
    kind = schema["type"]
    if kind == "object":
        props = schema["properties"]
        if not isinstance(value, dict) or set(value) != set(props):
            raise ValueError("Unexpected model response fields")
        for key, spec in props.items():
            validate(value[key], spec)
    elif kind == "array":
        if not isinstance(value, list):
            raise ValueError("Expected an array")
        for item in value:
            validate(item, schema["items"])
    elif not ((kind == "integer" and type(value) is int)
              or (kind == "number" and type(value) in (float, int) and math.isfinite(value))
              or (kind == "boolean" and type(value) is bool)
              or (kind == "string" and isinstance(value, str))):
        raise ValueError(f"Expected {kind} in model response")
    if "enum" in schema and value not in schema["enum"]:
        raise ValueError("Unexpected choice in model response")


def _api(model, effort, instructions, payload, schema, images, key, timeout, name):
    content = [{"type": "input_text", "text": json.dumps(payload, ensure_ascii=False)}]
    for path in images:
        mime = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
                ".webp": "image/webp"}[path.suffix.lower()]
        encoded = base64.b64encode(path.read_bytes()).decode("ascii")
        content.append({"type": "input_image", "image_url": f"data:{mime};base64,{encoded}"})
    request = {"model": model, "instructions": instructions,
               "input": [{"role": "user", "content": content}], "store": False,
               "reasoning": {"effort": effort},
               "text": {"format": {"type": "json_schema", "name": name,
                                   "strict": True, "schema": schema}}}
    connection = HTTPSConnection("api.openai.com", timeout=timeout)
    try:
        connection.request("POST", "/v1/responses", body=json.dumps(request).encode("utf-8"),
                           headers={"Content-Type": "application/json", "Authorization": "Bearer " + key})
        response = connection.getresponse()
        body = response.read()
        if response.status != 200:
            # API error bodies can echo input or credentials; do not print them.
            try:
                error = json.loads(body).get("error", {})
                code = error.get("code") or error.get("type")
            except (ValueError, UnicodeError, AttributeError):
                code = None
            safe = code if isinstance(code, str) and SAFE_ID.fullmatch(code) else "unknown"
            raise RuntimeError(f"API HTTP {response.status} ({safe})")
        data = json.loads(body)
    finally:
        connection.close()
    if data.get("status") != "completed":
        raise RuntimeError(f"API response status: {data.get('status')}")
    messages = [part for part in data.get("output", []) if part.get("type") == "message"]
    if not messages or any(part.get("type") == "refusal" for part in messages[-1].get("content", [])):
        raise RuntimeError("No answer or model refusal")
    output_text = "".join(part["text"] for part in messages[-1]["content"]
                          if part.get("type") == "output_text")
    return json.loads(output_text), {"response_id": data.get("id"),
                                     "returned_model": data.get("model"), "usage": data.get("usage")}


def _codex(model, effort, instructions, payload, schema, images, timeout):
    program = shutil.which("codex")
    if not program:
        raise RuntimeError("Codex CLI not found on PATH")
    if not SAFE_ID.fullmatch(effort):
        raise ValueError("Invalid reasoning effort")
    with TemporaryDirectory(prefix="vpick-cli-") as scratch:
        root = Path(scratch).resolve()
        cwd = root / "empty"
        cwd.mkdir()
        spec, answer = root / "schema.json", root / "answer.json"
        spec.write_text(json.dumps(schema, ensure_ascii=False), encoding="utf-8")
        command = [program, "exec", "--ignore-user-config", "--ephemeral",
                   "--skip-git-repo-check", "--sandbox", "read-only", "--cd", str(cwd),
                   "--model", model, "-c", f'model_reasoning_effort="{effort}"',
                   "-c", 'web_search="disabled"', "--output-schema", str(spec),
                   "--output-last-message", str(answer), "--json"]
        for feature in ("shell_tool", "hooks", "apps", "plugins", "multi_agent",
                        "multi_agent_v2", "image_generation"):
            command.extend(["--disable", feature])
        for i, path in enumerate(images):
            # Keep argument length bounded and local filenames out of the model prompt.
            target = root / f"f{i}{path.suffix.lower()}"
            shutil.copyfile(path, target)
            command.extend(["--image", str(target)])
        command.append("-")
        content = instructions + "\n\n" + json.dumps(payload, ensure_ascii=False)
        try:
            proc = subprocess.run(command, cwd=cwd, input=content.encode("utf-8"),
                                  capture_output=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            raise RuntimeError("Codex CLI timed out") from None
        events = []
        for line in proc.stdout.splitlines():
            try:
                event = json.loads(line)
            except (ValueError, UnicodeError):
                continue
            if isinstance(event, dict):
                events.append(event)
        completed = [event for event in events if event.get("type") == "turn.completed"]
        if (proc.returncode or not answer.is_file() or len(completed) != 1
                or any(e.get("type") == "turn.failed" for e in events)):
            raise RuntimeError(f"Codex CLI failed (exit {proc.returncode}). Check login, model and CLI version.")
        for event in events:
            if event.get("type") in ("item.started", "item.completed"):
                if event.get("item", {}).get("type") not in ("agent_message", "reasoning"):
                    raise RuntimeError("Unexpected tool or non-message activity during inference")
        if any(cwd.iterdir()):
            raise RuntimeError("Inference directory changed")
        return json.loads(answer.read_text(encoding="utf-8-sig")), {
            "backend": "codex", "usage": completed[0].get("usage")}


def request_with_metadata(*, model: str, effort: str, instructions: str, payload: dict,
                          schema: dict, images: list[Path] | None = None, backend: str = "api",
                          env_file: Path | None = None, timeout: int = 900, key: str | None = None,
                          name: str = "pipeline_output") -> tuple[dict, dict]:
    if not model or timeout <= 0:
        raise ValueError("Specify a model and a positive timeout")
    frames = [Path(frame) for frame in (images or [])]
    if backend == "codex":
        result, metadata = _codex(model, effort, instructions, payload, schema, frames, timeout)
    elif backend == "api":
        result, metadata = _api(model, effort, instructions, payload, schema, frames,
                                key or api_key(env_file), timeout, name)
    else:
        raise ValueError("Unsupported model backend")
    validate(result, schema)
    return result, metadata


def request_json(**kwargs) -> dict:
    return request_with_metadata(**kwargs)[0]
