import base64
import copy
import datetime as dt
import json
import unittest
import zlib
from unittest.mock import patch

import collection as c
import harvest as h
from radar import SourceError, SourceHTTP
from test_harvest import FakeAPI, PROFILE


class CollectionTests(unittest.TestCase):
    def test_oversized_tree_falls_back_to_bounded_regular_source_sampling(self):
        api = FakeAPI()
        def get(path, params=None):
            if params:
                raise SourceError('API response exceeds limit')
            if path.endswith('a' * 40):
                return {'tree': [
                    {'path': 'src', 'sha': 'b' * 40, 'type': 'tree'},
                    {'path': 'assets', 'sha': 'c' * 40, 'type': 'tree'},
                    {'path': 'LICENSE', 'type': 'blob', 'mode': '100644'},
                    {'path': '../escape.py', 'type': 'blob', 'mode': '100644'}]}
            self.assertTrue(path.endswith('b' * 40))
            return {'tree': [{'path': 'session_resume.py', 'type': 'blob', 'mode': '100644'}]}
        with patch.object(api, 'get', side_effect=get) as calls:
            entries, complete = c.source_tree(api, 'sample/source', 'a' * 40)
        self.assertFalse(complete)
        self.assertEqual([e['path'] for e in entries], ['LICENSE', 'src/session_resume.py'])
        self.assertEqual(calls.call_count, 3)

    def test_sampling_stops_at_call_and_entry_limits(self):
        class API:
            calls = 0
            def get(self, path, params=None):
                self.calls += 1
                if params:
                    return {'truncated': True, 'tree': []}
                return {'tree': [{'path': 'next', 'type': 'tree', 'sha': 'a' * 40},
                                 {'path': 'file.py', 'type': 'blob', 'mode': '100644'}]}
        api = API()
        entries, complete = c.source_tree(api, 'sample/source', 'a' * 40, max_calls=2)
        self.assertFalse(complete)
        self.assertEqual(api.calls, 3)
        self.assertEqual(len(entries), 2)
        api = API()
        entries, _ = c.source_tree(api, 'sample/source', 'a' * 40, max_entries=1)
        self.assertEqual(len(entries), 1)

    def test_incomplete_tree_can_never_qualify_as_candidate(self):
        api = FakeAPI()
        with patch.object(h, 'source_tree', return_value=(api.get('/git/trees/test')['tree'], False)):
            snapshot, _ = h.analyze(api, 'sample/source', {})
        record = h.record(snapshot, PROFILE)
        self.assertEqual(record['status'], 'review')
        self.assertIn('incomplete_tree_evidence', record['reasons'])
        self.assertIn('tree_sampled_with_limits', snapshot['warnings'])

    def test_empty_repository_skips_with_cooldown_but_other_conflicts_fail(self):
        api = FakeAPI()
        meta = api.public_repo('sample/source')
        with patch.object(api, 'public_repo', return_value={**meta, 'size': 0}), \
             patch.object(api, 'get', side_effect=SourceHTTP('api.github.com', 409)):
            report, state, snaps = h.harvest(api, {'profiles': [PROFILE]}, pack_limit=0)
            self.assertEqual(report['stats']['skipped_empty'], 1)
            self.assertEqual(report['failures'], [])
            self.assertFalse(snaps)
            report, state, snaps = h.harvest(api, {'profiles': [PROFILE]}, state, pack_limit=0)
            self.assertEqual(report['stats']['cooldown_sources'], 1)
            self.assertEqual(report['stats']['skipped_empty'], 0)
        with patch.object(api, 'public_repo', return_value={**meta, 'size': 10}), \
             patch.object(api, 'get', side_effect=SourceHTTP('api.github.com', 409)):
            with self.assertRaises(SourceHTTP):
                h.analyze(api, 'sample/source', {})

    def test_previous_discovery_does_not_disappear_between_search_pages(self):
        api = FakeAPI()
        _, state, _ = h.harvest(api, {'profiles': [PROFILE]}, pack_limit=0)
        extra = copy.deepcopy(state['sample/source'])
        extra['source'] = 'sample/older-page'
        state[extra['source']] = extra
        report, new_state, snapshots = h.harvest(api, {'profiles': [PROFILE]}, state, pack_limit=0)
        self.assertIn('sample/older-page', new_state)
        self.assertIn('sample/older-page', [s['source'] for s in snapshots])

    def test_paged_discovery_uses_only_generic_queries(self):
        api = FakeAPI()
        catalog = {'profiles': [{**PROFILE, 'queries': ['generic code']}]}
        original = api.get
        with patch.object(api, 'get', wraps=original) as calls:
            h.harvest(api, catalog, pack_limit=0, search_size=20, search_page=4)
        search = [call for call in calls.call_args_list if call.args[0] == '/search/repositories'][0]
        self.assertEqual(search.args[1]['page'], 4)
        self.assertEqual(search.args[1]['per_page'], 20)

    def test_archive_roundtrip_and_cache_eviction_preserve_evidence(self):
        snapshot, _ = h.analyze(FakeAPI(), 'sample/source', {})
        snapshot['archive_path'] = c.archive_path(snapshot)
        archive = c.archive_payload(snapshot)
        raw = zlib.decompress(base64.b64decode(archive['snapshot_zlib_base64']))
        self.assertEqual(json.loads(raw), snapshot)
        state = {snapshot['source']: snapshot}
        cache = c.bounded_cache(state, max_bytes=1)
        self.assertNotIn('entries_zlib_base64', cache[snapshot['source']])
        self.assertEqual(cache[snapshot['source']]['archive_path'], snapshot['archive_path'])
        self.assertIn('entries', snapshot)

    def test_archives_are_batched_and_same_commit_reuse_is_incremental(self):
        snapshot, _ = h.analyze(FakeAPI(), 'sample/source', {})
        snapshots = [{**snapshot, 'source': f'sample/source-{i}'} for i in range(41)]
        class Vault:
            def __init__(self): self.batches = []
            def save(self, files): self.batches.append(files)
        vault = Vault()
        self.assertEqual(c.write_archives(vault, snapshots, {}), 41)
        self.assertEqual([len(b) for b in vault.batches], [20, 20, 1])
        previous = {s['source']: copy.deepcopy(s) for s in snapshots}
        self.assertEqual(c.write_archives(vault, snapshots, previous), 0)
        snapshots[0]['context_pack'] = {'files': []}
        self.assertEqual(c.write_archives(vault, snapshots, previous), 1)

    def test_archive_failure_prevents_index_commit(self):
        snapshot, _ = h.analyze(FakeAPI(), 'sample/source', {})
        class Vault:
            def save(self, files): raise SourceError('storage failed')
        with self.assertRaises(SourceError):
            h.persist(Vault(), {'stats': {}}, {}, [snapshot], [PROFILE], archive=True)

    def test_metrics_accumulate_daily_without_erasing_previous_days(self):
        stats = {'analyzed': 120, 'changed_or_new': 20, 'packs': 24, 'failures': 0, 'api_requests': 700}
        now = dt.datetime(2026, 12, 23, tzinfo=dt.timezone.utc)
        first = c.collection_metrics({}, stats, 120, now)
        second = c.collection_metrics(first, stats, 140, now)
        self.assertEqual(second['days']['2026-12-23']['analyzed'], 240)
        self.assertEqual(first['days']['2026-12-23']['analyzed'], 120)
        third = c.collection_metrics(second, stats, 160, now+dt.timedelta(days=1))
        self.assertEqual(len(third['days']), 2)

    def test_http_retries_are_counted_against_physical_budget(self):
        client = h.BudgetGitHub(limit=2)
        def attempts(host, path, token, params, before_request):
            for _ in range(3): before_request(path)
        with patch.object(h, 'request_json', side_effect=attempts):
            with self.assertRaises(SourceError): client.get('/repos/sample/source')
        self.assertEqual(client.calls, 2)

    def test_available_quota_reserves_headroom_and_search_exhaustion_stops(self):
        client = h.BudgetGitHub(limit=800)
        with patch.object(client, 'get', return_value={'resources': {'core': {'remaining': 120}, 'search': {'remaining': 0}}}):
            client.fit_available_quota()
        self.assertEqual(client.limit, 70)
        with self.assertRaises(SourceError): client.reserve('/search/repositories')
        self.assertEqual(client.calls, 0)

    def test_run_manifest_is_saved_privately_with_archive_references(self):
        api = FakeAPI()
        report, state, snapshots = h.harvest(api, {'profiles': [PROFILE]}, pack_limit=1)
        class Vault:
            def __init__(self): self.batches = []
            def save(self, files): self.batches.append(files); return len(files)
        vault = Vault()
        h.persist(vault, report, state, snapshots, [PROFILE], archive=True)
        files = vault.batches[-1]
        manifests = [v for k,v in files.items() if k.startswith('data/runs/')]
        self.assertEqual(len(manifests), 1)
        self.assertEqual(manifests[0]['sources'][0]['archive_path'], c.archive_path(snapshots[0]))
        self.assertIn('data/collection-metrics.json', files)

    def test_context_capacity_prioritizes_sources_without_a_pack(self):
        api = FakeAPI()
        catalog = {'profiles': [{**PROFILE, 'seeds': ['sample/a', 'sample/b']}]}
        first, state, _ = h.harvest(api, catalog, pack_limit=1)
        second, state, _ = h.harvest(api, catalog, state, pack_limit=1)
        self.assertEqual(first['stats']['new_context_packs'], 1)
        self.assertEqual(second['stats']['new_context_packs'], 1)
        self.assertNotEqual(set(first['context_packs']), set(second['context_packs']))
        self.assertEqual(sum(bool(v.get('context_pack')) for v in state.values()), 2)

    def test_full_volume_fits_atomic_storage_and_keeps_source_archives(self):
        api = FakeAPI()
        catalog = {'profiles': [{**PROFILE, 'id': f'channel-{i}',
                    'seeds': [f'sample/source-{i}-{j}' for j in range(10)]} for i in range(12)]}
        private = [{**PROFILE, 'id': f'project-{i}'} for i in range(5)]
        report, state, snapshots = h.harvest(api, catalog, max_repos=120, pack_limit=24,
                                            routing_profiles=private)
        class Store:
            def __init__(self): self.batches = []
            def save(self, files):
                self.batches.append(files)
                self_size = sum(len(json.dumps(v, ensure_ascii=False).encode()) for v in files.values())
                if self_size > 5_000_000 or len(files) > 35: raise AssertionError('storage budget')
                return len(files)
        store = Store()
        h.persist(store, report, state, snapshots, private, archive=True)
        self.assertEqual(report['stats']['analyzed'], 120)
        self.assertEqual(report['stats']['packs'], 24)
        self.assertEqual(report['stats']['archives_written'], 120)
        self.assertEqual(len(store.batches), 7)


if __name__ == '__main__':
    unittest.main()
