import copy
import datetime as dt
import unittest
from unittest.mock import patch

from knowledge_store import KnowledgeStore, empty_state, validate_state, canonical, MAX_BYTES, POINTER, PREFIX
from learning import adaptive_order, build_knowledge
from monitoring import assess_health
from radar import SourceError
from research_lab import evaluate, run_isolated
from test_harvest import PROFILE

NOW = dt.datetime(2026,12,23,12,tzinfo=dt.timezone.utc)


class MemoryVault:
    def __init__(self):
        self.head = '0'*40
        self.history = {self.head: {}}
        self.calls = []
        self.fail_at = None
        self.last_saved_revision = None
    def revision(self):
        return self.head
    def read(self, path, default=None, ref=None):
        return copy.deepcopy(self.history[ref or self.head].get(path, default))
    def save(self, files, expected_head=None):
        if expected_head is not None and expected_head != self.head:
            raise SourceError('Storage revision conflict')
        self.calls.append(copy.deepcopy(files))
        if len(self.calls) == self.fail_at:
            raise SourceError('Injected storage failure')
        current = copy.deepcopy(self.history[self.head])
        current.update(copy.deepcopy(files))
        self.head = format(int(self.head, 16)+1, '040x')
        self.history[self.head] = current
        self.last_saved_revision = self.head
        return len(files)


def changed(label):
    state = empty_state()
    state['nodes'] = [{'id': label, 'kind': 'project'}]
    return state


