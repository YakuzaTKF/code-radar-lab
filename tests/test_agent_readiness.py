import copy
import datetime as dt
import hashlib
import http.client
import json
import threading
import unittest
from unittest.mock import patch

import community
from dashboard import summarize
from gateway import Gateway, BoundedServer, handler, validate_policy
from pilot import freeze, run, compare
from refresh import reuse_context
from trial_verifier import verify_trial, verify_feedback
from radar import SourceError
from test_library import index, request, NOW
import test_library_trials
from context_pack import PACK_VERSION

TOKEN = 'test-only-agent-token-with-32-characters'


def policy():
    return {'grants': [{'token_sha256': hashlib.sha256(TOKEN.encode()).hexdigest(),
                        'expires_at': (NOW+dt.timedelta(days=1)).isoformat(),
                        'scopes': {'one': ['resume']}, 'requests_per_minute': 30}]}


class GatewayTests(unittest.TestCase):
    def gateway(self):
        self.calls = []
        def provider(profile, pillar):
            self.calls.append((profile, pillar))
            return {'index': index(), 'revision': 'a'*40}
        return Gateway(policy(), provider, clock=lambda: NOW)

    def test_authentication_and_scope_are_enforced_before_storage(self):
        gateway = self.gateway()
        for auth, req in [('Bearer wrong', request()), ('', request()),
                          ('Bearer '+TOKEN, request(profile='two')),
                          ('Bearer '+TOKEN, request(pillar='cache')),
                          ('Bearer '+TOKEN, request(profile='../escape'))]:
            with self.assertRaises(PermissionError): gateway.dispatch('query', auth, req)
        self.assertEqual(self.calls, [])

    def test_expiry_revocation_and_duplicate_credentials_fail_closed(self):
        gateway = self.gateway()
        gateway.clock = lambda: NOW+dt.timedelta(days=2)
        with self.assertRaises(PermissionError): gateway.dispatch('query', 'Bearer '+TOKEN, request())
        p = policy(); p['grants'] *= 2
        with self.assertRaises(ValueError): validate_policy(p)
        p = policy(); p['grants'][0]['scopes']['one'] = ['*']
        with self.assertRaises(ValueError): validate_policy(p)

    def test_server_caps_context_and_reference_count_and_rejects_file_selection(self):
        gateway = self.gateway()
        result = gateway.dispatch('query', 'Bearer '+TOKEN, request(limit=10, max_chars=20000))
        self.assertLessEqual(len(result['items']), 5)
        self.assertLessEqual(result['chars'], 12000)
        self.assertEqual(result['library_revision'], 'a'*40)
        for values in [{'path': 'profiles.json'}, {'ref': 'other'}, {'max_chars': True}]:
            with self.assertRaises(ValueError): gateway.dispatch('query', 'Bearer '+TOKEN, request(**values))

    def test_rate_limit_is_per_credential_and_does_not_reset_per_request(self):
        gateway = self.gateway()
        gateway.policy['grants'][0]['requests_per_minute'] = 1
        gateway.dispatch('query', 'Bearer '+TOKEN, request())
        with self.assertRaises(OverflowError): gateway.dispatch('query', 'Bearer '+TOKEN, request())
        self.assertEqual(len(self.calls), 1)

    def test_global_budget_applies_across_credentials(self):
        gateway = self.gateway()
        gateway.global_window = (int(__import__('time').monotonic() // 60), 120)
        with self.assertRaises(OverflowError): gateway.dispatch('query', 'Bearer '+TOKEN, request())
        self.assertEqual(self.calls, [])

    def test_small_context_budget_includes_gateway_provenance(self):
        gateway = self.gateway()
        result = gateway.dispatch('query', 'Bearer '+TOKEN, request(max_chars=2000))
        self.assertLessEqual(len(json.dumps(result, ensure_ascii=False)), 2000)

    def test_dashboard_scope_and_unknown_values(self):
        gateway = self.gateway()
        result = gateway.dispatch('status', 'Bearer '+TOKEN, {'profile': 'one', 'pillar': 'resume'})
        self.assertEqual([p['pillar'] for p in result['pillars']], ['resume'])
        self.assertIsNone(result['token_savings'])
        self.assertIsNone(result['retrieval_precision'])
        self.assertFalse(result['causal_benefit_verified'])

    def test_real_http_auth_status_query_body_limit_and_static_shell(self):
        gateway = self.gateway()
        server = BoundedServer(('127.0.0.1', 0), handler(gateway))
        thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
        def call(method, path, body=None, auth=None):
            connection = http.client.HTTPConnection(*server.server_address, timeout=3)
            headers = {'Content-Type': 'application/json'}
            if auth: headers['Authorization'] = auth
            connection.request(method, path, body, headers)
            response = connection.getresponse(); status=response.status; data=response.read(); connection.close()
            return status, data
        try:
            self.assertEqual(call('GET', '/')[0], 200)
            self.assertEqual(call('POST', '/v1/query', '{}')[0], 403)
            self.assertEqual(call('POST', '/v1/query', 'x'*9000, 'Bearer '+TOKEN)[0], 413)
            status, raw = call('POST', '/v1/query', json.dumps(request()), 'Bearer '+TOKEN)
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(raw)['profile'], 'one')
            self.assertNotIn(TOKEN.encode(), raw)
        finally:
            server.shutdown(); server.server_close(); thread.join(timeout=3)


class RefreshTests(unittest.TestCase):
    def source(self):
        entries = [{'path': p, 'sha': sha*40, 'type': 'blob', 'mode': '100644', 'size': 10}
                   for p, sha in [('LICENSE', 'a'), ('src/checkpoint.py', 'b'), ('package.json', 'c')]]
        old = {'source': 'sample/source', 'commit': 'a'*40, 'entries': entries,
               'tree_evidence_complete': True, 'metadata': {'license': {'spdx_id': 'MIT'}}}
        pack = {'commit': 'a'*40, 'format_version': PACK_VERSION, 'selection_keywords': ['checkpoint'],
                'preferred_paths': [], 'files': [{'path': 'src/checkpoint.py', 'text': 'existing bytes',
                'source_url': 'https://github.com/sample/source/blob/'+'a'*40+'/src/checkpoint.py'}]}
        fresh = copy.deepcopy(old); fresh['commit'] = 'd'*40
        return pack, old, fresh

    def test_only_unchanged_blob_context_can_be_rebound_to_new_commit(self):
        pack, old, fresh = self.source()
        result = reuse_context(pack, old, fresh, ['checkpoint'], [], 4)
        self.assertEqual(result['commit'], fresh['commit'])
        self.assertEqual(result['files'][0]['text'], 'existing bytes')
        self.assertIn('/'+'d'*40+'/', result['files'][0]['source_url'])
        self.assertEqual(pack['commit'], old['commit'])

    def test_code_license_manifest_changes_missing_hash_and_partial_tree_invalidate(self):
        for kind in ['code', 'license', 'manifest', 'metadata', 'partial', 'missing']:
            pack, old, fresh = self.source()
            if kind == 'code': fresh['entries'][1]['sha'] = 'e'*40
            if kind == 'license': fresh['entries'][0]['sha'] = 'e'*40
            if kind == 'manifest': fresh['entries'][2]['sha'] = 'e'*40
            if kind == 'metadata': fresh['metadata']['license']['spdx_id'] = 'Apache-2.0'
            if kind == 'partial': fresh['tree_evidence_complete'] = False
            if kind == 'missing': del fresh['entries'][1]['sha']
            self.assertIsNone(reuse_context(pack, old, fresh, ['checkpoint'], [], 4), kind)


class IncrementalCommunityTests(unittest.TestCase):
    def fetch(self, path):
        if path.endswith('showstories.json'): return list(range(1, 61))
        identity = int(path.split('/')[-1].split('.')[0])
        return {'id': identity, 'type': 'story', 'title': 'Show HN checkpoint session resume',
                'time': int(NOW.timestamp()), 'url': 'https://github.com/sample/source'}

    def test_rotation_reaches_new_items_and_cached_items_are_not_refetched(self):
        first = community.collect_hacker_news({'hacker_news': {'enabled': True}}, NOW, self.fetch)
        second = community.collect_hacker_news({'hacker_news': {'enabled': True}}, NOW, self.fetch, first)
        self.assertEqual(len(second['cache']['items']), 60)
        self.assertEqual(second['cache_hits'], 30)
        third = community.collect_hacker_news({'hacker_news': {'enabled': True}}, NOW, self.fetch, second)
        self.assertEqual(third['requests'], 1)
        self.assertEqual(third['cache_hits'], 60)
        self.assertEqual(third['leads'][0]['observed_at'], first['leads'][0]['observed_at'])

    def test_due_entries_refresh_and_stale_stories_do_not_become_fresh(self):
        first = community.collect_hacker_news({'hacker_news': {'enabled': True}}, NOW, self.fetch)
        later = community.collect_hacker_news({'hacker_news': {'enabled': True}}, NOW+dt.timedelta(days=8), self.fetch, first)
        self.assertEqual(later['leads'], [])
        self.assertEqual(later['requests'], 31)


class OriginalTrialTests(unittest.TestCase):
    def data(self):
        trial = test_library_trials.TrialTests().event()['trial']
        trial.update(input_digest=hashlib.sha256(b'inputs').hexdigest(), checks_digest=hashlib.sha256(b'workflow').hexdigest())
        trial['verification'] = {'execution_commit': 'a'*40, 'run_attempt': 1, 'checks_path': '.github/workflows/test.yml',
                                 'input_path': 'tests/cases.json', 'job_name': 'verify', 'step_name': 'Run tests'}
        run = {'repository': {'full_name': 'sample/consumer'}, 'head_repository': {'full_name': 'sample/consumer'},
               'head_sha': 'a'*40, 'run_attempt': 1, 'status': 'completed', 'conclusion': 'success', 'path': '.github/workflows/test.yml'}
        jobs = {'total_count': 1, 'jobs': [{'name': 'verify', 'head_sha': 'a'*40, 'status': 'completed', 'conclusion': 'success',
                 'steps': [{'name': 'Run tests', 'status': 'completed', 'conclusion': 'success',
                            'started_at': '2026-12-23T20:00:00Z', 'completed_at': '2026-12-23T20:00:02Z'}]}]}
        class Client:
            def get(self, path, params=None): return jobs if path.endswith('/jobs') else run
            def file(self, consumer, path, commit): return b'workflow' if path.endswith('.yml') else b'inputs'
        return trial, run, jobs, Client()

    def test_original_job_step_and_bytes_are_verified_and_reported_time_is_not_trusted(self):
        trial, _, _, client = self.data()
        result = verify_trial(client, 'sample/consumer', trial)
        self.assertTrue(result['execution_verified'])
        self.assertEqual(result['step_elapsed_ms'], 2000)
        self.assertFalse(result['tokens_verified']); self.assertFalse(result['causal_benefit_verified'])

    def test_wrong_commit_fork_workflow_attempt_skipped_job_or_digest_is_unverified(self):
        for kind in ['commit', 'fork', 'workflow', 'attempt', 'skipped', 'digest', 'incomplete']:
            trial, run, jobs, client = self.data()
            if kind == 'commit': run['head_sha'] = 'b'*40
            if kind == 'fork': run['head_repository']['full_name'] = 'other/source'
            if kind == 'workflow': run['path'] = '.github/workflows/other.yml'
            if kind == 'attempt': run['run_attempt'] = 2
            if kind == 'skipped': jobs['jobs'][0]['steps'][0]['conclusion'] = 'skipped'
            if kind == 'digest': trial['input_digest'] = 'b'*64
            if kind == 'incomplete': jobs['total_count'] = 101
            self.assertFalse(verify_trial(client, 'sample/consumer', trial)['execution_verified'], kind)

    def test_schema_only_report_never_becomes_verified(self):
        trial, _, _, client = self.data(); del trial['verification']
        self.assertEqual(verify_trial(client, 'sample/consumer', trial)['reason'], 'missing_execution_binding')


class PilotTests(unittest.TestCase):
    def questions(self):
        return [{'id': 'real-1', 'task_url': 'https://github.com/sample/consumer/issues/1', 'request': request()}]

    def test_actual_observation_does_not_invent_labels_or_benefit(self):
        manifest = freeze(index(), self.questions())
        out = run(index(), manifest, now=NOW)
        self.assertIsNone(out['labeled_evaluation'])
        self.assertEqual(out['observations']['case_count'], 1)
        self.assertIsNone(out['paired_task_benefit'])
        self.assertFalse(out['causal_benefit_verified'])

    def test_frozen_query_or_corpus_changes_require_a_new_experiment(self):
        manifest = freeze(index(), self.questions()); manifest['questions'][0]['request']['question'] = 'changed question'
        with self.assertRaises(ValueError): run(index(), manifest, now=NOW)
        manifest = freeze(index(), self.questions()); changed = index(); changed['generated_at'] = NOW.isoformat()+'invalid'
        with self.assertRaises(ValueError): run(changed, manifest, now=NOW)

    def test_labels_bind_to_manifest_and_agent_labels_are_not_independent_review(self):
        manifest = freeze(index(), self.questions())
        labels = {'manifest_digest': manifest['manifest_digest'], 'label_origin': 'agent_source_review',
                  'cases': [{'id': 'real-1', 'expected_ids': ['a'*20], 'rationale': 'Reviewed checkpoint implementation passage.'}]}
        out = run(index(), manifest, now=NOW, labels=labels)
        self.assertEqual(out['labeled_evaluation']['mrr_at_k'], 1)
        self.assertFalse(out['labels_are_independently_verified'])
        self.assertFalse(compare(out, out)['promotion_approved'])
        labels['manifest_digest'] = 'invalid'
        with self.assertRaises(ValueError): run(index(), manifest, now=NOW, labels=labels)


if __name__ == '__main__': unittest.main()
