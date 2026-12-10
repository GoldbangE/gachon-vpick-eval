"""Budgeted Responses API transport for the longform extraction runner."""
from threading import BoundedSemaphore, Lock
from time import monotonic

from codex_cache_runner import fingerprint, save, validate_schema
from openai_runner import api_key, structured_call


class BudgetedExtractionAPI:
    # Integer nanodollars. Bound each call at the full Terra context, the
    # long-context uncached rate, and the model's native output ceiling.
    RESERVE = 1_050_000 * 2000 + 128_000 * 7500

    def __init__(self, path, slots, read):
        api_key()
        self.path = path
        self.read = read
        self.lock = Lock()
        self.slots = BoundedSemaphore(slots)
        self.disabled = False
        self.budget = 30_000_000_000
        self.entries = read(path)['calls'] if path.exists() else []
        # The caller holds the single-runner lock. In-flight calls from an
        # earlier process may still be billable and retain their reservation.
        for entry in self.entries:
            if entry['status'] == 'in_flight':
                entry['status'] = 'interrupted'
        self.save()

    def save(self):
        spent = sum(x.get('actual_nano', 0) for x in self.entries)
        reserved = sum(x['reserved_nano'] for x in self.entries if 'actual_nano' not in x)
        save(self.path, dict(limit_usd=30, spent_usd=spent/1e9, reserved_usd=reserved/1e9,
                            disabled=self.disabled, calls=self.entries))
        return spent + reserved

    def try_call(self, directory, request, timeout):
        if not self.slots.acquire(blocking=False):
            return None
        try:
            with self.lock:
                if self.disabled or self.save() + self.RESERVE > self.budget:
                    return None
                entry = dict(call=str(directory), reserved_nano=self.RESERVE, status='in_flight')
                self.entries.append(entry)
                self.save()
            started = monotonic()

            def settle(data):
                usage = data.get('usage')
                if not usage:
                    return
                inputs, outputs = usage['input_tokens'], usage['output_tokens']
                cached = (usage.get('input_tokens_details') or {}).get('cached_tokens', 0)
                reasoning = (usage.get('output_tokens_details') or {}).get('reasoning_tokens', 0)
                long = inputs > 272000
                actual = (inputs-cached)*(2000 if long else 1000) + cached*(100 if long else 50)
                actual += outputs*(7500 if long else 5000)
                with self.lock:
                    entry.update(actual_nano=actual, response_id=data.get('id'), usage={
                        'input_tokens':inputs, 'cached_input_tokens':cached, 'output_tokens':outputs,
                        'reasoning_output_tokens':reasoning})
                    if actual > self.RESERVE:
                        self.disabled = True
                    self.save()

            try:
                from pathlib import Path
                result, metadata = structured_call(
                    request['prompt'], request['payload'], [Path(p) for p in request['images']],
                    request['schema'], request['model'], on_response=settle,
                    service_tier="default",
                    reasoning_effort=request['reasoning_effort'], timeout_seconds=timeout)
                validate_schema(result, request['schema'])
                if 'actual_nano' not in entry:
                    raise ValueError('API response has no usage')
            except Exception as error:
                message = str(error)
                with self.lock:
                    entry['status'] = 'failed'
                    entry['error'] = message[:250]
                    # An explicit request rejection did not generate an output.
                    if any(f'HTTP {code} (' in message for code in (400, 401, 403, 404, 429)):
                        entry.setdefault('actual_nano', 0)
                    if any(f'HTTP {code} (' in message for code in (400, 401, 403, 404)) or 'insufficient_quota' in message:
                        self.disabled = True
                    self.save()
                print(f'{directory.name}: API failed ({message[:120]}); falling back to Codex', flush=True)
                return None
            with self.lock:
                entry['status'] = 'completed'
                self.save()
            attempt = max((int(p.stem.split('-')[-1]) for p in directory.glob('attempt-*.json')), default=0)+1
            record = dict(model=request['model'], reasoning_effort=request['reasoning_effort'],
                          key=directory.name, attempt=attempt, status='ok', result=result,
                          request_sha256=fingerprint(request), non_message_items=[],
                          usage=[entry['usage']], elapsed_seconds=round(monotonic()-started,3),
                          execution=dict(api_key_client=True, transport='responses_api',
                                         response_id=metadata['response_id']))
            save(directory/'request.json', request)
            save(directory/f'attempt-{attempt}.json', record)
            save(directory/'record.json', record)
            print(f'{directory.name}: API ok (${entry["actual_nano"]/1e9:.4f})', flush=True)
            return result
        finally:
            self.slots.release()