class KnowledgeTests(unittest.TestCase):
    def test_baseline_is_durable_before_first_activation(self):
        vault = MemoryVault()
        store = KnowledgeStore(vault)
        identity = store.publish(changed('one'), None)
        pointer = vault.read(POINTER)
        self.assertEqual(pointer['active'], identity)
        self.assertIsNotNone(pointer['previous'])
        baseline = next(iter(vault.calls[0]))
        self.assertTrue(baseline.startswith(PREFIX))
        self.assertEqual(vault.calls[1][POINTER]['active'], pointer['previous'])
        self.assertFalse(store.load()[3])

    def test_interrupted_snapshot_write_keeps_old_pointer(self):
        vault = MemoryVault()
        store = KnowledgeStore(vault)
        old = store.publish(changed('one'), None)
        vault.fail_at = len(vault.calls)+1
        with self.assertRaises(SourceError):
            store.publish(changed('two'), old)
        self.assertEqual(vault.read(POINTER)['active'], old)

    def test_interrupted_activation_keeps_old_snapshot_and_pointer(self):
        vault = MemoryVault()
        store = KnowledgeStore(vault)
        old = store.publish(changed('one'), None)
        vault.fail_at = len(vault.calls)+2
        with self.assertRaises(SourceError):
            store.publish(changed('two'), old)
        self.assertEqual(store.load()[0], changed('one'))

    def test_corrupted_active_falls_back_and_requires_recovery_before_learning(self):
        vault = MemoryVault()
        store = KnowledgeStore(vault)
        first = store.publish(changed('one'), None)
        second = store.publish(changed('two'), first)
        vault.save({PREFIX+second+'.json': {'corrupt': True}})
        state, pointer, _, degraded = store.load()
        self.assertTrue(degraded)
        self.assertEqual(state, changed('one'))
        with self.assertRaises(SourceError):
            store.publish(changed('three'), second)
        store.restore(expected_active=second)
        self.assertFalse(store.load()[3])

    def test_approval_is_explicit_and_rollback_prefers_it(self):
        vault = MemoryVault()
        store = KnowledgeStore(vault)
        one = store.publish(changed('one'), None)
        self.assertIsNone(vault.read(POINTER)['approved'])
        store.approve(one, one)
        two = store.publish(changed('two'), one)
        three = store.publish(changed('three'), two)
        self.assertEqual(store.restore(expected_active=three), one)
        self.assertEqual(store.load()[0], changed('one'))
        self.assertIsNotNone(vault.read(PREFIX+three+'.json'))

    def test_stale_writer_cannot_replace_new_generation(self):
        vault = MemoryVault()
        store = KnowledgeStore(vault)
        one = store.publish(changed('one'), None)
        store.publish(changed('two'), one)
        with self.assertRaises(SourceError):
            store.publish(changed('stale'), one)

    def test_rollback_freezes_learning_until_explicit_resume(self):
        vault = MemoryVault()
        store = KnowledgeStore(vault)
        one = store.publish(changed('one'), None)
        two = store.publish(changed('two'), one)
        store.restore(expected_active=two)
        self.assertTrue(vault.read(POINTER)['learning_paused'])
        with self.assertRaises(SourceError):
            store.publish(changed('pollution-again'), one)
        store.resume(one)
        store.publish(changed('fixed'), one)
        self.assertEqual(store.load()[0], changed('fixed'))

    def test_collection_keeps_saving_evidence_without_relearning_when_paused(self):
        import harvest as h
        from test_harvest import FakeAPI
        vault = MemoryVault()
        store = KnowledgeStore(vault)
        one = store.publish(changed('one'), None)
        two = store.publish(changed('two'), one)
        store.restore(expected_active=two)
        report, state, snapshots = h.harvest(FakeAPI(), {'profiles':[PROFILE]}, pack_limit=0)
        h.persist(vault, report, state, snapshots, [PROFILE], memory=[], archive=True,
                  knowledge_context=(changed('one'), one, True))
        self.assertEqual(vault.read(POINTER)['active'], one)
        self.assertTrue(vault.read('data/collection-metrics.json'))
        self.assertTrue(report['stats']['knowledge_learning_paused'])

    def test_corrupted_approved_checkpoint_does_not_block_a_valid_previous_one(self):
        vault = MemoryVault()
        store = KnowledgeStore(vault)
        one = store.publish(changed('one'), None)
        store.approve(one, one)
        two = store.publish(changed('two'), one)
        three = store.publish(changed('three'), two)
        vault.save({PREFIX+one+'.json': {}, PREFIX+three+'.json': {}})
        self.assertTrue(store.load()[3])
        self.assertEqual(store.restore(expected_active=three), two)

    def test_external_pointer_update_between_seal_and_activation_is_rejected(self):
        vault = MemoryVault()
        store = KnowledgeStore(vault)
        one = store.publish(changed('one'), None)
        original = vault.read
        def read(path, default=None, ref=None):
            result = original(path, default, ref)
            if path.startswith(PREFIX) and ref and result and result.get('state') == changed('two'):
                vault.save({'data/other.json': {'external': True}})
            return result
        with patch.object(vault, 'read', side_effect=read):
            with self.assertRaises(SourceError):
                store.publish(changed('two'), one)
        self.assertEqual(vault.read(POINTER)['active'], one)

    def test_snapshot_reuse_cannot_overwrite_conflicting_content(self):
        vault = MemoryVault()
        store = KnowledgeStore(vault)
        original = vault.revision()
        identity, _ = store.seal(changed('one'))
        vault.save({PREFIX+identity+'.json': {'tampered': True}})
        with self.assertRaises(SourceError):
            store.seal(changed('one'), expected_head=original)

    def test_restore_reads_archived_evidence_at_the_exact_saved_git_revision(self):
        vault = MemoryVault()
        store = KnowledgeStore(vault)
        path = 'data/sources/example/source.json'
        vault.save({path: {'original': True}})
        identity = store.publish(changed('one'), None)
        vault.save({path: {'polluted': True}})
        self.assertEqual(store.read_evidence(identity, path), {'original': True})

    def test_invalid_edges_duplicates_and_adoption_claims_rejected(self):
        for candidate in [
            {**changed('one'), 'edges': [{'from':'one','to':'missing','relation':'targets'}]},
            {**empty_state(), 'nodes':[{'id':'h','kind':'hypothesis','benefit_verified':True,'integration_approved':False}]},
            {**empty_state(), 'nodes':[{'id':'x','kind':'project'},{'id':'x','kind':'project'}]}]:
            with self.assertRaises(SourceError):
                validate_state(candidate)

    def test_graph_retains_prior_hypotheses_and_does_not_auto_approve(self):
        prior = changed('retained')
        result = build_knowledge(prior, [PROFILE], {}, [], [], now=NOW)
        self.assertIn('retained', [n['id'] for n in result['nodes']])
        self.assertFalse(result['quality']['semantic_approval'])

    def test_large_utf8_working_graph_keeps_complete_evidence_and_archived_history(self):
        def cards(prefix, count):
            return {'ideas': [{'id': prefix+str(i), 'source': 'sample/source', 'commit': 'a'*40,
                'mechanism': 'durable-state', 'idea': 'é'*60000, 'blockers': [],
                'decision': 'unreviewed', 'project_pillars': [],
                'source_paths': ['https://example.test/'+prefix+str(i)],
                'evidence_level': 'metadata_and_paths_only'} for i in range(count)]}
        profile = {'id': 'one'}
        previous = build_knowledge(empty_state(), [profile], {'one': cards('old', 16)}, [], [], NOW)
        vault = MemoryVault()
        store = KnowledgeStore(vault)
        original = store.publish(previous, None)
        current = build_knowledge(previous, [profile], {'one': cards('new', 16)}, [], [],
                                  NOW+dt.timedelta(hours=1))
        self.assertLessEqual(len(canonical(current)), MAX_BYTES)
        self.assertGreater(current['retention']['omitted_nodes'], 0)
        hypotheses = [n for n in current['nodes'] if n['kind'] == 'hypothesis']
        self.assertEqual(sum(n['card_id'].startswith('new') for n in hypotheses), 16)
        ids = {n['id'] for n in current['nodes']}
        for node in hypotheses:
            links = [e for e in current['edges'] if e['from'] == node['id']]
            self.assertTrue(any(e['relation'] == 'supported_by' for e in links))
            self.assertTrue(all(e['to'] in ids for e in links))
            self.assertFalse(node['benefit_verified'])
        store.publish(current, original)
        self.assertEqual(store.snapshot(original)['state'], previous)
        self.assertEqual(store.load()[0], current)

    def test_fresh_hypotheses_share_budget_between_profiles(self):
        from learning import bound_working_graph
        state = empty_state()
        state['coverage'] = {'hypotheses': 8}
        for profile in ('one', 'two'):
            state['nodes'].append({'id': profile, 'kind': 'project'})
            for i in range(4):
                identity = profile+str(i)
                state['nodes'].append({'id': identity, 'kind': 'hypothesis', 'profile': profile,
                    'source': 'sample/source', 'commit': 'a'*40, 'mechanism': 'durable-state',
                    'decision': 'unreviewed', 'benefit_verified': False,
                    'integration_approved': False, 'idea': 'x'*600})
                state['edges'].append({'from': identity, 'relation': 'targets', 'to': profile})
        with patch('learning.MAX_BYTES', 3000):
            result = bound_working_graph(state, {n['id'] for n in state['nodes']})
        self.assertLessEqual(len(canonical(result)), 3000)
        self.assertEqual({n['profile'] for n in result['nodes'] if n['kind'] == 'hypothesis'}, {'one','two'})

    def test_node_limit_does_not_detach_older_evidence_before_bundle_selection(self):
        previous = empty_state()
        previous['nodes'] = [{'id': 'context'+str(i), 'kind': 'project', 'last_seen': '2025'}
                             for i in range(7998)] + [
            {'id': 'hypothesis', 'kind': 'hypothesis', 'last_seen': '2026', 'profile': 'one',
             'source': 'sample/source', 'commit': 'a'*40, 'mechanism': 'durable-state',
             'decision': 'unreviewed', 'benefit_verified': False, 'integration_approved': False},
            {'id': 'evidence', 'kind': 'evidence', 'last_seen': '2020'}]
        previous['edges'] = [{'from':'hypothesis','relation':'supported_by','to':'evidence'}]
        validate_state(previous)
        result = build_knowledge(previous, [{'id':'one'}], {}, [], [], NOW)
        self.assertLessEqual(len(result['nodes']), 8000)
        self.assertIn('hypothesis', {n['id'] for n in result['nodes']})
        self.assertIn('evidence', {n['id'] for n in result['nodes']})
        self.assertIn(previous['edges'][0], result['edges'])

    def test_bundle_that_cannot_fit_never_leaves_an_unsupported_hypothesis(self):
        from learning import bound_working_graph
        state = empty_state()
        state['coverage'] = {'hypotheses': 1}
        state['nodes'] = [{'id': 'e', 'kind': 'evidence', 'text': 'x'*5000},
            {'id': 'h', 'kind': 'hypothesis', 'profile': 'one', 'source': 'sample/source',
             'commit': 'a'*40, 'mechanism': 'durable-state', 'decision': 'unreviewed',
             'benefit_verified': False, 'integration_approved': False}]
        state['edges'] = [{'from':'h','relation':'supported_by','to':'e'}]
        with patch('learning.MAX_BYTES', 1000):
            result = bound_working_graph(state, {'h','e'})
        self.assertEqual(result['nodes'], [])
        self.assertEqual(result['edges'], [])
        self.assertEqual(result['retention']['omitted_nodes'], 2)
        self.assertEqual(result['coverage']['hypotheses'], 0)

    def test_adaptive_queue_prioritizes_unseen_without_erasing_older_work(self):
        previous = {'sample/old': {'observed_at': NOW.isoformat()}}
        ordered = adaptive_order(['sample/old','sample/new'], previous, {}, empty_state(), NOW)
        self.assertEqual(ordered, ['sample/new','sample/old'])

    def test_old_known_sources_cannot_be_starved_by_uncovered_recent_ones(self):
        previous = {'sample/known': {'observed_at':(NOW-dt.timedelta(days=2)).isoformat()},
                    'sample/recent': {'observed_at':(NOW-dt.timedelta(hours=2)).isoformat()}}
        graph = {**empty_state(), 'nodes':[{'id':'known','kind':'source','source':'sample/known'}]}
        result = adaptive_order(['sample/recent','sample/known'], previous, {}, graph, NOW)
        self.assertEqual(result[0], 'sample/known')

    def test_watchdog_detects_stale_heartbeat_and_failure(self):
        heartbeat = {'observed_at': (NOW-dt.timedelta(hours=2)).isoformat(), 'status':'running'}
        status = assess_health(heartbeat, {'last_run':NOW.isoformat()}, True, [], NOW)
        self.assertIn('collector_heartbeat_stale', status['alerts'])
        self.assertIn('collector_stuck_or_interrupted', status['alerts'])
        recent = {'observed_at': NOW.isoformat(), 'status':'saved'}
        status = assess_health(recent, {'last_run':NOW.isoformat()}, True,
                              [{'status':'completed','conclusion':'failure'}], NOW)
        self.assertIn('latest_collection_failed', status['alerts'])

    def test_waiting_quota_is_not_mistaken_for_stale_private_save(self):
        heartbeat = {'observed_at':NOW.isoformat(),'status':'waiting_for_quota'}
        self.assertEqual(assess_health(heartbeat, {}, True, [], NOW)['alerts'], [])

    def test_corrupted_graph_and_restoration_are_always_observable(self):
        heartbeat = {'observed_at':NOW.isoformat(),'status':'saved','recovery_performed':True}
        alerts = assess_health(heartbeat, {'last_run':NOW.isoformat()}, False, [], NOW)['alerts']
        self.assertIn('knowledge_recovered_requires_review', alerts)
        self.assertIn('knowledge_integrity_or_recovery_failure', alerts)

    def test_trial_detects_loss_duplication_and_contract_mismatch(self):
        result = evaluate({'kind':'durable-delivery','expected_ids':['a','b'],'observations':['a','a']})
        self.assertFalse(result['passed'])
        self.assertEqual(result['metrics']['lost'], 1)
        self.assertEqual(result['metrics']['duplicates'], 1)
        self.assertFalse(evaluate({'kind':'bounded-work','ceiling':2,'observations':[0,3,0]})['passed'])
        self.assertFalse(evaluate({'kind':'schema-contract','observations':[{'expected_valid':False,'actual_valid':True}]})['passed'])

    def test_full_private_persistence_promotes_a_valid_evidence_linked_graph(self):
        import harvest as h
        from test_harvest import FakeAPI
        profile = {**PROFILE, 'pillars': [{'id':'state', 'keywords':['terminal','agent'],
            'goal':'Resume work', 'acceptance':'No duplicate delivery'}]}
        api = FakeAPI()
        report, state, snapshots = h.harvest(api, {'profiles':[profile]}, pack_limit=1)
        vault = MemoryVault()
        def screened(ideas, *args):
            return ideas, {'status':'available','accepted':0,'quarantined':[]}
        with patch('semantic_filter.filter_or_quarantine', side_effect=screened):
            h.persist(vault, report, state, snapshots, [profile], memory=[], archive=True,
                      knowledge_context=(empty_state(), None))
        graph, pointer, _, degraded = KnowledgeStore(vault).load()
        self.assertFalse(degraded)
        self.assertIsNotNone(pointer)
        self.assertTrue(any(n['kind'] == 'project' for n in graph['nodes']))
        self.assertTrue(report['stats']['knowledge_generation_saved'])
        self.assertTrue(vault.read('data/collection-metrics.json')['last_run'])

    def test_isolated_trial_only_evaluates_data_and_never_verifies_benefit(self):
        result = run_isolated({'kind':'bounded-work','ceiling':2,'observations':[0,2,0]})
        self.assertTrue(result['passed'])
        self.assertFalse(result['benefit_verified'])
        with self.assertRaises(ValueError):
            run_isolated({'kind':'execute','command':'anything','observations':[]})


if __name__ == '__main__':
    unittest.main()
