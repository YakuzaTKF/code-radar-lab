import contextlib
import datetime as dt
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from collection_guard import admission, main, observe_runs
from collection_clock import REPOSITORY
from radar import SourceError

NOW = dt.datetime(2026, 12, 29, 12, tzinfo=dt.timezone.utc).timestamp()


def row(run_id, age=0, status='completed', branch='main', conclusion='success'):
    return {'id': run_id, 'created_at': dt.datetime.fromtimestamp(NOW-age, dt.timezone.utc).isoformat(),
            'head_branch': branch, 'status': status, 'conclusion': conclusion}


class AdmissionTests(unittest.TestCase):
    def test_overlapping_triggers_have_one_admitted_collection_per_interval(self):
        first = row(1, 10, 'in_progress'); second = row(2, 0, 'queued')
        self.assertTrue(admission([second, first], 1, NOW)['collect'])
        first.update(status='completed')
        second.update(status='in_progress')
        result = admission([second, first], 2, NOW)
        self.assertFalse(result['collect'])
        self.assertEqual(result['retry_after_seconds'], 890)
        self.assertTrue(admission([second, first], 2, NOW+900)['collect'])

    def test_delayed_old_queue_does_not_repeat_a_newer_completed_collection(self):
        self.assertFalse(admission([row(2, 30), row(1, 2000, 'in_progress')], 1, NOW)['collect'])

    def test_queued_successor_does_not_starve_the_running_owner(self):
        self.assertTrue(admission([row(3, -1, 'queued'), row(2, 0, 'in_progress'), row(1, 901)], 2, NOW)['collect'])

    def test_other_branches_and_own_rerun_do_not_suppress_due_work(self):
        self.assertTrue(admission([row(1, 0, 'in_progress'), row(2, 1, branch='other')], 1, NOW)['collect'])
        self.assertTrue(admission([row(1, 20000, 'in_progress')], 1, NOW)['collect'])

    def test_failure_and_cancellation_do_not_create_a_retry_storm(self):
        for conclusion in ('failure', 'cancelled', 'timed_out'):
            self.assertFalse(admission([row(2, 0, 'in_progress'), row(1, 60, conclusion=conclusion)], 2, NOW)['collect'])

    def test_another_running_collection_is_not_duplicated(self):
        result = admission([row(2, 0, 'in_progress'), row(1, 1800, 'in_progress')], 2, NOW)
        self.assertEqual(result, {'collect': False, 'reason': 'another_collection_active'})

    def test_missing_owner_wrong_branch_malformed_and_future_fail_closed(self):
        for rows, run_id in [([], 1), ([row(1, status='queued')], 1),
                ([row(1, status='in_progress', branch='other')], 1),
                ([row(1, status='in_progress')]*2, 1),
                ([row(1, status='in_progress')], 'unknown'),
                ([row(1, -900, 'in_progress')], 1), (None, 1)]:
            with self.assertRaises((ValueError, TypeError)):
                admission(rows, run_id, NOW)

    def test_a_successful_noop_does_not_extend_the_collection_window(self):
        rows=[row(3, 0, 'in_progress'), {**row(2, 10), 'admission_skipped':True}, row(1, 1800)]
        self.assertTrue(admission(rows,3,NOW)['collect'])

    def test_only_confirmed_guarded_skip_is_excluded_without_reading_logs(self):
        class API:
            def get(self,path,params):
                if path.endswith('/runs'):return {'workflow_runs':[row(3,0,'in_progress'),row(2,10),row(1,1800)]}
                self.path=path
                return {'total_count':1,'jobs':[{'steps':[
                    {'name':'Admit collection within the shared interval','conclusion':'success'},
                    {'name':'Discover public sources and save privately when configured','conclusion':'skipped'}]}]}
        api=API();rows=observe_runs(api,3,NOW)
        self.assertTrue(rows[1]['admission_skipped'])
        self.assertTrue(admission(rows,3,NOW)['collect'])
        self.assertTrue(api.path.endswith('/actions/runs/2/jobs'))
        class Partial(API):
            def get(self,path,params):
                return super().get(path,params) if path.endswith('/runs') else {'jobs':[], 'total_count':1}
        with self.assertRaises(ValueError):observe_runs(Partial(),3,NOW)

    def test_api_failure_has_no_admission_output_or_raw_error(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder)/'output'; output.write_text('')
            env = {'GITHUB_REPOSITORY': REPOSITORY, 'GITHUB_REF': 'refs/heads/main',
                   'GITHUB_RUN_ID': '42', 'GITHUB_OUTPUT': str(output), 'GH_TOKEN': 'fixture-token'}
            with patch.dict(os.environ, env), patch('collection_guard.ClockAPI') as api, contextlib.redirect_stdout(io.StringIO()) as log:
                api.return_value.get.side_effect = SourceError('PRIVATE_DETAILS')
                self.assertEqual(main(), 1)
            self.assertEqual(output.read_text(), '')
            self.assertNotIn('PRIVATE_DETAILS', log.getvalue())
            self.assertFalse(json.loads(log.getvalue())['collect'])


if __name__ == '__main__':
    unittest.main()
