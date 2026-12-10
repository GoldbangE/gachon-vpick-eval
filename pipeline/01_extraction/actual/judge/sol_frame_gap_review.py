"""Review deferred FRAME_GAP records using denser frames from the source video."""
from collections import Counter
import msvcrt
import os
from pathlib import Path
import statistics
import time

import full_video_extraction as extraction
from codex_cache_runner import invoke, save
from extraction_format import validate_format
from resolve_extraction_uncertainty import PROMPT, SCHEMA


OUT = extraction.OUT / 'sol_high_frame_review'
MEDIA = extraction.MEDIA / 'sol_high_frame_review'
MODEL = 'gpt-6-sol'
MAX_IMAGES = 60
IMAGES_PER_TARGET = 20
REVIEW_PROMPT = PROMPT + '''
이 작업은 원본 기록의 FRAME_GAP만 추가 화면으로 재검사한다. 각 대상의 allowed_frame_ids에 나열된 N ID만 근거로 쓴다.
원래 기록이 프레임 사이 동작을 주장하는 경우 두 정지 화면에서 전후 자세가 달라졌다는 사실만으로 그 동작 전체를 확정하지 않는다.
추가 화면 간격도 부족하거나 원음 등 다른 근거가 필요하면 partial 또는 unresolved로 남긴다.
'''


def plan(items, duration):
    windows = []
    for item in items:
        spans = item['support_intervals']
        start = max(0.0, min(t['start_sec'] for t in spans) - 1)
        end = min(duration, max(t['end_sec'] for t in spans) + 1)
        windows.append((start, end, item))
    windows.sort(key=lambda x: (x[0], x[1], x[2]['record_id']))
    batch_size = MAX_IMAGES // IMAGES_PER_TARGET
    return [windows[i:i+batch_size] for i in range(0, len(windows), batch_size)]


def prepare(video, key, targets):
    cached = OUT / 'inputs' / f'{key}.json'
    if cached.exists():
        return extraction.read(cached)
    group = video['group']
    evidence = []
    original_folder = extraction.OUT / 'videos' / group
    persons = {}
    records = []
    for index, (left, right, item) in enumerate(targets, 1):
        fps = min(4, (IMAGES_PER_TARGET - 2) / max(0.01, right - left))
        frames = extraction.frames(Path(video['path']), MEDIA / key / str(index), left, right, fps, 960)
        if len(frames) > IMAGES_PER_TARGET:
            frames = [frames[round(i * (len(frames) - 1) / (IMAGES_PER_TARGET - 1))]
                      for i in range(IMAGES_PER_TARGET)]
        frames_with_ids = [(f'N{i:04}', frame) for i, frame in enumerate(frames, len(evidence)+1)]
        evidence.extend(frames_with_ids)
        source_name = Path(item['extraction_input']).name
        chunk = extraction.read(original_folder / 'inputs' / source_name)
        observed = extraction.read(original_folder / 'extractions' / source_name)
        for p in chunk['payload']['previous_person_registry'] + observed['persons']:
            persons[p['id']] = p
        # Retain all other uncertainty tags for the adoption decision.
        gaps = [b['sec']-a['sec'] for a,b in zip(frames, frames[1:])]
        records.append(dict(item['record'], allowed_frame_ids=[ref for ref,_ in frames_with_ids],
                            median_frame_spacing_sec=statistics.median(gaps) if gaps else None))
    transcript = extraction.read(extraction.MEDIA / group / 'transcript.json')['transcript']
    local_transcript = {k:v for k,v in transcript.items()
                        if any(v[1]>=start and v[0]<=end for start,end,_ in targets)}
    batch = dict(payload=dict(targets=records, persons=list(persons.values()),
        frames_sec={ref:frame['sec'] for ref,frame in evidence}, transcript_unverified=local_transcript,
        source_limitations='No raw audio or speaker diarization'),
        images=[frame['path'] for _,frame in evidence])
    save(cached, batch)
    return batch


