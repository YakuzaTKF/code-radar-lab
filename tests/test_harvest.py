import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import context_pack as cp
import harvest as h
from radar import SourceError
from vault_store import Vault, StorageHTTP


class FakeAPI:
    def __init__(self):
        self.calls = []
        self.sha = 'a'*40
        self.tree_requests = 0
        self.check_failed = False
        self.fail = False
    def public_repo(self, name):
        if self.fail:
            raise SourceError('HTTP 429')
        return {'description': 'terminal agent tooling', 'language': 'Python', 'topics': ['agent'],
                'license': {'spdx_id': 'MIT'}, 'pushed_at': '2026-12-20T00:00:00Z',
                'default_branch': 'main', 'archived': False, 'disabled': False}
    def get(self, path, params=None):
        self.calls.append(path)
        if path == '/search/repositories':
            return {'items': [{'full_name': 'sample/other'}]}
        if '/git/trees/' in path:
            self.tree_requests += 1
            return {'tree': [{'path': p, 'type': 'blob', 'mode': '100644', 'size': 30}
                for p in ['LICENSE', 'src/terminal.py', 'tests/test_terminal.py', '.github/workflows/ci.yml']]}
        if path.endswith('/check-runs'):
            return {'total_count': 1, 'check_runs': [{'status': 'completed', 'conclusion': 'failure' if self.check_failed else 'success'}]}
        return {'sha': self.sha}
    def file(self, name, path, commit):
        if path == 'LICENSE':
            return b'MIT License\nExample owner'
        return b'def launch_terminal():\n    return True\n'


PROFILE = {'id': 'generic', 'keywords': ['terminal', 'agent'], 'seeds': ['sample/source'], 'queries': []}


class ContextTests(unittest.TestCase):
    def test_file_selection_rejects_paths_binary_and_generated(self):
        entries = [{'path': p, 'mode': mode, 'type': 'blob', 'size': 10} for p, mode in [
            ('../escape.py', '100644'), ('src/terminal.py', '100644'),
            ('src/link.py', '120000'), ('assets/terminal.py', '100644'),
            ('test/test_terminal.py', '100644'), ('src/types.d.ts', '100644')]]
        self.assertEqual(cp.select(entries, ['terminal']), ['src/terminal.py', 'test/test_terminal.py'])
    def test_pack_budget_provenance_and_symbols(self):
        api = FakeAPI()
        snap, _ = h.analyze(api, 'sample/source', {})
        pack = cp.pack(api, 'sample/source', api.sha, snap['entries'], ['terminal'], max_chars=40)
        self.assertLessEqual(pack['characters'], 40)
        self.assertTrue(pack['external_untrusted_reference'])
        self.assertTrue(any(f['truncated'] for f in pack['files']))
        self.assertFalse(pack['token_estimate_is_exact'])
        self.assertTrue(all(len(f['sha256']) == 64 for f in pack['files']))
        self.assertEqual(cp.symbols('file.py', 'def worker():\n    pass')[0]['name'], 'worker')
    def test_secret_and_binary_contents_are_not_saved(self):
        api = FakeAPI()
        snap, _ = h.analyze(api, 'sample/source', {})
        with patch.object(api, 'file', return_value=b'-----BEGIN PRIVATE KEY-----\nDO-NOT-COPY'):
            pack = cp.pack(api, 'sample/source', api.sha, snap['entries'], ['terminal'])
        self.assertFalse(pack['files'])
        self.assertNotIn('DO-NOT-COPY', json.dumps(pack))
        with patch.object(api, 'file', return_value=b'\x00binary'):
            self.assertFalse(cp.pack(api, 'sample/source', api.sha, snap['entries'], ['terminal'])['files'])
    def test_no_license_no_pack(self):
        with self.assertRaises(SourceError):
            cp.pack(FakeAPI(), 'sample/source', 'a'*40, [], [])


