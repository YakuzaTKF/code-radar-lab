import copy
import datetime as dt
import unittest
from unittest.mock import patch

import harvest as h
from radar import validate
from research import agenda_summary, rank_key, term_matches
from test_harvest import FakeAPI, PROFILE

NOW = dt.datetime(2026, 12, 22, tzinfo=dt.timezone.utc)
PILLAR = {'id': 'durable-work', 'keywords': ['terminal', 'agent', 'queue'],
          'goal': 'Resume local work', 'acceptance': 'Restart must not duplicate delivery'}
STRICT = {**PROFILE, 'domain_keywords': ['agent'], 'pillars': [PILLAR], 'require_ci_success': True,
          'bottlenecks': [{'url': 'https://github.com/sample/consumer/issues/1', 'state': 'open',
                           'priority': 0, 'pillar_ids': ['durable-work'],
                           'observed_at': NOW.isoformat()}]}


def source():
    api = FakeAPI()
    snap, _ = h.analyze(api, 'sample/source', {})
    return snap


class ResearchTests(unittest.TestCase):
    def test_pillar_evidence_stops_at_eight_paths_and_skips_unmatched_pillars(self):
        import research
        snap = source()
        snap['entries'] = [{'path': f'src/agent_queue_{i}.py', 'mode': '100644'}
                           for i in range(10000)]
        missing = {**PILLAR, 'id': 'unmatched', 'keywords': ['absent', 'unknown']}
        profile = {**STRICT, 'pillars': [PILLAR, missing]}
        with patch.object(research, 'term_matches', wraps=research.term_matches) as match:
            result = self.record(profile, snap)
        self.assertEqual([p['id'] for p in result['matched_pillars']], ['durable-work'])
        self.assertEqual(result['matched_pillars'][0]['suggested_paths'],
                         [f'src/agent_queue_{i}.py' for i in range(8)])
        self.assertLess(match.call_count, 50)

    def test_word_boundaries_do_not_confuse_forms_with_media_formats(self):
        self.assertFalse(term_matches('form', 'video format conversion'))
        self.assertFalse(term_matches('rust', 'trusted service'))
        self.assertTrue(term_matches('agent', 'persistent agents'))
        self.assertTrue(term_matches('queue', 'src/TaskQueue.ts'))

    def test_implementation_tree_cannot_invent_source_domain(self):
        snap = source()
        snap['metadata']['description'] = 'video codec format converter'
        snap['metadata']['topics'] = ['multimedia']
        snap['entries'].append({'path': 'tests/form/agent_queue.py', 'mode': '100644'})
        r = self.record(snapshot=snap)
        self.assertFalse(r['domain_match'])

    def record(self, profile=STRICT, snapshot=None):
        snap = snapshot or source()
        with patch('research.dt.datetime', wraps=dt.datetime) as clock:
            clock.now.return_value = NOW
            return h.record(snap, profile)

    def test_problem_priority_is_separate_from_relevance_and_not_approval(self):
        r = self.record()
        self.assertEqual(r['research_priority'], 4)
        self.assertEqual(r['matched_pillars'][0]['id'], 'durable-work')
        self.assertFalse(r['matched_pillars'][0]['content_verified'])
        self.assertFalse(r['integration_approved'])
        self.assertTrue(r['bottleneck_links'][0]['live_state_recheck_required'])

    def test_domain_guard_rejects_unrelated_queue_even_with_a_pillar_hit(self):
        snap = source()
        snap['metadata']['description'] = 'terminal queue for restaurant orders'
        snap['metadata']['topics'] = []
        p = {**STRICT, 'seeds': []}
        self.assertEqual(h.route([snap], [p])['generic'], [])

    def test_metadata_hype_without_implementation_path_is_not_a_match(self):
        snap = source()
        snap['entries'] = [{'path': 'README.md', 'mode': '100644'}, {'path': 'LICENSE', 'mode': '100644'}]
        self.assertEqual(self.record(snapshot=snap)['matched_pillars'], [])

    def test_stale_closed_and_future_issues_cannot_inflate_priority(self):
        for change in ({'state': 'closed'}, {'observed_at': (NOW-dt.timedelta(days=8)).isoformat()},
                       {'observed_at': (NOW+dt.timedelta(days=1)).isoformat()}):
            p = copy.deepcopy(STRICT)
            p['bottlenecks'][0].update(change)
            self.assertEqual(self.record(p)['research_priority'], 0)
        p['bottlenecks'][0]['observed_at'] = (NOW-dt.timedelta(days=8)).isoformat()
        self.assertTrue(self.record(p)['agenda_refresh_required'])

    def test_unknown_pending_or_paginated_ci_stays_in_review(self):
        for checks in ({'available': False}, {'success': 1, 'pending': 1}, {'success': 1, 'limited': True}):
            snap = source()
            snap['ci_evidence'] = checks
            self.assertEqual(self.record(snapshot=snap)['status'], 'review')

    def test_source_rule_can_only_restrict_never_whitelist_license(self):
        p = {**STRICT, 'source_rules': {'sample/source': {'mode': 'reference_only', 'reason': 'Restricted terms'}}}
        r = self.record(p)
        self.assertEqual(r['adoption_state'], 'reference_only')
        self.assertEqual(r['status'], 'review')
        with self.assertRaises(ValueError):
            validate({'profiles': [{**p, 'source_rules': {'sample/source': {'mode': 'approved'}}}]})

    def test_invalid_threshold_duplicate_pillar_and_unknown_issue_pillar_rejected(self):
        for change in ({'pillars': [PILLAR, PILLAR]},
                       {'pillars': [{**PILLAR, 'min_matches': 0}]},
                       {'bottlenecks': [{**STRICT['bottlenecks'][0], 'pillar_ids': ['missing']}]},
                       {'require_ci_success': 'false'}):
            with self.assertRaises(ValueError):
                validate({'profiles': [{**STRICT, **change}]})

    def test_private_seed_is_discovered_but_private_query_never_sent(self):
        api = FakeAPI()
        private = {**STRICT, 'id': 'private-profile', 'seeds': ['sample/private-interest'],
                   'queries': ['never-send-private-query']}
        with patch.object(api, 'get', wraps=api.get) as get:
            report, _, snaps = h.harvest(api, {'profiles': [PROFILE]}, pack_limit=0, routing_profiles=[private])
        self.assertIn('sample/private-interest', [s['source'] for s in snaps])
        self.assertNotIn('never-send-private-query', repr(get.call_args_list))
        self.assertNotIn('private-profile', report['channels'])

    def test_quality_precedes_urgency_then_problem_priority_breaks_tie(self):
        current = self.record()
        low = {**current, 'research_priority': 0}
        rejected = {**current, 'status': 'review', 'research_priority': 4}
        self.assertEqual(sorted([rejected, low, current], key=rank_key), [current, low, rejected])

    def test_readme_only_or_symlink_cannot_supply_pillar_path(self):
        snap = source()
        snap['entries'] = [{'path': 'agent/terminal.py', 'mode': '120000'}]
        self.assertFalse(self.record(snapshot=snap)['matched_pillars'])

    def test_missing_sources_do_not_hide_expired_agenda(self):
        p = copy.deepcopy(STRICT)
        p['bottlenecks'][0]['observed_at'] = (NOW-dt.timedelta(days=8)).isoformat()
        result = agenda_summary([p], {'generic': []}, now=NOW)['generic']
        self.assertTrue(result['agenda_refresh_required'])
        self.assertEqual(result['pillars_without_source'], ['durable-work'])
        self.assertFalse(result['product_improvement_verified'])


if __name__ == '__main__':
    unittest.main()

