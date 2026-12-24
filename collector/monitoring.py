"""Independent watchdog. Public output contains aggregate status codes only."""
import datetime as dt
import json
import os
import sys

from discovery import stamp
from knowledge_store import KnowledgeStore
from radar import GitHub, SourceError, REPO
from vault_store import Vault
from evolution import evolve
from trial_verifier import verify_feedback
from harvest import BudgetGitHub
from dashboard import summarize


def assess_health(heartbeat, metrics, knowledge_ok, runs, now=None, require_schedule=False, clock_runs=None, self_check_run_id=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    alerts = []
    def age(value):
        try:
            return (now-stamp(value)).total_seconds()
        except (ValueError, AttributeError, TypeError):
            return float('inf')
    attempt_age = age((heartbeat or {}).get('observed_at'))
    saved_age = age((metrics or {}).get('last_run'))
    if attempt_age > 90*60 or attempt_age < -300:
        alerts.append('collector_heartbeat_stale')
    if heartbeat and heartbeat.get('status') == 'running' and attempt_age > 30*60:
        alerts.append('collector_stuck_or_interrupted')
    if heartbeat and heartbeat.get('status') == 'failed':
        alerts.append('collector_reported_failure')
    if heartbeat and heartbeat.get('recovery_performed'):
        alerts.append('knowledge_recovered_requires_review')
    if saved_age > 3*3600 and (heartbeat or {}).get('status') != 'waiting_for_quota':
        alerts.append('private_acervo_stale')
    if not knowledge_ok:
        alerts.append('knowledge_integrity_or_recovery_failure')
    scheduled=[r for r in runs if r.get('event')=='schedule']
    scheduled_ages=[age(r.get('created_at')) for r in scheduled]
    schedule_age=min(scheduled_ages,default=float('inf'))
    clock_active=any(r.get('head_branch')=='main' and r.get('status')=='in_progress'
                     and 0<=age(r.get('created_at'))<=80*60 for r in (clock_runs or []))
    warnings=[]
    if require_schedule:
        schedule_alert=('collector_schedule_not_observed' if not scheduled else
                        'collector_schedule_stale' if schedule_age>45*60 or schedule_age < -300 else None)
        if schedule_alert:
            if clock_active and 0<=attempt_age<=30*60:warnings.append(schedule_alert)
            else:alerts.append(schedule_alert)
        if clock_active and attempt_age>30*60:alerts.append('collector_cadence_stale')
    completed = [r for r in runs if r.get('status') == 'completed' and r.get('conclusion') != 'cancelled']
    # An inline check runs before its workflow is marked completed. Only its
    # own matching saved heartbeat may supersede an older failed workflow.
    self_saved = bool(self_check_run_id and (heartbeat or {}).get('status') == 'saved'
        and str((heartbeat or {}).get('run_id')) == str(self_check_run_id)
        and runs and str(runs[0].get('id')) == str(self_check_run_id)
        and runs[0].get('head_branch') == 'main' and runs[0].get('status') == 'in_progress')
    if completed and completed[0].get('conclusion') != 'success' and not self_saved:
        alerts.append('latest_collection_failed')
    days = sorted((metrics or {}).get('days', {}).items())
    if len(days) >= 2:
        today, yesterday = days[-1][1], days[-2][1]
        if today.get('runs', 0) >= 8 and yesterday.get('new_context_packs', 0) and not today.get('new_context_packs', 0):
            alerts.append('discovery_yield_dropped')
    return {'schema_version': 1, 'observed_at': now.isoformat(), 'status': 'alert' if alerts else 'ok',
        'alerts': sorted(set(alerts)), 'collector_attempt_age_seconds': max(0, attempt_age) if attempt_age != float('inf') else None,
        'last_private_save_age_seconds': max(0, saved_age) if saved_age != float('inf') else None,
        'latest_scheduled_attempt_age_seconds':max(0,schedule_age) if schedule_age!=float('inf') else None,
        'schedule_observation_required':require_schedule,
        'warnings':warnings,'cadence_clock_active':clock_active,
        'semantic_quality_verified': False}


def main():
    try:
        vault = Vault(os.environ['VAULT_REPOSITORY'], os.environ['VAULT_TOKEN'])
        repo = os.environ['GITHUB_REPOSITORY']
        if not REPO.fullmatch(repo):
            raise SourceError('Invalid collector repository')
        runs = GitHub(os.environ.get('GH_TOKEN', '')).get('/repos/' + repo + '/actions/workflows/harvest.yml/runs',
                                                       {'per_page': 100}).get('workflow_runs', [])
        clock_runs = GitHub(os.environ.get('GH_TOKEN', '')).get('/repos/' + repo + '/actions/workflows/collection-clock.yml/runs',
                                                       {'per_page': 10}).get('workflow_runs', [])
        knowledge_ok = False
        store = KnowledgeStore(vault)
        try:
            state, pointer, head, degraded = store.load()
            # Rehearse reading and validating recovery data without modifying it.
            if pointer and not degraded:
                store.snapshot(pointer.get('approved') or pointer.get('previous') or pointer['active'], head)
                store.drill(pointer['active'])
                knowledge_ok = True
        except (SourceError, ValueError, TypeError, KeyError):
            pass
        result = assess_health(vault.read('data/collector-heartbeat.json', {}),
            vault.read('data/collection-metrics.json', {}), knowledge_ok, runs,require_schedule=True,clock_runs=clock_runs,
            self_check_run_id=os.environ.get('GITHUB_RUN_ID'))
        semantic = vault.read('data/semantic-review.json', {})
        if semantic.get('status') != 'available':
            result['alerts'].append('semantic_filter_unavailable')
            result['status'] = 'alert'
        result['semantic_accepted'] = semantic.get('accepted', 0)
        result['semantic_quarantined'] = len(semantic.get('quarantined', []))
        if knowledge_ok and pointer.get('learning_paused'):
            result['alerts'].append('knowledge_learning_paused_after_recovery')
            result['status'] = 'alert'
        result['restore_drill'] = 'passed' if knowledge_ok else 'failed_or_uninitialized'
        head = vault.revision()
        heartbeat = vault.read('data/collector-heartbeat.json', {}, ref=head)
        outputs = {}
        if knowledge_ok and heartbeat.get('status') == 'saved' and not result['alerts']:
            outputs = evolve(heartbeat['run_id'],
                vault.read('data/research-coverage.json', {}, ref=head),
                vault.read('data/research-measurements.json', {}, ref=head),
                vault.read('data/research-evolution.json', {}, ref=head))
        result['evolution_advanced'] = bool(outputs)
        profiles = (vault.read('profiles.json', {}, ref=head) or {}).get('profiles', [])
        verification_client = BudgetGitHub(os.environ.get('TRIAL_READ_TOKEN') or os.environ.get('GH_TOKEN', ''), limit=24)
        verified_count = 0
        for profile in profiles[:20]:
            prefix = 'data/profiles/' + profile['id'] + '/'
            index = vault.read(prefix+'library-index.json', {}, ref=head)
            if not index:
                continue
            verified = verify_feedback(verification_client, index,
                vault.read(prefix+'library-feedback.json', {}, ref=head), limit=6)
            verified_count += verified['verified_pairs']
            outputs[prefix+'library-verified-trials.json'] = verified
            outputs[prefix+'operations-dashboard.json'] = summarize(index,
                vault.read(prefix+'library-health.json', {}, ref=head),
                vault.read(prefix+'library-task-evaluation.json', {}, ref=head), verified)
        result['verified_task_pairs'] = verified_count
        outputs['data/monitor-status.json'] = result
        # Keep the storage batch limit and serialize monitor output publication.
        if len(outputs) <= 35:
            vault.save(outputs, expected_head=head)
        else:
            from collection import save_outputs
            save_outputs(vault, outputs)
        # No private identities, source URLs, graph contents or exception messages.
        print(json.dumps({'monitor_status': result['status'], 'alert_count': len(result['alerts']),
                          'restore_drill': result['restore_drill']}))
        return int(bool(result['alerts']))
    except (SourceError, ValueError, KeyError, OSError, TypeError):
        print(json.dumps({'monitor_status': 'failed', 'private_details_logged': False}), file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
