import base64
import copy
import datetime as dt
import json
import unittest
import zlib
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import context_pack as cp
import harvest as h
from collection import bounded_cache
from production import (unanswered_scopes, priority_paths, reinvestigation_queue,
                        retry_lane, reinvestigation_paths, productivity, task_reference_paths)
from radar import BudgetExhausted, SourceError
from research_library import digest
from research_state import expand_contexts
from test_harvest import FakeAPI, PROFILE
from test_library import NOW, index, fixture


class BudgetFixture(h.BudgetGitHub):
    """Physical calls charged to the real budget; no network or external code."""
    def __init__(self, limit=225):
        super().__init__(limit=limit)
        self.fixture = FakeAPI()

    def public_repo(self, name):
        self.reserve('/repos/'+name)
        return self.fixture.public_repo(name)

    def get(self, path, params=None):
        self.reserve(path)
        return self.fixture.get(path, params)

    def file(self, name, path, commit):
        self.reserve('/repos/'+name+'/contents/'+path)
        return self.fixture.file(name, path, commit)


class ProductionTests(unittest.TestCase):
    def test_analysis_cannot_spend_reserved_context_under_concurrency(self):
        api = h.BudgetGitHub(limit=100)
        api.reserve_context_budget()
        api.phase = 'analysis'
        def attempt(_):
            try:
                api.reserve('/repos/sample/source')
                return True
            except BudgetExhausted:
                return False
        with ThreadPoolExecutor(max_workers=12) as pool:
            self.assertEqual(sum(pool.map(attempt, range(100))), 55)
        api.phase = 'context'
        for _ in range(45):
            api.reserve('/repos/sample/source/contents/file.py')
        with self.assertRaises(BudgetExhausted):
            api.reserve('/repos/sample/source')
        self.assertEqual(api.core_calls, 100)

    def test_reserved_budget_uses_available_quota_and_can_disable_without_packing(self):
        api = h.BudgetGitHub(limit=100)
        with patch.object(api, 'get', return_value={'resources': {'core': {'remaining': 20}, 'search': {'remaining': 3}}}):
            api.fit_available_quota()
        api.reserve_context_budget()
        self.assertEqual(api.context_reserve, 9)
        api.reserve_context_budget(enabled=False)
        self.assertEqual(api.context_reserve, 0)

    def test_backlog_produces_contexts_within_continuous_budget(self):
        profile = {**PROFILE, 'seeds': []}
        previous = {'sample/source-'+str(i): {'source': 'sample/source-'+str(i)} for i in range(60)}
        api = BudgetFixture()
        report, _, _ = h.harvest(api, {'profiles': [profile]}, previous, max_repos=60, pack_limit=60)
        stats = report['stats']
        self.assertLessEqual(api.core_calls, 225)
        self.assertGreaterEqual(stats['new_context_packs'], 24)
        self.assertGreater(stats['context_core_requests'], stats['context_reserved_requests']//2)
        self.assertEqual(stats['failures'], 0)
        self.assertGreater(stats['deferred_by_budget'], 0)

    def test_failed_pack_is_attempted_once_and_unused_reserve_is_reclaimed(self):
        previous = {'sample/source-'+str(i): {'source': 'sample/source-'+str(i)} for i in range(60)}
        api = BudgetFixture()
        with patch.object(h, 'pack', side_effect=SourceError('unavailable')) as packing:
            report, _, _ = h.harvest(api, {'profiles': [{**PROFILE, 'seeds': []}]}, previous,
                                     max_repos=60, pack_limit=60)
        names = [call.args[1] for call in packing.call_args_list]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(report['stats']['context_pack_failures'], len(names))
        self.assertGreater(report['stats']['context_reservation_reclaimed_requests'], 0)
        self.assertGreater(api.core_calls, 200)
        self.assertLessEqual(api.core_calls, 225)
        self.assertEqual(report['stats']['warnings'], len(names))

    def test_quota_cutoff_does_not_publish_source_with_missing_ci_observation(self):
        api = FakeAPI()
        original = api.get
        def get(path, params=None):
            if path.endswith('/check-runs'):
                raise BudgetExhausted('quota')
            return original(path, params)
        with patch.object(api, 'get', side_effect=get):
            report, _, snapshots = h.harvest(api, {'profiles': [PROFILE]}, pack_limit=0)
        self.assertFalse(snapshots)
        self.assertEqual(report['stats']['failures'], 0)
        self.assertEqual(report['stats']['deferred_by_budget'], 1)

    def test_compressed_context_roundtrip_and_reuse_after_persistence(self):
        api = FakeAPI()
        _, state, _ = h.harvest(api, {'profiles': [PROFILE]})
        cache = bounded_cache(state)
        self.assertIn('context_zlib_base64', cache['sample/source'])
        self.assertEqual(expand_contexts(cache)['sample/source']['context_pack'], state['sample/source']['context_pack'])
        trees = api.tree_requests
        with patch.object(api, 'file', wraps=api.file) as fetch:
            report, _, _ = h.harvest(api, {'profiles': [PROFILE]}, cache)
        fetch.assert_not_called()
        self.assertEqual(api.tree_requests, trees)
        self.assertEqual(report['stats']['context_packs_same_commit_reused'], 1)

    def test_compression_retains_more_evidence_without_raising_cache_limit(self):
        state = {'sample/source': {'source': 'sample/source', 'context_pack': {'files': [
            {'text': 'def checkpoint(queue): return queue.resume()\n'*600}]}}}
        cache = bounded_cache(state, max_bytes=1500)
        self.assertEqual(expand_contexts(cache)['sample/source']['context_pack'], state['sample/source']['context_pack'])
        self.assertLess(len(json.dumps(cache)), 1500)

    def test_corrupt_trailing_and_oversized_context_cache_rejected(self):
        raw = zlib.compress(b'{}')
        for encoded in ('bad!', base64.b64encode(raw[:-1]).decode(), base64.b64encode(raw+b'extra').decode()):
            with self.assertRaises(SourceError):
                expand_contexts({'sample/source': {'context_zlib_base64': encoded}})
        with patch('research_state.MAX_RESPONSE', 10):
            encoded = base64.b64encode(zlib.compress(b' '*11)).decode()
            with self.assertRaises(SourceError):
                expand_contexts({'sample/source': {'context_zlib_base64': encoded}})

    def test_task_priority_requires_matching_corpus_and_preserves_scope(self):
        idx = index()
        doc = {'profile': 'one', 'corpus_digest': digest(idx), 'cases': [
            {'pillar': 'cache', 'status': 'insufficient_evidence'}]}
        self.assertEqual(unanswered_scopes({'one': idx}, {'one': doc}), {('one', 'cache')})
        self.assertFalse(unanswered_scopes({'one': idx}, {'one': {**doc, 'corpus_digest': 'stale'}}))
        records = {'one': [{'matched_pillars': [{'id': 'cache', 'suggested_paths': ['src/cache.py']},
            {'id': 'resume', 'suggested_paths': ['src/resume.py']}]}]}
        self.assertEqual(priority_paths(records, {('one', 'cache')}), ['src/cache.py'])
        self.assertFalse(priority_paths(records, {('other', 'cache')}))

    def quarantined(self, reason='implementation_evidence_too_thin'):
        p, card, snap = fixture()
        card['profile'] = p['id']
        card['semantic_review'] = {'status': 'quarantined', 'reasons': [reason]}
        return p, card, snap

    def test_answered_task_paths_require_exact_revision_and_current_corpus(self):
        idx = index()
        doc = {'profile': 'one', 'corpus_digest': digest(idx), 'cases': [
            {'status': 'references_available', 'card_ids': [idx['cards'][0]['id']]}]}
        self.assertEqual(task_reference_paths({'one': idx}, {'one': doc}, 'sample/source', 'a'*40), ['src/checkpoint.py'])
        self.assertFalse(task_reference_paths({'one': idx}, {'one': doc}, 'sample/source', 'b'*40))
        self.assertFalse(task_reference_paths({'one': idx}, {'one': {**doc, 'corpus_digest': 'old'}}, 'sample/source', 'a'*40))

    def test_retry_attempt_history_survives_active_queue_rotation(self):
        p, card, snap = self.quarantined()
        review = {'quarantined': [card]}
        doc = reinvestigation_queue(review, {}, [p], now=NOW)
        key = doc['items'][0]['key']
        snap['reinvestigation_key'] = key
        doc = reinvestigation_queue(review, doc, [p], [snap], now=NOW)
        self.assertEqual(doc['attempt_history'][key]['attempts'], 1)
        rotated = {**doc, 'items': []}
        restored = reinvestigation_queue(review, rotated, [p], now=NOW)
        self.assertEqual(restored['items'][0]['attempts'], 1)

    def test_retry_limit_cooldown_and_revision_identity(self):
        p, card, snap = self.quarantined()
        review = {'quarantined': [card]}
        doc = reinvestigation_queue(review, {}, [p], now=NOW)
        self.assertEqual(len(retry_lane(doc, {}, NOW)), 1)
        recent = {snap['source']: {'observed_at': NOW.isoformat()}}
        self.assertFalse(retry_lane(doc, recent, NOW))
        snap['reinvestigation_key'] = doc['items'][0]['key']
        for count in range(1, 4):
            doc = reinvestigation_queue(review, doc, [p], [snap], now=NOW+dt.timedelta(hours=count))
        self.assertEqual(doc['items'][0]['attempts'], 3)
        self.assertFalse(retry_lane(doc, {}, NOW+dt.timedelta(hours=4)))
        changed = copy.deepcopy(card)
        changed['commit'] = 'b'*40
        doc = reinvestigation_queue({'quarantined': [changed]}, doc, [p], now=NOW+dt.timedelta(hours=5))
        self.assertTrue(any(r['commit']=='b'*40 and r['attempts']==0 for r in doc['items']))

    def test_cached_context_does_not_consume_retry_without_actual_lane_attempt(self):
        p, card, snap = self.quarantined()
        review = {'quarantined': [card]}
        doc = reinvestigation_queue(review, {}, [p], now=NOW)
        doc = reinvestigation_queue(review, doc, [p], [snap], now=NOW)
        self.assertEqual(doc['items'][0]['attempts'], 0)
        snap['commit'] = 'b'*40
        doc = reinvestigation_queue({}, doc, [p], [snap], now=NOW)
        self.assertEqual(doc['items'][0]['status'], 'source_revision_superseded')

    def test_retry_does_not_override_hard_blockers_or_autoaccept(self):
        p, card, snap = self.quarantined('license_unknown')
        self.assertFalse(reinvestigation_queue({'quarantined': [card]}, {}, [p], now=NOW)['items'])
        p, card, snap = self.quarantined()
        doc = reinvestigation_queue({'quarantined': [card]}, {}, [p], now=NOW)
        self.assertFalse(doc['automatic_acceptance'])
        out = reinvestigation_queue({}, doc, [p], now=NOW, accepted_ideas={'one': {'ideas': [card]}})
        self.assertEqual(out['items'][0]['status'], 'resolved_by_normal_screening')

    def test_reinvestigation_tries_unexamined_existing_paths(self):
        p, card, snap = self.quarantined()
        row = {'mechanism': 'durable-state', 'paths': ['src/checkpoint.py']}
        snap['entries'] = [{'path': path, 'type': 'blob', 'mode': '100644'}
            for path in ['src/checkpoint.py', 'src/retry.py', '../unsafe.py']]
        paths = reinvestigation_paths(row, snap, snap)
        self.assertEqual(paths[0], 'src/retry.py')
        self.assertNotIn('../unsafe.py', paths)

    def test_related_test_preferred_over_alphabetical_unrelated_test(self):
        paths = ['src/worker.py', 'src/a.py', 'tests/test_aaa.py', 'tests/test_worker.py']
        entries = [{'path': p, 'type': 'blob', 'mode': '100644'} for p in paths]
        selected = cp.select(entries, ['worker'], limit=2, preferred_paths=['src/worker.py', 'src/a.py'])
        self.assertEqual(selected, ['src/worker.py', 'tests/test_worker.py'])

    def test_deep_pack_reads_local_dependencies_and_keeps_test_within_bounds(self):
        paths = ['LICENSE', 'src/worker.py', 'src/checkpoint.py', 'tests/test_worker.py',
                 'src/a.py', 'src/b.py', 'src/c.py', 'src/d.py', 'src/e.py']
        entries = [{'path': p, 'type': 'blob', 'mode': '100644'} for p in paths]
        class API:
            def file(self, name, path, commit):
                if path == 'src/worker.py':
                    return b'from .checkpoint import save\ndef worker(queue):\n    return save(queue)\n'
                return b'def save(queue):\n    return queue.persist_checkpoint()\n'
        pack = cp.pack(API(), 'sample/source', 'a'*40, entries, ['worker'],
                       preferred_paths=['src/worker.py'], max_files=8, max_chars=1000)
        files = [f['path'] for f in pack['files']]
        self.assertIn('src/checkpoint.py', files)
        self.assertIn('tests/test_worker.py', files)
        self.assertLessEqual(len(files), 11)
        self.assertLessEqual(pack['characters'], 1000)

    def test_productivity_deduplicates_revisions_and_tracks_same_query_regressions(self):
        idx = index()
        case = {'id': 'task', 'query_hash': 'same', 'status': 'references_available'}
        baseline = {'one': {'cases': [{**case, 'status': 'insufficient_evidence'}]}}
        current = {'one': {'cases': [case]}}
        first = productivity({'one': idx}, current, baseline, stats={'core_api_requests': 100}, now=NOW)
        self.assertEqual(first['new_evidence_identities'], 1)
        self.assertEqual(first['newly_answered_tasks'], 1)
        idx['cards'][0]['commit'] = 'b'*40
        again = productivity({'one': idx}, baseline, current, first, now=NOW)
        self.assertEqual(again['new_evidence_identities'], 0)
        self.assertEqual(again['task_regressions'], 1)
        changed = {'one': {'cases': [{**case, 'query_hash': 'different'}]}}
        self.assertEqual(productivity({'one': idx}, changed, baseline, first, now=NOW)['matched_prior_queries'], 0)
        self.assertFalse(again['product_benefit_verified'])


if __name__ == '__main__':
    unittest.main()
