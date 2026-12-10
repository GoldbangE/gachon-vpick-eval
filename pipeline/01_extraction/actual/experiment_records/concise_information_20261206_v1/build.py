"""Build the current readable corpus without rewriting experimental evidence."""
from collections import Counter
import copy
import hashlib
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from normalize import normalize

OUT=Path(__file__).resolve().parent
ROOT=OUT.parents[1]
SRC=ROOT/'experiment_records/full_video_extraction_20261206_v1'

def read(p):return json.loads(Path(p).read_text(encoding='utf-8-sig'))
def save(p,x):p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(x,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
SOURCES={}
def tracked(p):
    p=Path(p);SOURCES[str(p.relative_to(ROOT))]=sha(p);return read(p)

def index(rows):return {(r['video'],r['record_id']):r for r in rows}
def optional(p):return tracked(p) if Path(p).exists() else []

def main():
    manifest=tracked(SRC/'manifest.json')
    scoped=index(tracked(ROOT/'experiment_records/remaining_fact_scope_review_20261206_v1/all_remaining_review_records.json'))
    visual=index(optional(SRC/'visual_scope_review_policy_v1/effective_records.json'))
    frame=index(optional(SRC/'frame_gap_review_policy_v1/retained_with_uncertainty.json'))
    entities=index(optional(SRC/'human_review_entity_scope_v1/entity_decisions.json'))
    boundary=index(optional(ROOT/'experiment_records/boundary_context_sol_side_20261206_v1/combined_corrections.json'))
    boundary.update(index(optional(ROOT/'experiment_records/boundary_cut_extended_20261206_v1/combined_corrections.json')))
    audit=SRC/'transcript_conflict_audit_v1'
    transcript={}
    for f in ['results.json','combined_policy_v1/final_decisions.json','adoption_v1/stopped_decisions.json','sol_remaining_v1/decisions.json']:
        for r in optional(audit/f):transcript[(r['video'],r['record_id'])]=r
    human={}
    for f in ['separate_video_caption_adoption_v1/effective_results.json','sol_human_viewer/completed_active_review/results.json','terra_human_viewer/completed_review/results.json']:
        for r in optional(audit/f):
            if r.get('accepted_text') or r.get('exclude_utterance_from_exam'):
                human[(r['video'],r['record_id'])]=r
    # Older human exports have a different schema. Preserve their decisions.
    oldfile=audit/'human_viewer/human_decisions.json'
    if oldfile.exists():
        for h in tracked(oldfile).values():
            key=(h['video'],h['record_id'])
            if key in human:continue
            if h['decision']=='adopt_caption' and h.get('caption'):
                human[key]=dict(h,accepted_text=h['caption'],accepted_source='onscreen_text',review_source='individual_human_review')
            elif h['decision']=='retain_uncertainty':
                human[key]=dict(h,retained_uncertainty=True,review_source='individual_human_review')
    counts=Counter();changes=[];allrows=[];videos=[];structure_counts=Counter()

    def format_claim(text,kind,evidence,verification,context):
        before=text
        body,notes,edits=normalize(text,kind,evidence.get('quote'))
        v=copy.deepcopy(verification)
        if notes:v.setdefault('notes',[]).extend(notes)
        if before!=body:
            counts['changed_claims']+=1
            changes.append(dict(**context,kind=kind,before=before,after=body,moved_notes=notes,rules=[e['reason'] for e in edits]))
        return dict(content=body,source=dict(evidence,type=kind,original_content=before),verification=v)

    for video in manifest:
        vid=video['group'];folder=SRC/'videos'/vid
        records={};base_origin={}
        for r in optional(folder/'deferred_frame_review.json'):
            o=r['record'];records[o['id']]=o
            base_origin[o['id']]=dict(phase='deferred_frame_snapshot',revision=None)
        for o in tracked(folder/'automatic_records.json'):
            records[o['id']]=o;base_origin[o['id']]=dict(phase='automatic',revision=None)
        for r in tracked(folder/'human_review.json'):
            o=r['original'];records[o['id']]=o;base_origin[o['id']]=dict(phase='review_snapshot',revision=r.get('revision'))
        for r in tracked(folder/'ai_resolved_candidates.json'):
            o=r['original'];records[o['id']]=o;base_origin[o['id']]=dict(phase='ai_followup_candidate',revision=r.get('revision'))
        structure_root=folder
        reuse=folder/'reuse_manifest.json'
        if reuse.exists():structure_root=Path(tracked(reuse)['extraction_source'])
        structure={'persons':[],'scenes':[],'relations':[]}
        for file in sorted((structure_root/'extractions').glob('*.json')):
            d=tracked(file)
            for category,field in [('persons','visual_description'),('scenes','context'),('relations','description')]:
                for item in d.get(category,[]):
                    x=copy.deepcopy(item)
                    before=x.pop(field,'')
                    body,notes,edits=normalize(before,{'persons':'person','scenes':'scene','relations':'relation'}[category])
                    x[field]=body
                    x['source']=dict(material=str(file.relative_to(ROOT)),chunk_id=file.stem,original_content=before,
                        evidence_ids=item.get('evidence_ids',[]),type='video_model_structure')
                    x['verification']=dict(structure_review_status='not_separately_reviewed',
                        upstream_model_status=item.get('status'),uncertainty=item.get('uncertainty') or item.get('identification_uncertainty',''),
                        new_verification_performed=False,notes=notes,formatting_only=True)
                    if category=='relations':
                        bad=[rid for rid in item.get('record_ids',[]) if scoped.get((vid,rid),{}).get('effective_decision')=='exclude_no_stable_fact']
                        x['verification']['references_excluded_records']=bad
                        x['verification']['dependency_status']='contains_excluded_reference' if bad else 'no_known_excluded_reference'
                    if before!=body:
                        changes.append(dict(video=vid,record_id=item['id'],category=category,before=before,after=body,moved_notes=notes))
                        counts['changed_structure_texts']+=1
                    structure[category].append(x);structure_counts[category]+=1
        output=[]
        for rid,o in records.items():
            key=(vid,rid);phase=base_origin[rid]['phase'];revision=base_origin[rid]['revision']
            body=(revision or {}).get('content') or o['content']
            uncertainty=(revision or {}).get('remaining_uncertainty') or o.get('uncertainty','')
            evidence=dict(material=str((folder/('automatic_records.json' if phase=='automatic' else 'human_review.json' if phase=='review_snapshot' else 'deferred_frame_review.json' if phase=='deferred_frame_snapshot' else 'ai_resolved_candidates.json')).relative_to(ROOT)),
                evidence_ids=o['evidence_ids'],support_intervals=o['support_intervals'],quote=o.get('verbatim_if_available',''))
            disposition='retained' if phase!='review_snapshot' else 'existing_review_material'
            if phase=='deferred_frame_snapshot':disposition='original_frame_review_material_with_uncertainty'
            kind={'visual':'observed_description','onscreen_text':'onscreen_text','transcript':'transcript_record','combined':'mixed_observation_and_speech'}[o['source_modality']]
            specifications=[];review_layers=[];exclusions=[]
            # Existing saved decisions are copied, never re-adjudicated here.
            if key in boundary:
                b=boundary[key];review_layers.append(dict(layer='boundary_review',decision=b['effective_boundary_decision']))
                if b['boundary_only_resolution']:
                    body=b['correction']['corrected_content'];uncertainty=b['correction']['remaining_uncertainty']
                    evidence=dict(evidence,material='prior_boundary_review',required_source_intervals=b['correction']['required_source_intervals'])
            if key in frame:
                f=frame[key];v=f.get('visual_revision')
                review_layers.append(dict(layer='frame_scope',decision='preserve_observation_with_uncertainty'))
                if v:body=v['content'];uncertainty=v['remaining_uncertainty']
            if key in visual:
                v=visual[key];body=v['observed_content'];uncertainty=v.get('excluded_uncertain_detail','')
                evidence=dict(evidence,material='visual_scope_review_policy_v1/effective_records.json')
                review_layers.append(dict(layer='visual_scope',decision='scope_to_observed'))
            verification=dict(upstream_model_status=o.get('status'),new_verification_performed=False,
                actual_speech_verified=False if o['type']=='speech' or o['source_modality'] in ('transcript','combined') else None,
                uncertainty=uncertainty,outside_context_dependency=o.get('outside_context_dependency',''),
                actor_binding='not_reverified_here',formatting_only=True)
            if key in transcript:
                a=transcript[key];review_layers.append(dict(layer='transcript_audit',decision=a.get('action')))
                if a.get('action')=='adopt_caption' and a.get('caption'):
                    specifications=[('‘'+a['caption']+'’라고 적혀 있다.','onscreen_text',dict(evidence,quote=a['caption'],role='prior_caption_adoption'),verification)]
                elif a.get('action')=='keep_both':
                    if a.get('asr'):specifications.append(('미검증 전사에 ‘'+a['asr']+'’라고 기록되어 있다.','transcript_record',dict(evidence,quote=a['asr'],role='unverified_asr'),verification))
                    if a.get('caption'):specifications.append(('화면 자막에 ‘'+a['caption']+'’라고 적혀 있다.','onscreen_text',dict(evidence,quote=a['caption'],role='prior_caption_observation'),verification))
            if key in human:
                h=human[key];review_layers.append(dict(layer='prior_human_or_user_policy',decision=h.get('outcome') or h.get('decision')))
                if h.get('exclude_utterance_from_exam'):
                    disposition='excluded_by_existing_review';specifications=[];body=None
                elif h.get('accepted_text'):
                    cap=h.get('accepted_source')=='onscreen_text'
                    hk='onscreen_text' if cap else 'human_reviewed_text'
                    evidence=dict(evidence,quote=h['accepted_text'],role=h.get('review_source','prior_human_or_user_policy'),
                        accepted_source=h.get('accepted_source'))
                    text=('화면 자막에 ‘'+h['accepted_text']+'’라고 적혀 있다.') if cap else ('‘'+h['accepted_text']+'’라고 말했다.')
                    specifications=[(text,hk,evidence,dict(verification,text_review_status='prior_human_or_user_policy',accepted_source=h.get('accepted_source'),actual_speech_verified=None))]
                    verification['actual_speech_verified']=None
                    verification['text_review_status']='prior_human_or_user_policy'
                    disposition='retained_by_existing_review'
            if key in scoped:
                s=scoped[key];review_layers.append(dict(layer='confirmed_scope',decision=s['effective_decision']))
                disposition=s['effective_decision'];exclusions=s['correction']['exam_exclusions']
                uncertainty=s['correction']['remaining_uncertainty'];specifications=[]
                if disposition=='scoped_usable':
                    sources={q['id']:q for q in s['sources']}
                    for c in s['correction']['kept_claims']:
                        src=sources[c['source_ref']]
                        sv=dict(verification,uncertainty=uncertainty,scope_status='scoped_usable',
                            source_text_review='prior_human_or_user_policy' if src['role']=='human_or_explicit_user_policy' else 'existing_observation',
                            actual_speech_verified=False if c['claim_kind']=='transcript_record' else None)
                        specifications.append((c['text'],c['claim_kind'],dict(material='remaining_fact_scope_review_20261206_v1/all_remaining_review_records.json',
                            ref=c['source_ref'],quote=c['source_quote'],role=src['role'],details=src['metadata']),sv))
                else:body=None
            if not specifications and body is not None:specifications=[(body,kind,evidence,dict(verification,uncertainty=uncertainty))]
            claims=[format_claim(t,k,e,v,dict(video=vid,record_id=rid)) for t,k,e,v in specifications]
            current=' '.join(c['content'] for c in claims if c['content']) if claims else None
            row=dict(id=rid,video_id=vid,scene_id=o.get('scene_id'),type=o['type'],actor_id=o.get('actor_id','UNKNOWN'),
                recipient_or_object=o.get('recipient_or_object',''),content=current,claims=claims,
                source=dict(modality=o['source_modality'],original_content=o['content'],verbatim=o.get('verbatim_if_available',''),
                    evidence_ids=o['evidence_ids'],support_intervals=o['support_intervals'],review_layers=review_layers),
                verification=dict(verification,uncertainty=uncertainty,disposition=disposition,excluded_details=exclusions,
                    entity_policy=entities.get(key),original_review_stage=phase))
            output.append(row);allrows.append(row);counts['records']+=1
            counts['record_bodies_changed']+=current is not None and current!=o['content']
            counts['excluded_records']+=current is None
        output.sort(key=lambda r:(min((s['start_sec'] for s in r['source']['support_intervals']),default=0),r['id']))
        data=dict(video_id=vid,duration_sec=video['duration_sec'],video_path=video['path'],records=output,**structure)
        save(OUT/'videos'/(vid+'.json'),data)
        videos.append(dict(video_id=vid,path='videos/'+vid+'.json',duration_sec=video['duration_sec'],
            records=len(output),persons=len(structure['persons']),scenes=len(structure['scenes']),relations=len(structure['relations'])))
    save(OUT/'records.json',allrows);save(OUT/'index.json',dict(version=1,operation='wording_and_metadata_separation',videos=videos))
    save(OUT/'changes.json',changes)
    save(OUT/'source_hashes.json',SOURCES)
    counts['records_with_formatting_change']=len({(c['video'],c['record_id']) for c in changes if 'kind' in c})
    summary=dict(videos=len(videos),**counts,**{k+'_entries':v for k,v in structure_counts.items()},
        source_and_verification_on_every_record=True,model_calls=0,originals_overwritten=False,
        raw_model_responses_changed=False,new_semantic_verification=False,
        existing_exclusions_preserved=True)
    save(OUT/'summary.json',summary)
    print(json.dumps(summary,ensure_ascii=False,indent=2))

if __name__=='__main__':main()
