import base64
import copy
import datetime as dt
import json
import unittest
import zlib
from unittest.mock import patch

import collection as c
import harvest as h
from radar import SourceError, SourceHTTP, BudgetExhausted
from test_harvest import FakeAPI, PROFILE


class CollectionTests(unittest.TestCase):
    def test_unavailable_metadata_preserves_evidence_and_defers_without_blocking_healthy_sources(self):
        for status, blocked, reason in [(404, False, 'source_not_found'),
                (301, False, 'source_moved_requires_review'),
                (403, True, 'source_access_blocked_requires_review')]:
            with self.subTest(status=status):
                api = FakeAPI()
                prior = {'sample/source': {'source':'sample/source', 'observed_at':'2020-01-01T00:00:00+00:00',
                                          'archive_path':'data/sources/old.json', 'commit':'a'*40}}
                original = api.public_repo
                def metadata(name):
                    if name == 'sample/source':
                        raise SourceHTTP('api.github.com', status, repository_blocked=blocked)
                    return original(name)
                profile = {**PROFILE, 'seeds':['sample/source','sample/healthy']}
                with patch.object(api, 'public_repo', side_effect=metadata):
                    report, state, snaps = h.harvest(api, {'profiles':[profile]}, previous=prior, pack_limit=0)
                self.assertTrue(report['stats']['complete'])
                self.assertEqual(report['failures'], [])
                self.assertEqual(report['stats']['unavailable_sources'], 1)
                self.assertEqual(state['sample/source']['archive_path'], prior['sample/source']['archive_path'])
                self.assertEqual(state['sample/source']['observed_at'], prior['sample/source']['observed_at'])
                self.assertEqual(state['sample/source']['skip_reason'], reason)
                self.assertTrue(any(s['source'] == 'sample/healthy' for s in snaps))
                def cooled_metadata(name):
                    self.assertNotEqual(name, 'sample/source')
                    return original(name)
                with patch.object(api, 'public_repo', side_effect=cooled_metadata):
                    report, _, _ = h.harvest(api, {'profiles':[PROFILE]}, previous=state, pack_limit=0)
                self.assertEqual(report['stats']['cooldown_sources'], 1)

    def test_auth_quota_and_ambiguous_denials_are_not_source_quarantines(self):
        api = FakeAPI()
        for status in (401, 403, 429, 500):
            with patch.object(api, 'public_repo', side_effect=SourceHTTP('api.github.com', status)):
                with self.assertRaises(SourceHTTP):
                    h.analyze(api, 'sample/source', {})
        with patch.object(api, 'get', side_effect=SourceHTTP('api.github.com', 404)):
            with self.assertRaises(SourceHTTP):
                h.analyze(api, 'sample/source', {})

    def test_review_required_source_is_not_retried_after_cooldown_date(self):
        api = FakeAPI()
        prior = {'sample/source': {'observed_at':'2020-01-01T00:00:00+00:00',
            'retry_after':'2020-01-08T00:00:00+00:00', 'requires_source_review':True,
            'skip_reason':'source_access_blocked_requires_review'}}
        with patch.object(api, 'public_repo', side_effect=AssertionError('blocked source requested')):
            report, _, _ = h.harvest(api, {'profiles':[PROFILE]}, previous=prior, pack_limit=0)
        self.assertTrue(report['stats']['complete'])
        self.assertEqual(report['stats']['unavailable_sources'], 1)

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
        self.assertEqual(search.args[1]['page'], 1)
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

    def test_available_quota_is_fully_available_and_search_exhaustion_stops(self):
        client = h.BudgetGitHub(limit=800)
        with patch.object(client, 'get', return_value={'resources': {'core': {'remaining': 120}, 'search': {'remaining': 0}}}):
            client.fit_available_quota()
        self.assertEqual(client.limit, 120)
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
        self.assertEqual(files['data/catalog.json']['schema_version'],3)
        self.assertEqual(set(files['data/catalog.json']['context_pack_references']),set(report['context_packs']))
        self.assertNotIn('context_packs',files['data/catalog.json'])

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
        # Per-profile health/outcome documents add one bounded batch.
        self.assertEqual(len(store.batches), 8)

    def test_quota_ends_normally_with_backlog_and_no_partial_pack(self):
        class Metered:
            def __init__(self): self.api=FakeAPI(); self.calls=0; self.limit=80
            def spend(self):
                if self.calls >= self.limit: raise BudgetExhausted('API request budget exhausted')
                self.calls += 1
            def public_repo(self, name): self.spend(); return self.api.public_repo(name)
            def get(self, path, params=None): self.spend(); return self.api.get(path, params)
            def file(self, name, path, commit): self.spend(); return self.api.file(name,path,commit)
        client=Metered()
        catalog={'profiles':[{**PROFILE,'id':f'channel-{i}',
                  'seeds':[f'sample/source-{i}-{j}' for j in range(10)]} for i in range(6)]}
        report, state, snapshots=h.harvest(client,catalog,max_repos=60,pack_limit=96)
        self.assertEqual(client.calls,80)
        self.assertEqual(report['stats']['api_budget_remaining'],0)
        self.assertEqual(report['failures'],[])
        self.assertGreater(report['stats']['deferred_by_budget'],0)
        self.assertEqual(len(state),60)
        self.assertGreater(report['stats']['new_context_packs'],0)
        self.assertEqual(len(report['context_packs']),report['stats']['new_context_packs'])
        for pack in report['context_packs'].values():
            self.assertFalse(pack['skipped'])

    def test_context_pack_propagates_quota_instead_of_saving_empty_evidence(self):
        import context_pack
        api=FakeAPI()
        snap,_=h.analyze(api,'sample/source',{})
        with patch.object(api,'file',side_effect=BudgetExhausted('API request budget exhausted')):
            with self.assertRaises(BudgetExhausted):
                context_pack.pack(api,snap['source'],snap['commit'],snap['entries'],['terminal'])

    def test_large_outputs_advance_cache_and_manifest_last(self):
        class Store:
            def __init__(self): self.batches=[]
            def save(self,files):
                self.batches.append(files)
                self_size=sum(len(json.dumps(v).encode()) for v in files.values())
                if self_size>5_000_000: raise AssertionError('storage budget')
        store=Store()
        files={'data/catalog.json':{'text':'x'*3_000_000},
               'data/profiles/example/candidates.json':{'text':'x'*3_000_000},
               'data/harvest-state.json':{'text':'x'*1_000_000},
               'data/runs/2026-12-23/1-1.json':{'saved':True}}
        self.assertEqual(c.save_outputs(store,files),4)
        self.assertGreater(len(store.batches),1)
        self.assertIn('data/harvest-state.json',store.batches[-1])
        self.assertIn('data/runs/2026-12-23/1-1.json',store.batches[-1])
        self.assertNotIn('data/harvest-state.json',store.batches[0])

    def test_search_and_core_quotas_are_metered_independently(self):
        client=h.BudgetGitHub(limit=2)
        client.search_remaining=1
        client.reserve('/search/repositories')
        client.reserve('/repos/sample/one')
        client.reserve('/repos/sample/two')
        self.assertEqual(client.calls,3)
        self.assertEqual(client.core_calls,2)
        self.assertEqual(client.search_calls,1)
        with self.assertRaises(BudgetExhausted): client.reserve('/repos/sample/three')
        with self.assertRaises(SourceError): client.reserve('/search/repositories')

    def test_empty_quota_leaves_private_outputs_unchanged(self):
        import tempfile
        from pathlib import Path
        import io
        from contextlib import redirect_stdout
        with tempfile.TemporaryDirectory() as folder:
            config=Path(folder)/'catalog.json'
            config.write_text(json.dumps({'profiles':[PROFILE]}))
            def fit(client): client.limit=0; client.core_calls=0
            with patch.dict('os.environ', {'VAULT_REPOSITORY':'', 'VAULT_TOKEN':''}), \
                 patch('sys.argv',['harvest.py','--catalog',str(config),'--out',str(Path(folder)/'out')]), \
                 patch.object(h.BudgetGitHub,'fit_available_quota',fit), \
                 patch.object(h,'harvest') as collect, redirect_stdout(io.StringIO()) as output:
                self.assertEqual(h.main(),0)
                collect.assert_not_called()
                self.assertEqual(json.loads(output.getvalue())['storage'],'unchanged')

    def test_batches_classify_each_source_once_before_final_routing(self):
        api=FakeAPI()
        catalog={'profiles':[{**PROFILE,'id':f'channel-{i}',
                  'seeds':[f'sample/source-{i}-{j}' for j in range(10)]} for i in range(6)]}
        with patch.object(h,'route',wraps=h.route) as classify, \
             patch.object(h,'mechanism_matches',wraps=h.mechanism_matches) as mechanisms:
            report,_,_=h.harvest(api,catalog,max_repos=60,pack_limit=24)
        count=report['stats']['analyzed']
        self.assertEqual(count,60)
        self.assertEqual(sum(len(call.args[0]) for call in classify.call_args_list),2*count)
        self.assertEqual(mechanisms.call_count,count)

    def test_evidence_scan_stops_after_four_matching_paths(self):
        import discovery
        snap,_=h.analyze(FakeAPI(),'sample/source',{})
        snap['entries']=[{'path':f'src/session_resume_{i}.py','mode':'100644','type':'blob'} for i in range(10000)]
        with patch.object(discovery,'term_matches',wraps=discovery.term_matches) as match:
            results=discovery.mechanism_matches(snap)
        durable=next(r for r in results if r['id']=='durable-state')
        self.assertEqual(durable['paths'],[f'src/session_resume_{i}.py' for i in range(4)])
        self.assertLess(match.call_count,200)

    def test_small_search_keeps_first_page_instead_of_requesting_empty_pages(self):
        api=FakeAPI()
        with patch.object(api,'get',return_value={'total_count':20,'items':[{'full_name':'sample/one'}]}) as get:
            result=h.repository_search(api,'generic',100,5)
        self.assertEqual(len(result['items']),1)
        self.assertEqual(get.call_count,1)
        self.assertEqual(get.call_args.args[1]['page'],1)

    def test_large_search_retains_first_page_and_adds_valid_rotating_page(self):
        api=FakeAPI()
        replies=[{'total_count':150,'items':[{'full_name':'sample/first'}]},
                 {'items':[{'full_name':'sample/second'}]}]
        with patch.object(api,'get',side_effect=replies) as get:
            result=h.repository_search(api,'generic',100,2)
        self.assertEqual([v['full_name'] for v in result['items']],['sample/first','sample/second'])
        self.assertEqual([call.args[1]['page'] for call in get.call_args_list],[1,2])

    def test_recent_seed_does_not_displace_unseen_backlog(self):
        api=FakeAPI()
        _,state,_=h.harvest(api,{'profiles':[PROFILE]},pack_limit=0)
        state['sample/new-source']={'source':'sample/new-source','observed_at':''}
        report,_,snaps=h.harvest(api,{'profiles':[PROFILE]},state,max_repos=1,pack_limit=0)
        self.assertEqual([s['source'] for s in snaps],['sample/new-source'])


if __name__ == '__main__':
    unittest.main()
