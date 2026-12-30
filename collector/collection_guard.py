"""Admission check inside the collector's existing serialized workflow group."""
import datetime as dt
import json
import os
from pathlib import Path

from collection_clock import ClockAPI, COLLECTOR, REPOSITORY, validate_config
from discovery import stamp
from radar import SourceError


def admission(runs, run_id, now):
    """Queued successors do not block the owner; completed duplicates share 15m."""
    if not isinstance(runs, list) or not str(run_id).isdigit():
        raise ValueError('Invalid collection admission input')
    current = [r for r in runs if str(r.get('id')) == str(run_id)]
    if (len(current) != 1 or current[0].get('head_branch') != 'main'
            or current[0].get('status') != 'in_progress'):
        raise ValueError('Current collection not confirmed')
    rows = [r for r in runs if r.get('head_branch') == 'main']
    ages = [(r, now-stamp(r['created_at']).timestamp()) for r in rows]
    if any(age < -300 for _, age in ages):
        raise ValueError('Future workflow timestamp')
    others = [(r, age) for r, age in ages if str(r.get('id')) != str(run_id)]
    if any(r.get('status') == 'in_progress' for r, _ in others):
        return {'collect': False, 'reason': 'another_collection_active'}
    completed = [age for r, age in others if r.get('status') == 'completed' and not r.get('admission_skipped')]
    age = min(completed, default=900)
    if age < 900:
        return {'collect': False, 'reason': 'shared_interval_not_due',
                'retry_after_seconds': max(1, int(900-age+0.999))}
    return {'collect': True, 'reason': 'due'}


def observe_runs(api, run_id, now):
    rows = api.get('/repos/'+REPOSITORY+'/actions/workflows/'+COLLECTOR+'/runs',
                   {'per_page': 100}).get('workflow_runs')
    if not isinstance(rows, list):
        raise ValueError('Collection history unavailable')
    # A successful no-op must not reset the window forever. Read step metadata
    # only for recent completed candidates; no log bodies or private data.
    for row in rows:
        if (row.get('head_branch') != 'main' or str(row.get('id')) == str(run_id)
                or row.get('status') != 'completed'
                or not 0 <= now-stamp(row['created_at']).timestamp() < 900):
            continue
        if type(row.get('id')) is not int:
            raise ValueError('Invalid workflow identity')
        result = api.get('/repos/'+REPOSITORY+'/actions/runs/'+str(row['id'])+'/jobs',
                         {'per_page': 100})
        jobs = result.get('jobs')
        if not isinstance(jobs, list) or result.get('total_count') != len(jobs):
            raise ValueError('Incomplete collection job history')
        steps = [step for job in jobs for step in job.get('steps', [])]
        guarded = any(s.get('name') == 'Admit collection within the shared interval'
                      and s.get('conclusion') == 'success' for s in steps)
        skipped = [s.get('conclusion') == 'skipped' for s in steps
                   if s.get('name') == 'Discover public sources and save privately when configured']
        row['admission_skipped'] = bool(guarded and skipped and all(skipped))
    return rows


def main():
    try:
        if (os.environ.get('GITHUB_REPOSITORY') != REPOSITORY
                or os.environ.get('GITHUB_REF') != 'refs/heads/main'):
            raise ValueError('Approved repository and main required')
        config = validate_config(json.loads(Path('config/collection-clock.json').read_text()))
        if not config['enabled']:
            result = {'collect': False, 'reason': 'collection_paused'}
        else:
            now = dt.datetime.now(dt.timezone.utc).timestamp()
            rows = observe_runs(ClockAPI(os.environ['GH_TOKEN']), os.environ['GITHUB_RUN_ID'], now)
            result = admission(rows, os.environ['GITHUB_RUN_ID'], now)
        with open(os.environ['GITHUB_OUTPUT'], 'a') as output:
            output.write('collect='+str(result['collect']).lower()+'\n')
        print(json.dumps(result))
        if summary := os.environ.get('GITHUB_STEP_SUMMARY'):
            Path(summary).write_text('Collection admission (shared 15-minute interval):\n\n```json\n'
                                     +json.dumps(result, sort_keys=True)+'\n```\n')
        return 0
    except (SourceError, ValueError, KeyError, OSError, TypeError, AttributeError):
        print(json.dumps({'collect': False, 'reason': 'admission_not_confirmed',
                          'private_details_logged': False}))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
