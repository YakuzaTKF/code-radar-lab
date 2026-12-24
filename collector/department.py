"""Measured research operations and bounded per-front work, without adoption claims."""
from collections import Counter
import datetime as dt


def measurements(stats, coverage, ideas, review, comparisons, now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    def ratio(a, b):
        return round(a/b, 4) if b else None
    accepted = sum(len(v.get('ideas', [])) for v in ideas.values())
    rejected = len((review or {}).get('quarantined', []))
    all_cards = [(p,c) for p,v in ideas.items() for c in v.get('ideas', [])]
    source_counts = Counter(c['source'].lower() for _,c in all_cards)
    reasons = Counter(r for c in (review or {}).get('quarantined', [])
                      for r in c.get('semantic_review', {}).get('reasons', [c.get('reason', 'unknown')]))
    pillars = [p for v in coverage.values() for p in v['pillars']]
    result = {'schema_version': 1, 'observed_at': now.isoformat(),
        'scope': 'current_collection_not_unique_historical_totals',
        'screened_cards': accepted, 'quarantined_cards': rejected,
        'screening_acceptance_rate': ratio(accepted, accepted+rejected),
        'source_analysis_completion_rate': ratio(stats.get('analyzed',0), stats.get('discovered',0)),
        'new_contexts_per_100_core_requests': ratio(100*stats.get('new_context_packs',0), stats.get('core_api_requests',0)),
        'tree_reuse_rate': ratio(stats.get('unchanged_tree_reused',0), stats.get('analyzed',0)),
        'context_request_share': ratio(stats.get('context_core_requests',0), stats.get('core_api_requests',0)),
        'analysis_core_requests': stats.get('analysis_core_requests',0),
        'context_core_requests': stats.get('context_core_requests',0),
        'cache_tree_entries_evicted': stats.get('cache_tree_entries_evicted',0),
        'same_commit_context_reuses': stats.get('context_packs_same_commit_reused',0),
        'reinvestigation_sources_packed': stats.get('reinvestigation_sources_packed',0),
        'pillars_configured':len(pillars), 'pillars_with_sources':sum(p['sources_routed']>0 for p in pillars),
        'pillars_with_screened_ideas':sum(p['screened_ideas']>0 for p in pillars),
        'largest_source_share':ratio(max(source_counts.values(),default=0), accepted),
        'quarantine_reasons':dict(sorted(reasons.items())),
        'comparison_queue_size':len(comparisons.get('items',[])),
        'precision':None, 'recall':None, 'product_benefit':None,
        'quality_measurement_status':'independent_labeled_evaluation_required',
        'semantic_quality_verified':False, 'automatic_product_changes':False}
    files = {'data/research-measurements.json': result}
    for profile, value in coverage.items():
        tasks=[]
        for p in value['pillars']:
            kind = ('targeted_discovery' if not p['sources_routed'] else
                    'strengthen_evidence' if not p['screened_ideas'] else 'compare_current_implementation')
            tasks.append({'profile':profile, 'pillar':p['id'], 'kind':kind,
                'priority':0 if not p['sources_routed'] else 1 if not p['screened_ideas'] else 2,
                'evidence_path':'data/profiles/'+profile+'/pillars/'+p['id']+'.json',
                'source_count':p['sources_routed'], 'screened_count':p['screened_ideas'],
                'status':'pending', 'completion_requires_evidence':True,
                'source_execution_authorized':False, 'integration_approved':False})
        tasks.sort(key=lambda t:(t['priority'],t['pillar']))
        queue=[]
        samples=[('screened',c) for c in ideas.get(profile,{}).get('ideas',[])]
        samples += [('quarantined',c) for c in (review or {}).get('quarantined',[]) if c.get('profile')==profile]
        # Reserve cases from BOTH decisions and distinct mechanisms for review.
        for decision in ('screened','quarantined'):
            seen=set()
            for status,c in samples:
                if status!=decision or c.get('mechanism') in seen: continue
                seen.add(c.get('mechanism'))
                queue.append({'profile':profile,'id':c['id'],'commit':c.get('commit'),
                    'source':c.get('source'),'decision':decision,'source_paths':c.get('source_paths',[]),
                    'pillars':c.get('project_pillars',[]),'label':None,
                    'criterion':'Does the pinned implementation support this mechanism and this project need?',
                    'reviewer_must_read_code':True})
                if len(seen)>=5: break
        files['data/profiles/'+profile+'/research-next-actions.json']={
            'schema_version':1,'profile':profile,'observed_at':now.isoformat(),'tasks':tasks,
            'evaluation_sample':queue,'autonomy':'collection_screening_planning_only',
            'product_benefit_verified':False}
    return files
