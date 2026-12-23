import base64
import datetime as dt
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('radar', Path(__file__).resolve().parents[1] / 'collector' / 'radar.py')
r = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r)


class RadarTests(unittest.TestCase):
    def setUp(self):
        self.profile = {'id': 'alpha', 'keywords': ['terminal'], 'seeds': ['sample/source']}
        self.repo = {'private': False, 'visibility': 'public', 'description': 'terminal tools',
                     'pushed_at': '2026-12-01T00:00:00Z', 'license': {'spdx_id': 'MIT'}}
        self.paths = ['LICENSE', '.github/workflows/ci.yml', 'tests/test_terminal.py', 'src/terminal.py']
        self.now = dt.datetime(2026, 12, 22, tzinfo=dt.timezone.utc)

    def test_evidence_is_not_test_execution(self):
        result = r.assess(self.repo, self.paths, self.profile, self.now)
        self.assertEqual(result['status'], 'candidate')
        self.assertFalse(result['tests_executed'])
        self.assertFalse(result['integration_approved'])

    def test_license_relevance_and_missing_tests_are_gates(self):
        self.repo['license'] = None
        self.profile['keywords'] = ['unrelated']
        result = r.assess(self.repo, ['README.md'], self.profile, self.now)
        self.assertEqual(result['status'], 'review')
        self.assertTrue({'license_requires_review', 'no_relevance_match', 'no_test_path_evidence'} <= set(result['reasons']))

    def test_profile_path_traversal_and_duplicate_rejected(self):
        for profiles in [[{**self.profile, 'id': '../escape'}], [self.profile, self.profile]]:
            with self.assertRaises(ValueError):
                r.validate({'profiles': profiles})

    def test_unsafe_source_paths_rejected(self):
        for path in ['../x', '/tmp/x', 'foo/../../x', '.git/config', 'foo\\bar']:
            with self.assertRaises(ValueError):
                r.safe_source_path(path)

    def test_private_sources_blocked(self):
        client = r.GitHub()
        with patch.object(client, 'get', return_value={**self.repo, 'private': True}):
            with self.assertRaises(r.SourceError):
                client.public_repo('sample/source')

    def test_export_includes_license_provenance_and_refuses_symlink(self):
        class Client:
            def public_repo(self, name):
                return {}
            def get(self, path, params=None):
                return {'tree': [{'path': 'LICENSE', 'mode': '100644', 'type': 'blob'},
                                 {'path': 'src/terminal.py', 'mode': '100644', 'type': 'blob'},
                                 {'path': 'link', 'mode': '120000', 'type': 'blob'}]}
            def file(self, name, path, commit):
                return b'example bytes'
        with tempfile.TemporaryDirectory() as folder:
            destination = Path(folder) / 'bundle'
            r.export_bundle(Client(), 'sample/source', 'a'*40, ['src/terminal.py'], destination)
            self.assertTrue((destination / 'LICENSE').exists())
            self.assertEqual(len(json.loads((destination / 'PROVENANCE.json').read_text())['files']), 2)
            with self.assertRaises(r.SourceError):
                r.export_bundle(Client(), 'sample/source', 'a'*40, ['link'], Path(folder) / 'bad')
            self.assertFalse((Path(folder) / 'bad').exists())

    def test_profile_isolation_and_dedup(self):
        config = {'profiles': [self.profile, {**self.profile, 'id': 'beta', 'keywords': ['video']}]}
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(r, 'snapshot', return_value=(self.repo, 'a'*40, self.paths)) as fetch:
                result = r.collect(config, Path(folder), object())
                self.assertTrue(result['complete'])
                self.assertEqual(fetch.call_count, 1)
                beta = json.loads((Path(folder) / 'beta/candidates.json').read_text())[0]
                self.assertIn('no_relevance_match', beta['reasons'])
                self.assertEqual(beta['profile'], 'beta')

    def test_partial_failure_is_recorded(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(r, 'snapshot', side_effect=r.SourceError('HTTP 429')):
                result = r.collect({'profiles': [self.profile]}, Path(folder), object())
                self.assertFalse(result['complete'])
                self.assertEqual(result['records'], 0)
                self.assertTrue(result['failures'])

    def test_suggestions_exclude_assets_and_agent_instructions(self):
        paths = self.paths + ['assets/terminal.png', 'media/terminal.ts', 'AGENTS.md', 'terminal/AGENTS.md', 'docs/terminal.md']
        result = r.assess(self.repo, paths, self.profile, self.now)
        self.assertEqual(result['suggested_paths'], ['src/terminal.py', 'tests/test_terminal.py', 'docs/terminal.md'])

    def test_x_disabled_without_network(self):
        with patch.object(r, 'request_json') as fetch:
            r.collect_x({'x': {'enabled': False}}, Path('.'))
            fetch.assert_not_called()

    def test_x_stores_only_ids_and_links(self):
        response = {'data': [{'id': '123', 'text': 'private cache unwanted', 'conversation_id': '100',
                              'entities': {'urls': [{'expanded_url': 'https://github.com/sample/source'}]}}]}
        with tempfile.TemporaryDirectory() as folder, patch.dict('os.environ', {'X_BEARER_TOKEN': 'fake', 'RADAR_PRIVATE_RUN': 'true'}):
            with patch.object(r, 'request_json', return_value=response):
                r.collect_x({'x': {'enabled': True, 'queries': ['conversation_id:100']}}, Path(folder))
                data = (Path(folder) / 'x-signals.json').read_text()
                self.assertNotIn('private cache unwanted', data)
                self.assertIn('https://github.com/sample/source', data)


if __name__ == '__main__':
    unittest.main()