class HarvestTests(unittest.TestCase):
    def test_incremental_tree_and_pack_reused_but_ci_refreshed(self):
        api = FakeAPI()
        catalog = {'profiles': [PROFILE]}
        first, state, _ = h.harvest(api, catalog, pack_limit=1)
        self.assertEqual(first['stats']['changed_or_new'], 1)
        self.assertTrue(first['context_packs'])
        old_trees = api.tree_requests
        api.check_failed = True
        second, _, _ = h.harvest(api, catalog, state, pack_limit=1)
        self.assertEqual(api.tree_requests, old_trees)
        self.assertEqual(second['stats']['unchanged_tree_reused'], 1)
        record = second['channels']['generic'][0]
        self.assertEqual(record['status'], 'review')
        self.assertIn('reported_ci_failure', record['reasons'])
        self.assertFalse(record['ci_evidence']['tests_executed_by_collector'])
    def test_context_cache_invalidates_when_selection_changes(self):
        api = FakeAPI()
        catalog = {'profiles': [PROFILE]}
        _, state, _ = h.harvest(api, catalog, pack_limit=1)
        with patch.object(api, 'file', wraps=api.file) as fetch:
            _, state, _ = h.harvest(api, catalog, state, pack_limit=1)
            fetch.assert_not_called()
        changed = {'profiles': [{**PROFILE, 'keywords': ['terminal', 'agent', 'changed']}]}
        with patch.object(api, 'file', wraps=api.file) as fetch:
            h.harvest(api, changed, state, pack_limit=1)
            self.assertGreater(fetch.call_count, 0)

    def test_failed_source_retains_prior_state_without_claiming_freshness(self):
        api = FakeAPI()
        _, state, _ = h.harvest(api, {'profiles': [PROFILE]}, pack_limit=0)
        api.fail = True
        report, new_state, snapshots = h.harvest(api, {'profiles': [PROFILE]}, state, pack_limit=0)
        self.assertIn('sample/source', new_state)
        self.assertFalse(report['stats']['complete'])
        self.assertEqual(snapshots, [])
    def test_dedup_multiple_channels_and_separate_routes(self):
        api = FakeAPI()
        other = {**PROFILE, 'id': 'second', 'keywords': ['agent']}
        report, _, snaps = h.harvest(api, {'profiles': [PROFILE, other]}, pack_limit=0)
        self.assertEqual(report['stats']['analyzed'], 1)
        routed = h.route(snaps, [PROFILE, {**PROFILE, 'id': 'unrelated', 'keywords': ['unrelated'], 'seeds': []}])
        self.assertTrue(routed['generic'])
        self.assertEqual(routed['unrelated'], [])
    def test_request_budget_enforced(self):
        api = h.BudgetGitHub(limit=0)
        with self.assertRaises(SourceError):
            api.get('/search/repositories')
    def test_public_logs_do_not_contain_private_names_or_failures(self):
        import io
        from contextlib import redirect_stdout, redirect_stderr
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'catalog.json'
            path.write_text(json.dumps({'profiles': [PROFILE]}))
            with patch.dict('os.environ', {'VAULT_REPOSITORY': 'hidden/target', 'VAULT_TOKEN': 'not-real'}), \
                 patch('sys.argv', ['harvest.py', '--catalog', str(path), '--out', str(Path(folder)/'out')]), \
                 patch.object(h, 'Vault', side_effect=SourceError('hidden/target sensitive')), \
                 redirect_stdout(io.StringIO()) as stdout, redirect_stderr(io.StringIO()) as stderr:
                self.assertEqual(h.main(), 1)
                self.assertNotIn('hidden/target', stdout.getvalue()+stderr.getvalue())
                self.assertNotIn('sensitive', stdout.getvalue()+stderr.getvalue())


class VaultTests(unittest.TestCase):
    def make(self):
        vault = object.__new__(Vault)
        vault.prefix = '/repos/example/private-store'
        vault.token = 'fake'
        vault.branch = 'main'
        return vault
    def test_public_storage_rejected(self):
        with patch.object(Vault, 'call', return_value={'private': False}):
            with self.assertRaises(SourceError):
                Vault('example/store', 'fake')
    def test_only_data_json_can_be_written(self):
        vault = self.make()
        for path in ['.github/workflows/tamper.yml', 'profiles.json', 'data/../profiles.json', '/data/file.json']:
            with self.assertRaises((SourceError, ValueError)):
                vault.save({path: {}})
    def test_optional_missing_read_and_atomic_parent_commit(self):
        vault = self.make()
        with patch.object(vault, 'call', side_effect=StorageHTTP(404)):
            self.assertEqual(vault.read('data/harvest-state.json', {}), {})
        responses = [{'object': {'sha': 'head'}}, {'tree': {'sha': 'base'}}, {'sha': 'newtree'}, {'sha': 'newcommit'}, {}]
        with patch.object(vault, 'call', side_effect=responses) as calls:
            self.assertEqual(vault.save({'data/catalog.json': {'safe': True}}), 1)
            self.assertEqual(calls.call_args_list[3].args[2]['parents'], ['head'])
            self.assertIs(calls.call_args_list[4].args[2]['force'], False)
    def test_large_state_reads_the_exact_blob(self):
        import base64
        vault = self.make()
        sha = 'b'*40
        content = base64.b64encode(b'{"source":{"commit":"example"}}').decode()
        replies = [{'size': 1_500_000, 'encoding': 'none', 'sha': sha},
                   {'size': 32, 'encoding': 'base64', 'content': content}]
        with patch.object(vault, 'call', side_effect=replies) as calls:
            self.assertEqual(vault.read('data/harvest-state.json')['source']['commit'], 'example')
            self.assertEqual(calls.call_args_list[1].args[1], vault.prefix + '/git/blobs/' + sha)

    def test_state_conflict_is_not_retried_or_overwritten(self):
        vault = self.make()
        responses = [{'object': {'sha': 'head'}}, {'tree': {'sha': 'base'}}, {'sha': 'newtree'}, {'sha': 'newcommit'}, StorageHTTP(422), {'object': {'sha':'head'}}]
        with patch.object(vault, 'call', side_effect=responses) as calls:
            with self.assertRaises(SourceError):
                vault.save({'data/catalog.json': {}})
            self.assertEqual(calls.call_count, 6)


if __name__ == '__main__':
    unittest.main()
