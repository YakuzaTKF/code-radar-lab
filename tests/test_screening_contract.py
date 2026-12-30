"""A screening decision requires a complete, numerically valid encoder batch."""
import copy
import json
import os
import unittest
from unittest.mock import patch

from semantic_filter import filter_or_quarantine, screen
from test_semantic import fixture


def multiple_pillars():
    card, snapshot, profile = fixture()
    profile['pillars'].append({'id':'delivery','goal':'Resume queued delivery reliably.',
                               'acceptance':'Persist completion before sending another job.'})
    card['project_pillars'].append('delivery')
    return {'project': {'ideas': [card], 'shortlist': [card]}}, [snapshot], [profile]


class ScreeningContractTests(unittest.TestCase):
    def check_quarantine(self, model):
        results, snapshots, profiles = multiple_pillars()
        original = copy.deepcopy((results, snapshots, profiles))
        with patch.dict(os.environ, {'SEMANTIC_MODEL_DIR': 'fixture'}), patch('semantic_filter.LocalEncoder', return_value=model):
            filtered, report = filter_or_quarantine(results, snapshots, profiles)
        self.assertEqual(report['status'], 'unavailable')
        self.assertEqual(report['accepted'], 0)
        self.assertFalse(filtered['project']['ideas'])
        self.assertFalse(filtered['project']['shortlist'])
        self.assertFalse(report['private_details_logged'])
        self.assertEqual((results, snapshots, profiles), original)
        return report

    def test_missing_or_extra_vectors_cannot_shift_goals_into_mechanism_role(self):
        for delta in (-2, -1, 1):
            class Partial:
                def encode(self, texts):
                    return [[1., 0.] for _ in range(len(texts)+delta)]
            with self.subTest(delta=delta):
                self.check_quarantine(Partial())

    def test_extra_vector_cannot_override_a_negative_mechanism_match(self):
        class Extra:
            def encode(self, texts):
                values = [[1., 0.] for _ in texts]
                values[-1] = [0., 1.]
                return values+[[1., 0.]]
        self.check_quarantine(Extra())

    def test_every_vector_must_be_checked_even_an_unzipped_second_goal(self):
        for bad in ([0., 0.], [float('nan'), 1.], [float('inf'), 1.], [1.],
                    [1e308, 1e308], [1e-300, 1e-300]):
            class Corrupt:
                def encode(self, texts):
                    values = [[1., 0.] for _ in texts]
                    values[-2] = bad
                    return values
            with self.subTest(vector=repr(bad)):
                self.check_quarantine(Corrupt())

    def test_full_valid_batch_preserves_all_qualified_pillars(self):
        results, snapshots, profiles = multiple_pillars()
        class Complete:
            def encode(self, texts):
                return [[1., 0.] for _ in texts]
        filtered, report = screen(results, snapshots, profiles, Complete())
        self.assertEqual(report['status'], 'available')
        self.assertEqual(report['accepted'], 1)
        self.assertEqual(filtered['project']['ideas'][0]['project_pillars'], ['resume', 'delivery'])

    def test_model_failure_does_not_expose_raw_exception(self):
        class Failed:
            def encode(self, texts):
                raise RuntimeError('PRIVATE_QUERY_OR_TOKEN')
        report = self.check_quarantine(Failed())
        self.assertNotIn('PRIVATE_QUERY_OR_TOKEN', json.dumps(report))


if __name__ == '__main__':
    unittest.main()
