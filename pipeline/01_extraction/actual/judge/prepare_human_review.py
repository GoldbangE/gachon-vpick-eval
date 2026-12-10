"""Prepare evidence and a smaller task queue without altering extraction records."""
from collections import Counter, defaultdict
import re

from codex_cache_runner import save
from full_video_extraction import MEDIA, OUT, now, read


DEST = OUT / 'human_review_preprocess_v1'
GUIDANCE = {
    'FRAME_GAP': '추가 화면에서 앞뒤 행동과 전환 지점을 확인',
    'VISUAL_UNCLEAR': '원본 확대 화면에서 글자·물체·숫자를 확인',
    'SPEAKER_UNKNOWN': '화자 불명 표시 유지. 화자·역할·발화자 신원이 정답에 필요한 문항에서 제외',
    'TRANSCRIPT_CONFLICT': '같은 발언의 전사와 자막을 별도로 보관. 대응이 불확실하면 원음 또는 화면 확인',
    'ENTITY_AMBIGUOUS': '대상·인물의 특징과 앞뒤 등장 기록으로 동일성 확인',
    'BOUNDARY_CONTEXT': '앞뒤 추출 구간의 맥락을 비교하고 후보 구간만으로 알 수 있는지 확인',
    'INFERENCE_REQUIRED': '관찰한 사실과 추론을 분리. 근거로 뒷받침되는 관찰만 사용',
    'NO_TAG': '원래 불확실 사유를 읽고 검수 항목을 먼저 분류',
}


def normalized(text):
    return re.sub(r'[^\w]', '', text.casefold(), flags=re.UNICODE)


def unattributed_quote(record, transcript, tags):
    if tags != {'SPEAKER_UNKNOWN'} or record['type'] != 'speech':
        return None
    if record.get('outside_context_dependency') or record.get('structural_issues'):
        return None
    quote = record.get('verbatim_if_available', '').strip()
    if re.search(r'[:：/…]|\.\.\.|^\s*[\[{(]|\bP\d+\b|(?:전사|자막)\s*[:：]|^.{0,4}그거(?:는|가|를)?\b', quote):
        return None
    plain = normalized(quote)
    if len(plain) < 15:
        return None
    evidence = []
    for key in record['evidence_ids']:
        if key in transcript and plain in normalized(transcript[key][2]):
            evidence.append(key)
    if evidence:
        return dict(quote=quote, evidence_ids=evidence, actor=None,
                    scope='발언 내용만 잠정 사용. 발화자·상대·역할을 묻는 문항에는 사용 불가')
    return None


def key(group, item):
    return group, item['id']


def group_windows(cases):
    """Combine nearby checks when the reviewer can use the same short clip."""
    windows = []
    for case in sorted(cases, key=lambda x: (x['video'], x['start_sec'] is None,
                       x['start_sec'] or 0, x['end_sec'] or 0, x['record_id'])):
        start, end = case['start_sec'], case['end_sec']
        if windows and start is not None:
            current = windows[-1]
            if (current['video'] == case['video'] and current['end_sec'] is not None
                    and start <= current['end_sec'] + 2
                    and max(end, current['end_sec']) - current['start_sec'] <= 25):
                current['end_sec'] = max(end, current['end_sec'])
                current['records'].append(case)
                continue
        windows.append(dict(video=case['video'], start_sec=start, end_sec=end, records=[case]))
    for window in windows:
        window['tags'] = sorted({tag for item in window['records'] for tag in item['review_tags']})
        window['checks'] = [GUIDANCE[tag] for tag in window['tags']]
    return windows


