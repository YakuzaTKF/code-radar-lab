"""Read original Actions records and pinned input/workflow bytes. Never run code."""
import datetime as dt
import hashlib

from radar import SourceError
from library_trials import validate_trial


def verify_trial(client, consumer, trial):
    trial = validate_trial(trial, consumer)
    result = {'run_url': trial['run_url'], 'status': 'unverified', 'execution_verified': False,
              'tokens_verified': False, 'causal_benefit_verified': False}
    proof = trial.get('verification')
    if not proof:
        return {**result, 'reason': 'missing_execution_binding'}
    identity = trial['run_url'].rsplit('/', 1)[1]
    prefix = '/repos/' + consumer
    try:
        run = client.get(prefix + '/actions/runs/' + identity)
        if (run.get('repository', {}).get('full_name', '').lower() != consumer.lower() or
                run.get('head_repository', {}).get('full_name', '').lower() != consumer.lower() or
                run.get('head_sha') != proof['execution_commit'] or
                run.get('run_attempt') != proof['run_attempt'] or run.get('status') != 'completed' or
                run.get('path', '').split('@')[0] != proof['checks_path']):
            return {**result, 'reason': 'run_identity_or_revision_mismatch'}
        jobs = client.get(prefix + '/actions/runs/' + identity + '/attempts/' + str(proof['run_attempt']) + '/jobs',
                          {'per_page': 100})
        if jobs.get('total_count') != len(jobs.get('jobs', [])):
            return {**result, 'reason': 'job_evidence_incomplete'}
        matches = [job for job in jobs['jobs'] if job.get('name') == proof['job_name']]
        if len(matches) != 1 or matches[0].get('head_sha') != proof['execution_commit']:
            return {**result, 'reason': 'test_job_mismatch'}
        job = matches[0]
        steps = [step for step in job.get('steps', []) if step.get('name') == proof['step_name']]
        if len(steps) != 1:
            return {**result, 'reason': 'test_step_missing_or_ambiguous'}
        step = steps[0]
        expected = 'success' if trial['passed'] else 'failure'
        if any(row.get('status') != 'completed' or row.get('conclusion') != expected for row in (run, job, step)):
            return {**result, 'reason': 'reported_test_outcome_mismatch'}
        # Both bytes and the actual workflow path are tied to the execution commit.
        checks = client.file(consumer, proof['checks_path'], proof['execution_commit'])
        inputs = client.file(consumer, proof['input_path'], proof['execution_commit'])
        if (hashlib.sha256(checks).hexdigest() != trial['checks_digest'] or
                hashlib.sha256(inputs).hexdigest() != trial['input_digest']):
            return {**result, 'reason': 'input_or_checks_digest_mismatch'}
        start = dt.datetime.fromisoformat(step['started_at'].replace('Z', '+00:00'))
        end = dt.datetime.fromisoformat(step['completed_at'].replace('Z', '+00:00'))
        if start.tzinfo is None or end.tzinfo is None or end < start:
            raise ValueError('Invalid execution timestamps')
        return {**result, 'status': 'verified', 'execution_verified': True,
                'reason': 'actions_job_step_and_pinned_bytes_match', 'passed': trial['passed'],
                'execution_commit': proof['execution_commit'], 'run_attempt': proof['run_attempt'],
                'checks_path': proof['checks_path'], 'input_path': proof['input_path'],
                'job_name': proof['job_name'], 'step_name': proof['step_name'],
                'step_elapsed_ms': int((end-start).total_seconds()*1000)}
    except (SourceError, ValueError, KeyError, TypeError, AttributeError):
        return {**result, 'reason': 'original_evidence_unavailable_or_invalid'}


def verify_feedback(client, index, feedback, limit=6):
    rows = []
    events = [e for e in feedback.get('events', []) if e.get('profile') == index['profile']
              and e.get('pillar') in index['pillars'] and 'trial' in e]
    for event in events[-limit:]:
        try:
            row = verify_trial(client, index['consumer_repository'], event['trial'])
            row.update(event_id=event['id'], pair_id=event['trial']['pair_id'],
                       arm=event['trial']['arm'], pillar=event['pillar'],
                       input_commit=event['trial']['input_commit'],
                       input_digest=event['trial']['input_digest'], checks_digest=event['trial']['checks_digest'])
        except (ValueError, TypeError, KeyError):
            row = {'status': 'unverified', 'reason': 'invalid_trial', 'execution_verified': False}
        rows.append(row)
    pairs = []
    groups = {}
    for row in rows:
        if row.get('execution_verified'):
            groups.setdefault((row['pillar'], row['pair_id']), []).append(row)
    for (pillar, identity), group in groups.items():
        a = [r for r in group if r['arm'] == 'baseline']
        b = [r for r in group if r['arm'] == 'assisted']
        if (len(a) == len(b) == 1 and a[0]['run_url'] != b[0]['run_url'] and
                all(a[0][k] == b[0][k] for k in ('input_commit', 'input_digest', 'checks_digest',
                                               'checks_path', 'input_path', 'job_name', 'step_name'))):
            pairs.append({'pair_id': identity, 'pillar': pillar,
                          'step_elapsed_delta_ms': b[0]['step_elapsed_ms']-a[0]['step_elapsed_ms'],
                          'regression': a[0]['passed'] and not b[0]['passed'],
                          'new_pass': not a[0]['passed'] and b[0]['passed']})
    return {'schema_version': 1, 'profile': index['profile'], 'trials': rows, 'pairs': pairs,
            'verified_pairs': len(pairs), 'deferred_events': max(0, len(events)-len(rows)),
            'status': 'verified_pairs_available' if pairs else 'no_verified_pairs',
            'tokens_verified': False, 'causal_benefit_verified': False}
