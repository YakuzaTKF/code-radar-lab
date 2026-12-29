import datetime as dt
import unittest

from context_pack import eligible
from discovery import MECHANISMS
import production


class FrontCoverageTests(unittest.TestCase):
    def test_playback_recovery_has_a_compatible_mechanism(self):
        terms = {'player', 'video', 'error', 'timeout', 'resume'}
        matches = [m for m in MECHANISMS.values() if len(terms.intersection(m['terms'])) >= 2]
        self.assertTrue(matches, 'A configured front must not be structurally unreachable')

    def test_modern_modules_can_be_collected_without_generated_bundles(self):
        self.assertTrue(eligible('src/search.mjs'))
        self.assertTrue(eligible('src/player.cjs'))
        self.assertFalse(eligible('dist/player.mjs'))
        self.assertFalse(eligible('src/player.min.js'))
        self.assertFalse(eligible('src/player.min.mjs'))
        self.assertFalse(eligible('src/player.min.cjs'))

    def test_empty_fronts_are_prioritized_without_fabricating_task_queries(self):
        now = dt.datetime(2026, 12, 29, tzinfo=dt.timezone.utc)
        profiles = [{'id': 'sample', 'pillars': [{'id': 'keyboard'}, {'id': 'search'}]}]
        index = {'profile': 'sample', 'cards': [
            {'pillars': ['search'], 'observed_at': now.isoformat()}]}
        self.assertEqual(production.uncovered_scopes({'sample': index}, profiles, now), {('sample', 'keyboard')})
        index['cards'][0]['observed_at'] = (now-dt.timedelta(days=31)).isoformat()
        self.assertEqual(len(production.uncovered_scopes({'sample': index}, profiles, now)), 2)
        index['profile'] = 'other'
        self.assertFalse(production.uncovered_scopes({'sample': index}, profiles, now))

    def test_accessible_search_and_playback_have_specific_evidence_anchors(self):
        for name in ('media-playback', 'accessible-navigation', 'client-search'):
            self.assertTrue(MECHANISMS[name]['evidence_terms'])
            self.assertTrue(MECHANISMS[name]['required_terms'])


if __name__ == '__main__':
    unittest.main()
