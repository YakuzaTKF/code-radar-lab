"""Publish one daily, factual public-workflow receipt. Never access the private vault."""
import base64
import datetime as dt
import json
import os
import urllib.error
import urllib.request

REPO = 'YakuzaTKF/code-radar-lab'
PATH = 'data/automation-health.json'
WORKFLOWS = ('harvest.yml', 'monitor.yml', 'collection-clock.yml')

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

def report(states, runs, now):
    rows = {}
    for name in WORKFLOWS:
        candidates = [r for r in runs[name] if r.get('head_branch') == 'main']
        completed = [r for r in candidates if r.get('conclusion') == 'success']
        latest = max(candidates, key=lambda r:r['created_at'], default=None)
        success = max(completed, key=lambda r:r['created_at'], default=None)
        age = None if success is None else int((now-dt.datetime.fromisoformat(success['created_at'].replace('Z','+00:00'))).total_seconds())
        fresh = age is not None and 0 <= age <= 5400
        terminal = [r for r in candidates if r.get('conclusion') not in (None, 'cancelled', 'skipped')]
        last_terminal = max(terminal, key=lambda r:r['created_at'], default=None)
        latest_failed = bool(last_terminal and last_terminal.get('conclusion') != 'success')
        rows[name] = {'latest_terminal_failed': latest_failed, 'enabled' : states[name] == 'active', 'recent_success':fresh,
                      'last_attempt_id':latest.get('id') if latest else None,
                      'last_success_id':success.get('id') if success else None}
    return {'schema_version':1, 'date':now.date().isoformat(),
            'scope':'public_workflow_health_only', 'healthy':all(r['enabled'] and r['recent_success'] and not r['latest_terminal_failed'] for r in rows.values()),
            'workflows':rows}

class API:
    def __init__(self, token):
        self.token = token
    def request(self, path, data=None, method=None):
        payload = None if data is None else json.dumps(data).encode()
        req = urllib.request.Request('https://api.github.com/repos/'+REPO+path, data=payload,
             method=method or ('GET' if data is None else 'PUT'), headers={'Authorization':'Bearer '+self.token,
             'Accept':'application/vnd.github+json','Content-Type':'application/json','User-Agent':'kb-research-health',
             'X-GitHub-Api-Version':'2022-11-28'})
        with urllib.request.build_opener(NoRedirect).open(req, timeout=30) as response:
            return None if response.status == 204 else json.load(response)

def publish(api, now):
    try:
        current = api.request('/contents/'+PATH+'?ref=main')
    except urllib.error.HTTPError as error:
        if error.code != 404: raise
        current = None
    states, runs = {}, {}
    for name in WORKFLOWS:
        states[name] = api.request('/actions/workflows/'+name)['state']
        runs[name] = api.request('/actions/workflows/'+name+'/runs?branch=main&per_page=100')['workflow_runs']
    recovery=[]
    for name in WORKFLOWS:
        # Respect deliberate stops and policy disablement. Only undo platform inactivity.
        if states[name] == 'disabled_inactivity':
            api.request('/actions/workflows/'+name+'/enable', {}, method='PUT')
            states[name]=api.request('/actions/workflows/'+name)['state']
            recovery.append('inactivity_enable:'+name)
    active={'queued','in_progress','waiting','pending','requested'}
    monitor=runs['monitor.yml']
    monitor_latest=max((r for r in monitor if r.get('head_branch')=='main'),key=lambda r:r['created_at'],default=None)
    monitor_age=None if monitor_latest is None else (now-dt.datetime.fromisoformat(monitor_latest['created_at'].replace('Z','+00:00'))).total_seconds()
    monitor_busy=any(r.get('head_branch')=='main' and r.get('status') in active for r in monitor)
    if states['monitor.yml']=='active' and not monitor_busy and (monitor_age is None or monitor_age>=1800):
        api.request('/actions/workflows/monitor.yml/dispatches',{'ref':'main','inputs':{}},method='POST')
        recovery.append('watchdog_requested')
    clock=runs['collection-clock.yml']
    latest=max((r for r in clock if r.get('head_branch')=='main'),key=lambda r:r['created_at'],default=None)
    age=None if latest is None else (now-dt.datetime.fromisoformat(latest['created_at'].replace('Z','+00:00'))).total_seconds()
    busy=any(r.get('head_branch')=='main' and r.get('status') in active for rows in runs.values() for r in rows)
    if states['collection-clock.yml']=='active' and not busy and (age is None or age>=1800):
        api.request('/actions/workflows/collection-clock.yml/dispatches',{'ref':'main','inputs':{}},method='POST')
        recovery.append('clock_handoff_requested')
    receipt = report(states, runs, now)
    receipt['recovery_requests']=recovery
    if current:
        previous=json.loads(base64.b64decode(current['content']))
        flags=lambda value:{name:(row.get('enabled'),row.get('recent_success'),row.get('latest_terminal_failed',False)) for name,row in value.get('workflows',{}).items()}
        if previous.get('date')==now.date().isoformat() and previous.get('healthy')==receipt['healthy'] and flags(previous)==flags(receipt) and not recovery:
            return {'updated':False,'healthy':receipt['healthy'],'recovery_requests':recovery}

    content = (json.dumps(receipt,indent=2,sort_keys=True)+'\n').encode()
    update = {'branch':'main','message':'Record daily research automation health '+receipt['date'],
              'content':base64.b64encode(content).decode()}
    if current: update['sha'] = current['sha']
    # A compare-and-swap on the exact file. Never retry an uncertain mutation.
    api.request('/contents/'+PATH,update)
    return {'updated':True,'healthy':receipt['healthy']}

def main():
    if os.environ.get('GITHUB_REPOSITORY') != REPO or os.environ.get('GITHUB_REF') != 'refs/heads/main':
        raise ValueError('Approved repository and main required')
    result=publish(API(os.environ['GH_TOKEN']),dt.datetime.now(dt.timezone.utc))
    print(json.dumps(result))
    return 0 if result['healthy'] else 1

if __name__ == '__main__':
    try: raise SystemExit(main())
    except (OSError,ValueError,KeyError,TypeError):
        print('{"error":"automation_health_unavailable","raw_details_logged":false}')
        raise SystemExit(1)

