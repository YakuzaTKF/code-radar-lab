import datetime as dt
import unittest
from collection_clock import cycle,next_attempt,ClockAPI,validate_config,CLOCK,COLLECTOR
from monitoring import assess_health
from radar import SourceError

NOW=dt.datetime(2026,12,24,14,tzinfo=dt.timezone.utc).timestamp()
CONFIG={'schema_version':1,'enabled':True,'interval_seconds':900,'api_budget':225}


class Timer:
    def __init__(self):self.value=NOW;self.waits=[]
    def now(self):return self.value
    def wait(self,seconds):self.waits.append(seconds);self.value+=seconds


class API:
    def __init__(self,rows):self.rows=rows;self.dispatches=[]
    def quota(self,*args):pass
    def get(self,path,params):return {'workflow_runs':self.rows() if callable(self.rows) else self.rows}
    def dispatch(self,workflow,inputs=None):self.dispatches.append((workflow,inputs))


def run(age,status='completed',event='workflow_dispatch'):
    return {'head_branch':'main','created_at':dt.datetime.fromtimestamp(NOW-age,dt.timezone.utc).isoformat(),
            'status':status,'event':event,'conclusion':'success'}


class CadenceTests(unittest.TestCase):
    def test_handoff_is_armed_before_due_collection_without_private_credentials(self):
        timer=Timer();api=API([run(2000)])
        result=cycle(api,CONFIG,timer.now,timer.wait)
        self.assertEqual(api.dispatches,[(CLOCK,None),(COLLECTOR,{'require_storage':'true','api_budget':'225'})])
        self.assertTrue(result['successor_requested']);self.assertTrue(result['collection_requested'])

    def test_recent_manual_or_scheduled_collection_waits_for_the_same_interval(self):
        for event in ['workflow_dispatch','schedule']:
            timer=Timer();api=API([run(120,event=event)])
            cycle(api,CONFIG,timer.now,timer.wait)
            self.assertEqual(timer.value,NOW+780);self.assertLessEqual(max(timer.waits),60)
            self.assertEqual(len(api.dispatches),2)

    def test_active_collection_prevents_another_dispatch(self):
        timer=Timer();api=API(lambda:[run(1000,'in_progress' if timer.value<NOW+120 else 'completed')])
        cycle(api,CONFIG,timer.now,timer.wait)
        self.assertEqual(timer.value,NOW+120);self.assertEqual(len(api.dispatches),2)

    def test_disabled_clock_does_not_arm_successor(self):
        api=API([]);timer=Timer()
        self.assertEqual(cycle(api,{**CONFIG,'enabled':False},timer.now,timer.wait)['clock'],'disabled')
        self.assertFalse(api.dispatches)

    def test_uncertain_mutation_is_never_retried(self):
        class Uncertain(API):
            def dispatch(self,workflow,inputs=None):
                super().dispatch(workflow,inputs);raise SourceError('unknown')
        api=Uncertain([]);timer=Timer()
        with self.assertRaises(SourceError):cycle(api,CONFIG,timer.now,timer.wait)
        self.assertEqual(api.dispatches,[(CLOCK,None)])

    def test_wrong_workflow_future_timestamp_and_unbounded_config_are_rejected(self):
        with self.assertRaises(ValueError):ClockAPI('test').dispatch('foreign.yml')
        with self.assertRaises(ValueError):next_attempt([run(-900)],NOW)
        with self.assertRaises(ValueError):validate_config({**CONFIG,'interval_seconds':0})
        with self.assertRaises(ValueError):validate_config({**CONFIG,'api_budget':1001})

    def test_exhausted_quota_waits_for_reset_instead_of_dispatch_storm(self):
        timer=Timer()
        class Quota(ClockAPI):
            def get(self,*args):return {'resources':{'core':{'remaining':0 if timer.value<NOW+1800 else 20,'reset':NOW+1800}}}
        Quota('test').quota(timer.now,timer.wait,NOW+4500)
        self.assertEqual(timer.value,NOW+1803);self.assertLessEqual(max(timer.waits),60)

    def test_inline_saved_run_can_supersede_an_older_failure_only_for_itself(self):
        now=dt.datetime.fromtimestamp(NOW,dt.timezone.utc)
        active={**run(60,'in_progress'),'id':42}
        failed={**run(1000),'id':41,'conclusion':'failure'}
        heartbeat={'observed_at':now.isoformat(),'status':'saved','run_id':'42'}
        metrics={'last_run':now.isoformat()}
        result=assess_health(heartbeat,metrics,True,[active,failed],now,self_check_run_id='42')
        self.assertNotIn('latest_collection_failed',result['alerts'])
        for current in (None,'99'):
            result=assess_health(heartbeat,metrics,True,[active,failed],now,self_check_run_id=current)
            self.assertIn('latest_collection_failed',result['alerts'])
        heartbeat['status']='failed'
        result=assess_health(heartbeat,metrics,True,[active,failed],now,self_check_run_id='42')
        self.assertIn('collector_reported_failure',result['alerts'])
        self.assertIn('latest_collection_failed',result['alerts'])

    def test_live_clock_is_distinguished_from_failed_native_cron(self):
        now=dt.datetime.fromtimestamp(NOW,dt.timezone.utc)
        heartbeat={'observed_at':now.isoformat(),'status':'saved'}
        result=assess_health(heartbeat,{'last_run':now.isoformat()},True,[run(7200,event='schedule')],
            now,True,[run(120,'in_progress')])
        self.assertNotIn('collector_schedule_stale',result['alerts'])
        self.assertIn('collector_schedule_stale',result['warnings']);self.assertTrue(result['cadence_clock_active'])
        heartbeat['observed_at']=dt.datetime.fromtimestamp(NOW-1900,dt.timezone.utc).isoformat()
        self.assertIn('collector_cadence_stale',assess_health(heartbeat,{},True,[],now,True,[run(120,'in_progress')])['alerts'])


if __name__=='__main__':unittest.main()
