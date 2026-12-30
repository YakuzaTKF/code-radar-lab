"""Frozen task-grounded evaluations. Missing labels and missing trials stay explicit."""
import argparse
import copy
import json
import math
import statistics
from pathlib import Path

from library_eval import evaluate
from library_maturity import task_questions
from research_library import digest, validate_index


def freeze(index, questions, split='development'):
    validate_index(index, index['profile'])
    if split not in ('development', 'reserved') or not isinstance(questions, list) or not 1 <= len(questions) <= 30:
        raise ValueError('Invalid pilot scope')
    # Validate ownership and task links through the existing task contract.
    task_questions(index, {'profile': index['profile'], 'questions': questions})
    document = {'schema_version': 1, 'profile': index['profile'], 'split': split,
                'corpus_digest': digest(index), 'questions': copy.deepcopy(questions),
                'label_status': 'unlabeled', 'label_origin': None,
                'reserved_means_blind': False,
                'note': 'Task-linked questions, not independently reviewed labels or causal trials.'}
    document['manifest_digest'] = digest(document)
    return document


def validate_manifest(document, index):
    body = {k: v for k, v in document.items() if k != 'manifest_digest'}
    if (document.get('schema_version') != 1 or document.get('profile') != index['profile']
            or digest(body) != document.get('manifest_digest') or document.get('corpus_digest') != digest(index)):
        raise ValueError('Frozen manifest or corpus changed')
    rows = document.get('questions')
    if not isinstance(rows, list) or not 1 <= len(rows) <= 30 or len({r['id'] for r in rows}) != len(rows):
        raise ValueError('Invalid frozen questions')
    # task_questions also rejects URLs belonging to a different consumer.
    task_questions(index, {'profile': index['profile'], 'questions': rows})
    return rows


def run(index, manifest, encoder=None, now=None, labels=None):
    rows = validate_manifest(manifest, index)
    observations = task_questions(index, {'profile': index['profile'], 'questions': rows}, encoder, now)
    result = {'schema_version': 1, 'profile': index['profile'], 'split': manifest['split'],
              'manifest_digest': manifest['manifest_digest'], 'corpus_digest': digest(index),
              'observations': observations, 'labeled_evaluation': None,
              'status': 'observed_without_independent_labels', 'paired_task_benefit': None,
              'generation_mode': 'retrieval_only', 'causal_benefit_verified': False}
    if labels is not None:
        if (labels.get('manifest_digest') != manifest['manifest_digest'] or
                labels.get('label_origin') not in ('agent_source_review', 'independent_review') or
                not isinstance(labels.get('cases'), list) or len(labels['cases']) != len(rows)):
            raise ValueError('Invalid bound labels')
        by_id = {c['id']: c for c in labels['cases']}
        if len(by_id) != len(rows) or set(by_id) != {q['id'] for q in rows}:
            raise ValueError('Label coverage mismatch')
        cards = {c['id']: c for c in index['cards']}
        cases = []
        for row in rows:
            label = by_id[row['id']]
            expected = label.get('expected_ids')
            if not isinstance(expected, list) or len(set(expected)) != len(expected) or not set(expected) <= set(cards):
                raise ValueError('Unknown expected references')
            if not isinstance(label.get('rationale'), str) or not 10 <= len(label['rationale']) <= 1000:
                raise ValueError('Source review rationale required')
            cases.append({'id': row['id'], 'request': row['request'], 'expected_ids': expected,
                          'expected_commits': {i: cards[i]['commit'] for i in expected}})
        result['labeled_evaluation'] = evaluate(index, cases, encoder, now)
        result['labels_digest'] = digest(labels)
        result['status'] = 'labeled_measurements_available'
        result['label_origin'] = labels['label_origin']
        result['labels_are_independently_verified'] = False
    return result


def compare(baseline, candidate):
    if (baseline['manifest_digest'] != candidate['manifest_digest'] or baseline['corpus_digest'] != candidate['corpus_digest']):
        raise ValueError('Comparison requires identical frozen tasks and corpus')
    a, b = baseline.get('labeled_evaluation'), candidate.get('labeled_evaluation')
    latency = {}
    for name, report in [('baseline', baseline), ('candidate', candidate)]:
        values = sorted(r['latency_ms'] for r in report['observations']['cases'])
        latency[name] = {'p50_ms': statistics.median(values), 'p95_ms': values[math.ceil(.95*len(values))-1]}
    if not a or not b:
        return {'status': 'unlabeled_observation_comparison', 'latency': latency,
                'retrieval_quality': None, 'promotion_approved': False, 'causal_benefit_verified': False}
    if (not baseline.get('labels_digest') or baseline.get('labels_digest')!=candidate.get('labels_digest')):
        raise ValueError('Comparison requires identical bound labels')
    cohort=lambda report:{r['id'] for r in report['cases'] if not r['label_revision_mismatch']}
    if cohort(a)!=cohort(b):
        raise ValueError('Comparison requires identical comparable cases')
    metrics = ('mean_recall_at_k', 'mrr_at_k', 'ndcg_at_k', 'false_acceptance_rate', 'p95_latency_ms')
    return {'status': 'descriptive_comparison', 'deltas': {k: b[k]-a[k] if a[k] is not None and b[k] is not None else None for k in metrics},
            'promotion_approved': False, 'causal_benefit_verified': False}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['freeze', 'run', 'compare'])
    parser.add_argument('--index')
    parser.add_argument('--input', required=True)
    parser.add_argument('--other')
    parser.add_argument('--labels')
    parser.add_argument('--split', choices=['development', 'reserved'], default='development')
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    def read(path):
        raw = Path(path).read_bytes()
        if len(raw) > 2_000_000:
            raise ValueError('Input too large')
        return json.loads(raw)
    value = read(args.input)
    if args.action == 'compare':
        result = compare(value, read(args.other))
    else:
        index = read(args.index)
        result = freeze(index, value['questions'], args.split) if args.action == 'freeze' else run(
            index, value, labels=read(args.labels) if args.labels else None)
    destination = Path(args.output)
    # Never overwrite a frozen experiment or previous result accidentally.
    with destination.open('x') as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
        stream.write('\n')


if __name__ == '__main__':
    main()

