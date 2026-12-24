import datetime as dt
import unittest
from monitoring import assess_health

NOW=dt.datetime(2026,12,24,4,tzinfo=dt.timezone.utc)


class ScheduleHealthTests(unittest.TestCase):
    def health(self,runs,status='saved'):
        return assess_health({'observed_at':NOW.isoformat(),'status':status},
            {'last_run':NOW.isoformat()},True,runs,NOW,require_schedule=True)

    def test_manual_success_cannot_hide_stopped_scheduler(self):
        runs=[{'event':'workflow_dispatch','status':'completed','conclusion':'success','created_at':NOW.isoformat()},
              {'event':'schedule','created_at':(NOW-dt.timedelta(hours=2)).isoformat()}]
        self.assertIn('collector_schedule_stale',self.health(runs)['alerts'])
        self.assertIn('collector_schedule_stale',self.health(runs,'waiting_for_quota')['alerts'])

    def test_missing_or_future_schedule_is_explicit(self):
        self.assertIn('collector_schedule_not_observed',self.health([])['alerts'])
        future=[{'event':'schedule','created_at':(NOW+dt.timedelta(hours=2)).isoformat()}]
        self.assertIn('collector_schedule_stale',self.health(future)['alerts'])

    def test_recent_automatic_trigger_is_separate_from_completed_collection(self):
        result=self.health([{'event':'schedule','created_at':(NOW-dt.timedelta(minutes=20)).isoformat(),'status':'queued'}])
        self.assertEqual(result['alerts'],[])
        self.assertEqual(result['latest_scheduled_attempt_age_seconds'],1200)
        self.assertTrue(result['schedule_observation_required'])


if __name__=='__main__':unittest.main()
