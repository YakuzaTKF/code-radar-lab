import base64
import datetime as dt
import json
import unittest
from automation_health import report,publish,WORKFLOWS,PATH
NOW=dt.datetime(2026,12,26,12,tzinfo=dt.timezone.utc)
def runs(age=60):
    return {n:[{'id':1,'head_branch':'main','created_at':(NOW-dt.timedelta(seconds=age)).isoformat(),'conclusion':'success'}] for n in WORKFLOWS}
class HealthTests(unittest.TestCase):
    def test_current_receipt_is_healthy_without_private_fields(self):
        value=report(dict.fromkeys(WORKFLOWS,'active'),runs(),NOW)
        self.assertTrue(value['healthy'])
        self.assertNotIn('vault',json.dumps(value));self.assertNotIn('token',json.dumps(value))
    def test_recent_failure_cannot_be_hidden_by_an_older_success_or_pending_retry(self):
        data=runs()
        data['harvest.yml'] = [
            {'id':3,'head_branch':'main','created_at':NOW.isoformat(),'status':'queued','conclusion':None},
            {'id':2,'head_branch':'main','created_at':(NOW-dt.timedelta(seconds=10)).isoformat(),'conclusion':'failure'},
            *data['harvest.yml']]
        value=report(dict.fromkeys(WORKFLOWS,'active'),data,NOW)
        self.assertFalse(value['healthy'])
        self.assertTrue(value['workflows']['harvest.yml']['recent_success'])
        self.assertTrue(value['workflows']['harvest.yml']['latest_terminal_failed'])
        data['harvest.yml'][0].update(status='completed',conclusion='success')
        self.assertTrue(report(dict.fromkeys(WORKFLOWS,'active'),data,NOW)['healthy'])

    def test_expected_cancelled_clock_successor_does_not_erase_a_real_success(self):
        data=runs()
        data['collection-clock.yml'].insert(0,{'id':2,'head_branch':'main',
            'created_at':NOW.isoformat(),'conclusion':'cancelled'})
        self.assertTrue(report(dict.fromkeys(WORKFLOWS,'active'),data,NOW)['healthy'])

    def test_same_day_new_failure_refreshes_the_receipt(self):
        class Fake:
            def __init__(self):self.writes=[]
            def request(self,path,data=None,method=None):
                if data is not None:self.writes.append((path,data));return None
                if '/contents/' in path:return {'sha':'exact','content':base64.b64encode(json.dumps(report(dict.fromkeys(WORKFLOWS,'active'),runs(),NOW)).encode()).decode()}
                if '/runs?' in path:
                    rows=runs()[WORKFLOWS[0]]
                    if 'harvest.yml' in path:rows=[{'id':2,'head_branch':'main','created_at':NOW.isoformat(),'conclusion':'failure'},*rows]
                    return {'workflow_runs':rows}
                return {'state':'active'}
        api=Fake();result=publish(api,NOW)
        self.assertFalse(result['healthy']);self.assertEqual(len(api.writes),1)
        self.assertEqual(api.writes[0][1]['sha'],'exact')

    def test_stale_missing_disabled_and_future_do_not_claim_health(self):
        for age in (5401,-60):self.assertFalse(report(dict.fromkeys(WORKFLOWS,'active'),runs(age),NOW)['healthy'])
        self.assertFalse(report(dict.fromkeys(WORKFLOWS,'disabled_inactivity'),runs(),NOW)['healthy'])
        self.assertFalse(report(dict.fromkeys(WORKFLOWS,'active'),dict.fromkeys(WORKFLOWS,[]),NOW)['healthy'])
    def test_other_branches_never_prove_main_health(self):
        data=runs()
        for rows in data.values():rows[0]['head_branch']='other'
        self.assertFalse(report(dict.fromkeys(WORKFLOWS,'active'),data,NOW)['healthy'])
    def test_same_day_checks_health_without_dummy_commits(self):
        class Fake:
            def request(self,path,data=None,method=None):
                if data is not None:raise AssertionError('no write or dispatch needed')
                if '/contents/' in path:return {'content':base64.b64encode(json.dumps(report(dict.fromkeys(WORKFLOWS,'active'),runs(),NOW)).encode()).decode()}
                if '/runs?' in path:return {'workflow_runs':runs()[WORKFLOWS[0]]}
                return {'state':'active'}
        self.assertEqual(publish(Fake(),NOW),{'updated':False,'healthy':True,'recovery_requests':[]})
    def test_inactivity_can_be_reenabled_but_deliberate_pause_is_respected(self):
        class Fake:
            def __init__(self,state):self.state=state;self.writes=[]
            def request(self,path,data=None,method=None):
                if data is not None:
                    self.writes.append(path)
                    if path.endswith('/enable'):self.state='active'
                    return None
                if '/contents/' in path:return {'sha':'exact','content':base64.b64encode(json.dumps(report(dict.fromkeys(WORKFLOWS,self.state),runs(),NOW)).encode()).decode()}
                if '/runs?' in path:return {'workflow_runs':runs()[WORKFLOWS[0]]}
                return {'state':self.state}
        api=Fake('disabled_inactivity');publish(api,NOW);self.assertEqual(len(api.writes),4)
        for state in ['disabled_manually','disabled_fork','disabled_by_policy']:
            api=Fake(state);publish(api,NOW);self.assertEqual(api.writes,[])
    def test_lost_clock_is_rescued_once_and_never_retried_on_unknown_result(self):
        class Fake:
            calls=0
            def request(self,path,data=None,method=None):
                if data is not None:
                    self.calls+=1;assert path.endswith('collection-clock.yml/dispatches') and method=='POST';raise TimeoutError('unknown')
                if '/contents/' in path:return {'content':base64.b64encode(b'{"date":"2026-12-26"}').decode()}
                if '/runs?' in path:return {'workflow_runs':[]}
                return {'state':'active' if 'collection-clock' in path else 'disabled_manually'}
        api=Fake()
        with self.assertRaises(TimeoutError):publish(api,NOW)
        self.assertEqual(api.calls,1)
    def test_missing_watchdog_is_rescued_without_restarting_active_collection(self):
        class Fake:
            calls=[]
            def request(self,path,data=None,method=None):
                if data is not None:
                    if path.endswith('monitor.yml/dispatches'):self.calls.append(path);raise TimeoutError('unknown')
                    raise AssertionError(path)
                if '/contents/' in path:return {'sha':'exact','content':base64.b64encode(b'{"date":"2026-12-25"}').decode()}
                if 'monitor.yml/runs?' in path:return {'workflow_runs':[]}
                if '/runs?' in path:return {'workflow_runs':[{**runs()[WORKFLOWS[0]][0],'status':'in_progress'}]}
                return {'state':'active'}
        api=Fake()
        with self.assertRaises(TimeoutError):publish(api,NOW)
        self.assertEqual(len(api.calls),1)
    def test_write_uses_exact_file_sha_and_never_retries_unknown_outcome(self):
        class Fake:
            writes=0
            def request(self,path,data=None):
                if data is not None:
                    self.writes+=1
                    self.assertion=data['sha']=='exact' and path=='/contents/'+PATH and data['branch']=='main'
                    raise TimeoutError('unknown')
                if '/contents/' in path:return {'sha':'exact','content':base64.b64encode(b'{"date":"2026-12-25"}').decode()}
                if '/runs?' in path:return {'workflow_runs':runs()[WORKFLOWS[0]]}
                return {'state':'active'}
        api=Fake()
        with self.assertRaises(TimeoutError):publish(api,NOW)
        self.assertTrue(api.assertion);self.assertEqual(api.writes,1)

