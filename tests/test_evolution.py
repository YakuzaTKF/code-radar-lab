import copy
import unittest
from evolution import evolve, gap_weight


class EvolutionTests(unittest.TestCase):
    def coverage(self,count=0):
        return {p:{'pillars':[{'id':'same-front','sources_routed':1,'screened_ideas':count if p=='one' else 0}]}
                for p in ['one','two']}

    def test_same_collection_never_advances_twice(self):
        first=evolve('1',self.coverage(),{})['data/research-evolution.json']
        snapshot=copy.deepcopy(first)
        self.assertEqual(evolve('1',self.coverage(),{},first),{})
        self.assertEqual(snapshot,first)

    def test_three_failed_rounds_change_strategy_but_never_change_code_or_thresholds(self):
        state={}
        for i in range(3):state=evolve(str(i),self.coverage(),{},state)['data/research-evolution.json']
        self.assertEqual(state['stagnant_fronts'],2)
        outputs=evolve('4',self.coverage(1),{},state)
        self.assertEqual(outputs['data/profiles/one/research-evolution.json']['actions'][0]['gap_streak'],0)
        self.assertEqual(outputs['data/profiles/two/research-evolution.json']['actions'][0]['action'],'change_evidence_strategy')
        self.assertFalse(state['automatic_code_changes']);self.assertFalse(state['automatic_threshold_changes'])

    def test_history_and_priority_are_bounded_and_profiles_do_not_mix(self):
        state={}
        for i in range(50):state=evolve(str(i),self.coverage(),{},state)['data/research-evolution.json']
        self.assertEqual(len(state['history']),32)
        self.assertEqual(gap_weight(state,'two','same-front'),5)
        self.assertEqual(gap_weight(state,'absent','same-front'),0)
        with self.assertRaises(ValueError):evolve('50',{'../escape':{'pillars':[]}}, {})

    def test_coverage_delta_is_not_causal_benefit(self):
        state=evolve('1',self.coverage(),{'pillars_with_screened_ideas':0})['data/research-evolution.json']
        state=evolve('2',self.coverage(1),{'pillars_with_screened_ideas':1},state)['data/research-evolution.json']
        self.assertEqual(state['coverage_delta'],1)
        self.assertFalse(state['effect_causally_verified'])
