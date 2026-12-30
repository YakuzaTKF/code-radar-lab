"""Task-specific retrieval and paired-outcome measurements; no source execution."""
import argparse
import json
import math
import statistics
import time
import datetime as dt
from pathlib import Path
from research_library import retrieve, digest, HEX, utc
from semantic_filter import POLICY


def evaluate(index,cases,encoder=None,now=None):
    if not isinstance(cases,list) or not 1<=len(cases)<=500:raise ValueError('Invalid evaluation cases')
    now=now or dt.datetime.now(dt.timezone.utc)
    current={c['id']:c for c in index['cards']}
    ids=[c.get('id') for c in cases]
    if any(not isinstance(identity,str) or not identity for identity in ids) or len(set(ids))!=len(ids):
        raise ValueError('Evaluation case IDs must be unique')
    rows=[]
    for case in cases:
        if not isinstance(case.get('expected_ids'),list) or len(set(case['expected_ids']))!=len(case['expected_ids']):
            raise ValueError('Expected references must be a unique list')
        expected=set(case['expected_ids'])
        labels=case.get('expected_commits',{})
        if not isinstance(labels,dict) or not set(labels)<=expected or not all(HEX.fullmatch(v) for v in labels.values()):
            raise ValueError('Invalid evaluation source revisions')
        reasons=[]
        if not expected <= set(current):reasons.append('expected_reference_missing')
        if any(current.get(identity,{}).get('commit')!=commit for identity,commit in labels.items()):
            reasons.append('expected_source_revision_changed')
        present=[current[i] for i in expected if i in current]
        if any(c.get('policy')!=POLICY or c.get('status')!='screened_hypothesis' for c in present):
            reasons.append('expected_reference_policy_ineligible')
        if any(case['request'].get('pillar') not in c['pillars'] for c in present):
            reasons.append('expected_reference_outside_pillar')
        if any(not 0 <= (now-utc(c['observed_at'])).total_seconds() <= 30*86400 for c in present):
            reasons.append('expected_reference_not_fresh')
        stale=bool(reasons)
        started=time.perf_counter();result=retrieve(index,case['request'],encoder,now=now)
        elapsed=(time.perf_counter()-started)*1000
        found=[c['id'] for c in result['items']]
        hit=len(expected & set(found))
        ranks=[i for i,identity in enumerate(found,1) if identity in expected]
        dcg=sum(1/math.log2(rank+1) for rank in ranks)
        ideal=sum(1/math.log2(rank+1) for rank in range(1,min(len(expected),case['request'].get('limit',5))+1))
        rows.append({'id':case['id'],'expected':len(expected),'returned':len(found),'hits':hit,
            'recall_at_k':hit/len(expected) if expected and not stale else None,
            'precision_at_k':hit/len(found) if found and not stale else None,
            'label_revision_mismatch':stale,
            'noncomparable_reasons':reasons,
            'reciprocal_rank':1/min(ranks) if ranks and not stale else (0 if expected and not stale else None),
            'ndcg_at_k':dcg/ideal if ideal and not stale else None,
            'false_acceptance':bool(found) if not expected else None,
            'tags':case.get('tags',[]),
            'correct_abstention':not found if not expected else None,
            'mode':result['retrieval_mode'],'latency_ms':round(elapsed,3),'context_chars':result['chars']})
    positives=[r for r in rows if r['expected'] and not r['label_revision_mismatch']]
    latencies=sorted(r['latency_ms'] for r in rows)
    negatives=[r for r in rows if not r['expected']]
    comparable=[r for r in rows if not r['label_revision_mismatch']]
    return {'schema_version':1,'cases':rows,'case_count':len(rows),
        'observed_at':now.isoformat(),
        'evaluation_status':'complete_for_supplied_labels' if len(comparable)==len(rows)
            else 'partially_comparable' if comparable else 'no_comparable_cases',
        'comparable_case_count':len(comparable),'comparable_positive_cases':len(positives),
        'noncomparable_case_count':len(rows)-len(comparable),
        'comparable_case_fraction':len(comparable)/len(rows),
        'corpus_digest':digest(index),'label_revision_mismatch_cases':sum(r['label_revision_mismatch'] for r in rows),
        'mrr_at_k':sum(r['reciprocal_rank'] for r in positives)/len(positives) if positives else None,
        'ndcg_at_k':sum(r['ndcg_at_k'] for r in positives)/len(positives) if positives else None,
        'false_acceptance_rate':sum(r['false_acceptance'] for r in negatives)/len(negatives) if negatives else None,
        'p50_latency_ms':statistics.median(latencies),
        'p95_latency_ms':latencies[math.ceil(.95*len(latencies))-1],
        'mean_recall_at_k':sum(r['recall_at_k'] for r in positives)/len(positives) if positives else None,
        'correct_abstentions':sum(r['correct_abstention'] is True for r in rows),
        'mean_latency_ms':round(sum(r['latency_ms'] for r in rows)/len(rows),3),
        'max_context_chars':max(r['context_chars'] for r in rows),
        'meaning':'Agreement with provided labels, not population precision or product benefit.',
        'production_quality_verified':False}


def paired_outcomes(records):
    if not isinstance(records,list) or not 1<=len(records)<=100:raise ValueError('Invalid paired outcomes')
    rows=[]
    for r in records:
        if not r.get('task_id') or not r.get('input_digest') or not r.get('baseline_evidence') or not r.get('assisted_evidence'):
            raise ValueError('Paired outcomes require matching task and evidence')
        values=[r.get(k) for k in ('baseline_ms','assisted_ms','baseline_tokens','assisted_tokens')]
        if any(type(v) is not int or v<0 or v>10**12 for v in values):raise ValueError('Invalid paired metrics')
        if type(r.get('baseline_passed')) is not bool or type(r.get('assisted_passed')) is not bool:
            raise ValueError('Paired outcomes require test outcomes')
        rows.append({'task_id':r['task_id'],'latency_delta_ms':r['assisted_ms']-r['baseline_ms'],
            'token_delta':r['assisted_tokens']-r['baseline_tokens'],
            'regression':r['baseline_passed'] and not r['assisted_passed'],
            'new_pass':not r['baseline_passed'] and r['assisted_passed']})
    return {'pairs':rows,'pair_count':len(rows),'regressions':sum(r['regression'] for r in rows),
        'method':'descriptive_comparison_of_supplied_traces_not_independent_execution',
        'causal_benefit_verified':False}


def main():
    p=argparse.ArgumentParser();p.add_argument('--index',required=True);p.add_argument('--cases',required=True)
    a=p.parse_args()
    print(json.dumps(evaluate(json.loads(Path(a.index).read_text()),json.loads(Path(a.cases).read_text()))))


if __name__=='__main__':main()

