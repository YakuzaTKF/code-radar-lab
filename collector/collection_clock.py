"""Bounded cadence handoff. No private storage, external credentials or source execution."""
import datetime as dt
import json
import os
from pathlib import Path
import time
import urllib.error
import urllib.request

from discovery import stamp
from radar import GitHub, NoRedirect, SourceError

REPOSITORY='YakuzaTKF/code-radar-lab'
CLOCK='collection-clock.yml'
COLLECTOR='harvest.yml'
ACTIVE={'queued','in_progress','waiting','pending','requested'}


def validate_config(config):
    if (config.get('schema_version')!=1 or type(config.get('enabled')) is not bool
            or config.get('interval_seconds')!=900 or type(config.get('api_budget')) is not int
            or not 100<=config['api_budget']<=1000):
        raise ValueError('Invalid cadence configuration')
    return config


def next_attempt(runs, now):
    """A manual, native cron or clock-triggered attempt shares the same interval."""
    rows=[r for r in runs if r.get('head_branch')=='main']
    ages=[now-stamp(r['created_at']).timestamp() for r in rows]
    if any(age < -300 for age in ages):raise ValueError('Future workflow timestamp')
    age=min(ages,default=900)
    if age<900:return max(1,900-age)
    if any(r.get('status') in ACTIVE for r in rows):return 120
    return 0


class ClockAPI(GitHub):
    def dispatch(self,workflow,inputs=None):
        if workflow not in {CLOCK,COLLECTOR}:raise ValueError('Unapproved workflow')
        url='https://api.github.com/repos/'+REPOSITORY+'/actions/workflows/'+workflow+'/dispatches'
        request=urllib.request.Request(url,data=json.dumps({'ref':'main','inputs':inputs or {}}).encode(),
            headers={'Authorization':'Bearer '+self.token,'Accept':'application/vnd.github+json',
                     'X-GitHub-Api-Version':'2022-11-28','Content-Type':'application/json',
                     'User-Agent':'code-radar-cadence'},method='POST')
        # Never retry a mutation whose outcome may be unknown.
        try:
            with urllib.request.build_opener(NoRedirect).open(request,timeout=30) as response:
                if response.status not in (200,201,204):raise SourceError('Dispatch not confirmed')
        except (urllib.error.URLError,TimeoutError):
            raise SourceError('Dispatch failed or outcome unknown') from None

    def quota(self,now,wait,deadline):
        while True:
            core=self.get('/rate_limit').get('resources',{}).get('core',{})
            if core.get('remaining',0)>=12:return
            delay=core.get('reset',0)-now()+3
            if not 0<delay<=3660 or now()+delay>=deadline:raise SourceError('Cadence quota unavailable')
            bounded_wait(delay,now,wait,deadline)


def bounded_wait(delay,now,wait,deadline):
    target=now()+delay
    if target>=deadline:raise SourceError('Cadence lease exhausted')
    while now()<target:wait(min(60,target-now()))


def cycle(api,config,now=time.time,wait=time.sleep):
    validate_config(config)
    if not config['enabled']:return {'clock':'disabled','successor_requested':False}
    deadline=now()+75*60
    api.quota(now,wait,deadline)
    # One running and one pending clock are enforced by the workflow concurrency group.
    # Arm the next bounded lease before waiting, so a later crash does not lose handoff.
    api.dispatch(CLOCK)
    while now()<deadline:
        api.quota(now,wait,deadline)
        runs=api.get('/repos/'+REPOSITORY+'/actions/workflows/'+COLLECTOR+'/runs',{'per_page':20}).get('workflow_runs',[])
        delay=next_attempt(runs,now())
        if delay:
            bounded_wait(delay,now,wait,deadline)
            continue
        api.dispatch(COLLECTOR,{'require_storage':'true','api_budget':str(config['api_budget'])})
        return {'clock':'handoff_requested','successor_requested':True,'collection_requested':True}
    raise SourceError('Cadence lease exhausted')


def main():
    try:
        if (os.environ.get('GITHUB_REPOSITORY')!=REPOSITORY
                or os.environ.get('GITHUB_REF')!='refs/heads/main'):
            raise ValueError('Cadence requires the approved repository and main')
        config=validate_config(json.loads(Path('config/collection-clock.json').read_text()))
        print(json.dumps(cycle(ClockAPI(os.environ['GH_TOKEN']),config)))
        return 0
    except (SourceError,ValueError,KeyError,OSError,TypeError):
        print(json.dumps({'clock':'failed','detail':'bounded_cadence_or_dispatch_failure','private_details_logged':False}))
        return 1


if __name__=='__main__':raise SystemExit(main())
