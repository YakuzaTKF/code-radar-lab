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
    def test_stale_missing_disabled_and_future_do_not_claim_health(self):
        for age in (5401,-60):self.assertFalse(report(dict.fromkeys(WORKFLOWS,'active'),runs(age),NOW)['healthy'])
        self.assertFalse(report(dict.fromkeys(WORKFLOWS,'disabled_inactivity'),runs(),NOW)['healthy'])
        self.assertFalse(report(dict.fromkeys(WORKFLOWS,'active'),dict.fromkeys(WORKFLOWS,[]),NOW)['healthy'])
    def test_other_branches_never_prove_main_health(self):
        data=runs()
        for rows in data.values():rows[0]['head_branch']='other'
        self.assertFalse(report(dict.fromkeys(WORKFLOWS,'active'),data,NOW)['healthy'])
    def test_same_day_does_not_create_dummy_commits(self):
        class Fake:
            def request(self,path,data=None):
                self.calls=getattr(self,'calls',0)+1
                return {'content':base64.b64encode(json.dumps({'date':'2026-12-26','healthy':True}).encode()).decode()}
        api=Fake();self.assertEqual(publish(api,NOW),{'updated':False,'healthy':True});self.assertEqual(api.calls,1)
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