def main():
    captions = {(r['video'], r['record_id']):r
                for r in read(OUT/'caption_preference_v1/dual_evidence.json')}
    sol = {(r['video'],r['record_id']):r
           for f in (OUT/'sol_high_frame_review/results').glob('*.json') for r in read(f)}
    state = read(OUT/'progress.json')['videos']
    forms = defaultdict(list)
    tag_counts = {tag:Counter() for tag in GUIDANCE}
    examined = set()
    deferred_without_review = 0
    for group, video in state.items():
        if video['stage'] != 'complete':
            continue
        folder = OUT/'videos'/group
        direct = [(x['original'], 'direct', x.get('revision')) for x in read(folder/'human_review.json')]
        deferred_path = folder/'deferred_frame_review.json'
        deferred = [(x['record'], 'frame_gap', None) for x in read(deferred_path)] if deferred_path.exists() else []
        transcript_path = MEDIA/group/'transcript.json'
        transcript = read(transcript_path)['transcript'] if transcript_path.exists() else {}
        if not transcript and group=='KjLXdBViduo':
            baseline = read(OUT.parent/'common_exam_generation_prep_20261206_v2/media/L/input.json')
            transcript = baseline['payload']['transcript_unverified']
        for record, origin, prior in direct+deferred:
            identity = key(group,record)
            if identity in examined:
                raise ValueError(f'Duplicate review row: {identity}')
            examined.add(identity)
            overlay = sol.get(identity) if origin=='frame_gap' else None
            if origin=='frame_gap' and overlay is None:
                deferred_without_review += 1
                continue
            codes = (overlay['revision']['reason_codes'] if overlay is not None
                     else record.get('uncertainty_codes', []))
            if overlay is not None and overlay['effective_decision']=='resolved':
                forms['sol_resolved_candidates'].append(overlay)
                continue
            if overlay is not None and overlay['effective_decision']=='partial' and not codes:
                codes = record.get('uncertainty_codes', [])
            tags = set(codes) or {'NO_TAG'}
            if tags-GUIDANCE.keys():
                raise ValueError(f'Unknown review tag: {tags-GUIDANCE.keys()}')
            for tag in tags:
                tag_counts[tag]['before'] += 1
            caption = captions.get(identity)
            if caption and 'TRANSCRIPT_CONFLICT' in tags:
                tags.remove('TRANSCRIPT_CONFLICT')
                tag_counts['TRANSCRIPT_CONFLICT']['dual_evidence_saved'] += 1
            quote = unattributed_quote(record,transcript,tags)
            # A caption correction may still be needed before reusing the old quote.
            if caption is not None:
                quote = None
            spans = record.get('support_intervals',[])
            times = [(span['start_sec'],span['end_sec']) for span in spans
                     if 0<=span['start_sec']<=span['end_sec']]
            review_tags = tags - {'SPEAKER_UNKNOWN'}
            case = dict(video=group, record_id=record['id'], record_type=record['type'],
                start_sec=min((t[0] for t in times),default=None), end_sec=max((t[1] for t in times),default=None),
                original=record, remaining_tags=sorted(tags), review_tags=sorted(review_tags), transcript_caption_evidence=caption,
                visual_revision=(overlay or {}).get('revision') or prior,
                evidence_dir=str(folder.relative_to(OUT)), conditional_quote=quote)
            if 'SPEAKER_UNKNOWN' in tags:
                case['speaker_status'] = 'unknown'
                case['exclude_speaker_dependent_questions'] = True
            if not tags:
                forms['dual_evidence_without_upfront_review'].append(case)
            elif not review_tags:
                tag_counts['SPEAKER_UNKNOWN']['recorded_without_human_review'] += 1
                if quote:
                    forms['speaker_only_optional'].append(case)
                    tag_counts['SPEAKER_UNKNOWN']['optional_for_speaker_independent_use'] += 1
                else:
                    forms['speaker_only_unattributed'].append(case)
            else:
                forms['human_priority'].append(case)
                for tag in review_tags:
                    tag_counts[tag]['human_priority'] += 1
    priority = forms['human_priority']
    windows = group_windows(priority)
    assert sum(len(w['records']) for w in windows) == len(priority)
    for name in ('dual_evidence_without_upfront_review','speaker_only_optional','speaker_only_unattributed','sol_resolved_candidates'):
        save(DEST/f'{name}.json',forms[name])
    save(DEST/'human_review_windows.json',windows)
    counts = {
        'human_records_before':len(priority)+len(forms['dual_evidence_without_upfront_review'])
            +len(forms['speaker_only_optional'])+len(forms['speaker_only_unattributed']),
        'human_priority_records':len(priority),
        'human_review_windows':len(windows),
        'dual_evidence_without_other_tags':len(forms['dual_evidence_without_upfront_review']),
        'dual_evidence_without_upfront_review':len(forms['dual_evidence_without_upfront_review'])
            +sum(x['transcript_caption_evidence'] is not None for x in forms['speaker_only_unattributed']),
        'optional_if_speaker_not_needed':len(forms['speaker_only_optional']),
        'speaker_unknown_without_review':len(forms['speaker_only_optional'])+len(forms['speaker_only_unattributed']),
        'sol_resolved_candidates':len(forms['sol_resolved_candidates']),
        'sol_review_pending':deferred_without_review,
    }
    save(DEST/'summary.json',dict(utc=now(),videos_complete=sum(v['stage']=='complete' for v in state.values()),
        counts=counts, tags={t:dict(v) for t,v in tag_counts.items()}, review_tasks=GUIDANCE,
        original_records_changed=False))
    print(counts)


if __name__=='__main__':
    main()