def review(video, key, targets):
    batch = prepare(video, key, targets)
    result = invoke(MODEL, key, REVIEW_PROMPT, batch['payload'], [Path(p) for p in batch['images']],
                    SCHEMA, output_dir=OUT/'private', reasoning_effort='high', timeout_seconds=300)
    if result is None:
        record = extraction.read(OUT/'private/calls'/MODEL/key/'record.json')
        raise ValueError(record.get('error', 'No model result')[:220])
    validate_format(result, SCHEMA)
    by_id = {r['id']:r for r in batch['payload']['targets']}
    if len(result['items'])!=len(by_id) or {r['id'] for r in result['items']}!=set(by_id):
        raise ValueError('Output target IDs do not match the requested targets')
    rows = []
    for revision in result['items']:
        original = by_id[revision['id']]
        new_evidence = set(revision['new_evidence_ids'])
        invalid = sorted(new_evidence - set(original['allowed_frame_ids']))
        decision = revision['decision']
        if invalid:
            decision = 'unresolved'
        elif decision == 'resolved' and (not new_evidence or not revision['new_evidence_explanation'].strip()
                or revision['claim_scope']!='same_information' or revision['remaining_uncertainty'].strip()
                or revision['actor_id']=='UNKNOWN'):
            decision = 'partial'
        rows.append(dict(video=video['group'], record_id=revision['id'], original=original,
                         revision=revision, effective_decision=decision, invalid_frame_ids=invalid))
    return rows


def run():
    OUT.mkdir(parents=True, exist_ok=True)
    lock = (OUT/'runner.lock').open('a+b')
    lock.seek(0)
    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
    stats = Counter()
    usage = Counter()
    errors = {}
    consecutive_errors = 0
    manifest = extraction.read(extraction.OUT/'manifest.json')
    sources = {}
    checked = set()
    started = extraction.now()

    def checkpoint(stage):
        save(OUT/'progress.json', dict(stage=stage, model=MODEL, effort='high', start_utc=started,
            updated_utc=extraction.now(), decisions=dict(stats), errors=errors, videos_seen=len(checked),
            total_seen=sum(sources.values()), recorded_usage=dict(usage), process_id=os.getpid()))

    while True:
        for video in manifest:
            group = video['group']
            pending_file = extraction.OUT/'videos'/group/'deferred_frame_review.json'
            if group in checked or not pending_file.exists():
                continue
            items = extraction.read(pending_file)
            sources[group] = len(items)
            for i, targets in enumerate(plan(items, video['duration_sec']), 1):
                key = f'{group}-gap-{i:03}'
                output = OUT/'results'/f'{key}.json'
                checkpoint('running')
                try:
                    rows = extraction.read(output) if output.exists() else review(video, key, targets)
                    if not output.exists():
                        save(output, rows)
                    stats.update(x['effective_decision'] for x in rows)
                    consecutive_errors = 0
                except Exception as error:
                    message = str(error)
                    errors[key] = dict(error=message[:250], targets=[x['record_id'] for _,_,x in targets])
                    consecutive_errors += 1
                    if consecutive_errors >= 3 or any(s in message.lower()
                            for s in ('usage limit', 'rate limit', 'quota', '429', 'authentication')):
                        checkpoint('stopped_on_errors')
                        return
                call_path = OUT/'private/calls'/MODEL/key/'record.json'
                if call_path.exists():
                    for event_usage in extraction.read(call_path).get('usage', []):
                        usage.update(event_usage)
                checkpoint('running')
            checked.add(group)
        retry = extraction.OUT/'batch_timeout_retry_result.json'
        if retry.exists():
            # A last pass catches new files saved immediately before the retry finished.
            if all(not (extraction.OUT/'videos'/x['group']/'deferred_frame_review.json').exists()
                   or x['group'] in checked for x in manifest):
                checkpoint('finished')
                break
            continue
        checkpoint('waiting_for_extraction')
        time.sleep(30)


if __name__=='__main__':
    run()
