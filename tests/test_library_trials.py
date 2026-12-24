import copy
import unittest
from test_library import index,NOW
from research_library import feedback_event
from library_trials import paired_trials


class TrialTests(unittest.TestCase):
    def event(self,arm='baseline',run=1):
        event={'id':'task-1','profile':'one','pillar':'resume','card_id':'a'*20,'source_commit':'a'*40,
            'consultation_id':'a'*24,'observed_at':NOW.isoformat(),'outcome':'inconclusive',
            'evidence':['https://github.com/sample/consumer/issues/1']}
        event['trial']={'pair_id':'task-a','arm':arm,'input_commit':'a'*40,'input_digest':'a'*64,
            'checks_digest':'b'*64,'passed':True,'elapsed_ms':100,'tokens':None,
            'run_url':f'https://github.com/sample/consumer/actions/runs/{run}'}
        return event

    def test_feedback_preserves_validated_trial_without_certification(self):
        e=feedback_event(index(),self.event())
        self.assertEqual(e['trial']['arm'],'baseline');self.assertFalse(e['benefit_verified'])

    def test_pair_requires_same_input_base_checks_and_distinct_runs(self):
        a=self.event();b=self.event('assisted',2)
        out=paired_trials(index(),{'events':[a,b]});self.assertEqual(out['pair_count'],1)
        self.assertFalse(out['causal_benefit_verified'])
        for field,value in [('input_commit','c'*40),('checks_digest','c'*64),('input_digest','c'*64),('run_url',a['trial']['run_url'])]:
            bad=copy.deepcopy(b);bad['trial'][field]=value
            self.assertEqual(paired_trials(index(),{'events':[a,bad]})['pair_count'],0)

    def test_missing_arm_duplicate_arm_or_other_pillar_do_not_form_a_pair(self):
        a=self.event();b=self.event('assisted',2)
        self.assertEqual(paired_trials(index(),{'events':[a]})['pair_count'],0)
        self.assertEqual(paired_trials(index(),{'events':[a,a,b]})['pair_count'],0)
        b['pillar']='cache'
        self.assertEqual(paired_trials(index(),{'events':[a,b]})['pair_count'],0)

    def test_invalid_metrics_or_other_repository_are_rejected(self):
        for changes in [{'elapsed_ms':-1},{'elapsed_ms':float('nan')},{'passed':1},{'tokens':-1},
                        {'run_url':'https://github.com/other/product/actions/runs/1'}]:
            e=self.event();e['trial'].update(changes)
            with self.assertRaises((ValueError,TypeError)):feedback_event(index(),e)

    def test_no_measurements_is_not_zero_cost_or_zero_benefit(self):
        out=paired_trials(index(),{})
        self.assertEqual(out['status'],'no_real_paired_task_measurements')
        self.assertFalse(out['product_benefit_verified'])


if __name__=='__main__':unittest.main()
