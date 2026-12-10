"""Fixed-cwd Codex inference; compatible with completed legacy request records.

Video/images and questions are still sent in a fresh ephemeral chat each time.
There is no API-key client, conversation reuse, retrieval, or answer batching.
"""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import threading
import time

from schema_validation import validate_schema

ROOT = Path(__file__).resolve().parents[1]
CONTEXT = ROOT / 'tmp/judge_inference_context_v1'
_locks = {}
_lock_guard = threading.Lock()


def save(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + f'.{threading.get_ident()}.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    temporary.replace(path)


def request_for(model, prompt, payload, images, schema, effort):
    # Keep the legacy input fingerprint exact. Execution metadata belongs in record.json.
    return dict(prompt=prompt, payload=payload, images=[str(p) for p in images], schema=schema,
                model=model, reasoning_effort=effort,
                image_sha256=[hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in images])


def fingerprint(request):
    return hashlib.sha256(json.dumps(request, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def completed_result(directory, request, retry_errors=False):
    """Read a successful result without touching it, or reject a changed input."""
    path = Path(directory) / 'record.json'
    if not path.exists():
        return False, None
    old = json.loads(path.read_text(encoding='utf-8-sig'))
    if old['request_sha256'] != fingerprint(request):
        raise ValueError('Refusing changed protocol: ' + str(directory))
    recorded_request = json.loads((Path(directory) / 'request.json').read_text(encoding='utf-8-sig'))
    if recorded_request != request:
        raise ValueError('Recorded input differs from its fingerprint')
    if old['status'] == 'ok':
        validate_schema(old['result'], request['schema'])
        if old.get('non_message_items'):
            raise ValueError('Cached result contains forbidden tool activity')
        return True, old['result']
    return (not retry_errors), None


def invoke(model, key, prompt, payload, images, schema, retry_errors=False, output_dir=None,
           timeout_seconds=600, reasoning_effort='medium'):
    if output_dir is None:
        raise ValueError('An explicit experiment output_dir is required')
    if reasoning_effort not in ('low', 'medium', 'high', 'xhigh', 'max', 'ultra'):
        raise ValueError('Unsupported reasoning effort')
    directory = Path(output_dir).resolve() / 'calls' / model / key
    with _lock_guard:
        lock = _locks.setdefault(str(directory), threading.Lock())
    with lock:
        request = request_for(model, prompt, payload, images, schema, reasoning_effort)
        found, result = completed_result(directory, request, retry_errors)
        if found:
            return result
        return _run(directory, key, request, timeout_seconds)


def _run(directory, key, request, timeout_seconds):
    CONTEXT.mkdir(parents=True, exist_ok=True)
    if any(CONTEXT.iterdir()):
        raise ValueError('The fixed measurement cwd must remain empty')
    directory.mkdir(parents=True, exist_ok=True)
    save(directory / 'request.json', request)
    save(directory / 'schema.json', request['schema'])
    program = shutil.which('codex')
    if not program:
        raise RuntimeError('Codex CLI unavailable')
    attempt = len(list(directory.glob('attempt-*.json'))) + 1
    start = time.monotonic()
    record = dict(model=request['model'], reasoning_effort=request['reasoning_effort'], key=key,
                  request_sha256=fingerprint(request), attempt=attempt,
                  started_utc=datetime.now(timezone.utc).isoformat(),
                  execution=dict(runner='codex_cache_runner_v2', transport='codex_exec',
                                 working_directory=str(CONTEXT), fresh_ephemeral_chat=True,
                                 history_reused=False, api_key_client=False))
    try:
        with TemporaryDirectory(prefix='judge-output-') as scratch:
            answer = Path(scratch) / 'answer.json'
            cmd = [program, 'exec', '--ignore-user-config', '--ephemeral', '--skip-git-repo-check',
                   '--sandbox', 'read-only', '--cd', str(CONTEXT), '--model', request['model'],
                   '-c', f'model_reasoning_effort="{request["reasoning_effort"]}"',
                   '-c', 'web_search="disabled"', '--output-schema', str(directory / 'schema.json'),
                   '--output-last-message', str(answer), '--json']
            for feature in ('shell_tool', 'hooks', 'apps', 'plugins', 'multi_agent', 'multi_agent_v2', 'image_generation'):
                cmd += ['--disable', feature]
            for path in request['images']:
                cmd += ['--image', str(Path(path).resolve())]
            cmd += ['-']
            if len(subprocess.list2cmdline(cmd)) >= 32700:
                raise ValueError('Windows command too long; use short staged image paths')
            record['command'] = cmd
            content = request['prompt'] + '\n\n' + json.dumps(request['payload'], ensure_ascii=False)
            with (directory / f'events-{attempt}.jsonl').open('wb') as stdout, (directory / f'stderr-{attempt}.txt').open('wb') as stderr:
                proc = subprocess.run(cmd, input=content.encode('utf-8'), stdout=stdout, stderr=stderr,
                                      cwd=CONTEXT, timeout=timeout_seconds)
            events = []
            for line in (directory / f'events-{attempt}.jsonl').read_text(encoding='utf-8', errors='replace').splitlines():
                try:
                    events.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
            record['usage'] = [e['usage'] for e in events if e.get('type') == 'turn.completed' and 'usage' in e]
            record['thread_ids'] = [e['thread_id'] for e in events if e.get('type') == 'thread.started']
            record['exit_code'] = proc.returncode
            forbidden = [e.get('item', {}).get('type') for e in events
                         if e.get('type') == 'item.completed' and e.get('item', {}).get('type') not in ('agent_message', 'reasoning')]
            record['non_message_items'] = forbidden
            if proc.returncode or not answer.exists():
                errors = [e for e in events if e.get('type') in ('error', 'turn.failed')]
                detail = json.dumps(errors, ensure_ascii=False) if errors else (directory / f'stderr-{attempt}.txt').read_text(encoding='utf-8', errors='replace')[-2000:]
                raise RuntimeError(detail[:2500])
            result = json.loads(answer.read_text(encoding='utf-8-sig'))
            validate_schema(result, request['schema'])
            if forbidden:
                raise ValueError('Unexpected tool activity: ' + str(forbidden))
            if any(CONTEXT.iterdir()):
                raise ValueError('Measurement working directory was modified')
            record.update(status='ok', result=result)
    except Exception as error:
        record.update(status='error', error=f'{type(error).__name__}: {error}')
    record['elapsed_seconds'] = round(time.monotonic() - start, 3)
    save(directory / f'attempt-{attempt}.json', record)
    save(directory / 'record.json', record)
    u = record.get('usage', [{}])[-1] if record.get('usage') else {}
    print(f'{key}: {record["status"]} ({record["elapsed_seconds"]}s), cached {u.get("cached_input_tokens", 0)}/{u.get("input_tokens", 0)}', flush=True)
    return record.get('result')
