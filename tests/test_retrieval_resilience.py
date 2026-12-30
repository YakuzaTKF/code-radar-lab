"""Regression cases for outages, bounded context and honest experiment comparisons."""
import copy
import datetime as dt
import hashlib
import json
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor

from library_eval import evaluate
from pilot import freeze, run, compare
from research_library import retrieve, validate_index
from semantic_filter import EmbeddingCache
from test_library import index, request, NOW


class RetrievalResilience(unittest.TestCase):
    def test_real_model_smoke_fixture_obeys_evidence_contract(self):
        from semantic_smoke import library_check
        class Encoder:
            def encode(self, texts):
                return [[1., 0.] for _ in texts]
        library_check(Encoder())

    def test_invalid_or_partial_semantic_output_really_falls_back(self):
        idx = index()
        other = copy.deepcopy(idx['cards'][0]); other['id'] = 'b'*20
        other['source'] = 'sample/other'
        for evidence in other['evidence']:
            evidence['url'] = evidence['url'].replace('sample/source', 'sample/other')
        idx['cards'].append(other)
        expected = [c['id'] for c in retrieve(idx, request(), now=NOW)['items']]
        for output in ([[1., 0.]], [[1., 0.], [1., 0.], [0., 0.]],
                       [[1., 0.], [float('nan'), 0.], [1., 0.]]):
            class Broken:
                def encode(self, texts):
                    return output
            result = retrieve(idx, request(), Broken(), now=NOW)
            self.assertEqual(result['retrieval_mode'], 'bm25_semantic_unavailable')
            self.assertEqual([c['id'] for c in result['items']], expected)
            self.assertTrue(all(c['retrieval']['similarity'] is None for c in result['items']))

    def test_identical_passages_do_not_consume_context_twice(self):
        idx = index(); duplicate = copy.deepcopy(idx['cards'][0]); duplicate['id'] = 'b'*20
        duplicate['title'] = 'Different proposal about the same exact source bytes'
        idx['cards'].append(duplicate)
        self.assertEqual(len(retrieve(idx, request(), now=NOW)['items']), 1)

    def test_secondary_passages_can_be_omitted_without_cutting_the_citation(self):
        idx = index(); card = idx['cards'][0]
        original = copy.deepcopy(card['evidence'][0])
        for n in range(2):
            extra = copy.deepcopy(original)
            extra['path'] = f'src/monitor_{n}.py'
            extra['url'] = extra['url'].replace(original['path'], extra['path'])
            extra['text'] = '# queue checkpoint status\n' + 'monitor_status = True\n'*60
            extra['excerpt_sha256'] = hashlib.sha256(extra['text'].encode()).hexdigest()
            extra['end_line'] = extra['start_line']+len(extra['text'].splitlines())-1
            card['evidence'].append(extra)
        full = retrieve(idx, request(max_chars=20000), now=NOW)
        budget = len(json.dumps(full, ensure_ascii=False))-500
        result = retrieve(idx, request(max_chars=budget, required_identifiers=['persist_checkpoint']), now=NOW)
        self.assertEqual(len(result['items']), 1)
        returned = result['items'][0]
        self.assertGreater(returned['context_evidence_omitted'], 0)
        self.assertIn(original, returned['evidence'])
        self.assertEqual(result['chars'], len(json.dumps(result, ensure_ascii=False)))
        self.assertLessEqual(result['chars'], budget)
        self.assertEqual(card['evidence'][0], original)
        self.assertEqual(len(card['evidence']), 3)

    def test_incorrect_end_line_is_rejected_instead_of_cited(self):
        idx = index(); idx['cards'][0]['evidence'][0]['end_line'] += 1
        with self.assertRaises(ValueError):
            validate_index(idx, 'one')

    def test_tight_context_keeps_the_best_semantic_passage(self):
        idx = index(); original = idx['cards'][0]['evidence'][0]
        for number in range(2):
            extra = copy.deepcopy(original)
            extra['path'] = f'src/alternative_{number}.py'
            extra['url'] = extra['url'].replace(original['path'], extra['path'])
            extra['text'] = ('best semantic explanation\n' if number else 'secondary unrelated passage\n')+'queue_checkpoint = True\n'*40
            extra['excerpt_sha256'] = hashlib.sha256(extra['text'].encode()).hexdigest()
            extra['end_line'] = extra['start_line']+len(extra['text'].splitlines())-1
            idx['cards'][0]['evidence'].append(extra)
        class Encoder:
            def encode(self, texts):
                return [[1., 0.] if text == 'restart interrupted workflow' or 'best semantic explanation' in text
                        else [0., 1.] for text in texts]
        req = request(question='restart interrupted workflow', max_chars=20000)
        single = copy.deepcopy(idx); single['cards'][0]['evidence'] = [single['cards'][0]['evidence'][-1]]
        budget = retrieve(single, req, Encoder(), now=NOW)['chars']+100
        result = retrieve(idx, {**req, 'max_chars': budget}, Encoder(), now=NOW)
        self.assertEqual(len(result['items']), 1)
        self.assertEqual(result['items'][0]['evidence'], single['cards'][0]['evidence'])


class BoundedEmbeddingTests(unittest.TestCase):
    def test_large_batch_preserves_all_results_and_duplicate_positions(self):
        cache = EmbeddingCache(max_items=3)
        texts = [str(i) for i in range(65)]+['0', '64']
        calls = []
        def encode(batch):
            calls.append(list(batch))
            return [[float(t), 1.] for t in batch]
        self.assertEqual(cache.encode(texts, encode), [[float(t), 1.] for t in texts])
        self.assertLessEqual(len(cache.values), 3)
        self.assertTrue(all(len(batch) <= 16 for batch in calls))
        self.assertEqual(sum(map(len, calls)), 65)

    def test_hits_are_reused_and_eviction_does_not_change_vectors(self):
        cache = EmbeddingCache(max_items=2); calls = []
        def encode(batch):
            calls.extend(batch)
            return [[float(t)] for t in batch]
        cache.encode(['1', '2'], encode)
        cache.encode(['1'], encode)
        cache.encode(['3'], encode)
        self.assertEqual(cache.encode(['1', '2'], encode), [[1.], [2.]])
        self.assertEqual(calls, ['1', '2', '3', '2'])
        self.assertLessEqual(len(cache.values), 2)

    def test_concurrent_identical_queries_share_cached_work(self):
        cache = EmbeddingCache(max_items=3); count = []
        barrier = threading.Barrier(2)
        def worker(_):
            barrier.wait(timeout=3)
            return cache.encode(['one', 'two'], lambda batch: count.extend(batch) or [[1., 0.] for _ in batch])
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(worker, range(2)))
        self.assertEqual(results[0], results[1])
        self.assertEqual(count, ['one', 'two'])

    def test_incomplete_batch_is_not_saved_as_a_success(self):
        cache = EmbeddingCache(max_items=2)
        with self.assertRaises(ValueError):
            cache.encode(['one', 'two'], lambda batch: [[1., 0.]])
        self.assertFalse(cache.values)


class HonestEvaluationTests(unittest.TestCase):
    def test_partial_historical_labels_cannot_look_like_complete_coverage(self):
        cases = [{'id': 'current', 'expected_ids': ['a'*20], 'request': request()},
                 {'id': 'missing', 'expected_ids': ['b'*20], 'request': request()}]
        report = evaluate(index(), cases, now=NOW)
        self.assertEqual(report['evaluation_status'], 'partially_comparable')
        self.assertEqual(report['comparable_case_count'], 1)
        self.assertEqual(report['comparable_case_fraction'], .5)
        self.assertEqual(report['cases'][1]['noncomparable_reasons'], ['expected_reference_missing'])

    def test_expired_or_out_of_scope_positive_labels_are_not_scored_as_misses(self):
        for moment, req, reason in [(NOW+dt.timedelta(days=31), request(), 'expected_reference_not_fresh'),
                                    (NOW, request(pillar='cache'), 'expected_reference_outside_pillar')]:
            report = evaluate(index(), [{'id': 'old', 'expected_ids': ['a'*20], 'request': req}], now=moment)
            self.assertEqual(report['evaluation_status'], 'no_comparable_cases')
            self.assertIsNone(report['mean_recall_at_k'])
            self.assertIn(reason, report['cases'][0]['noncomparable_reasons'])

    def test_duplicate_case_ids_do_not_inflate_sample_size(self):
        case = {'id': 'one', 'expected_ids': ['a'*20], 'request': request()}
        with self.assertRaises(ValueError):
            evaluate(index(), [case, case], now=NOW)

    def test_comparison_rejects_changed_labels_or_expired_comparable_cohort(self):
        idx = index()
        questions = [{'id': 'task', 'task_url': 'https://github.com/sample/consumer/issues/1', 'request': request()}]
        manifest = freeze(idx, questions)
        labels = {'manifest_digest': manifest['manifest_digest'], 'label_origin': 'agent_source_review',
                  'cases': [{'id': 'task', 'expected_ids': ['a'*20], 'rationale': 'Reviewed source passage for this test.'}]}
        baseline = run(idx, manifest, now=NOW, labels=labels)
        other = copy.deepcopy(labels); other['cases'][0]['expected_ids'] = []
        with self.assertRaisesRegex(ValueError, 'identical bound labels'):
            compare(baseline, run(idx, manifest, now=NOW, labels=other))
        with self.assertRaisesRegex(ValueError, 'identical comparable cases'):
            compare(baseline, run(idx, manifest, now=NOW+dt.timedelta(days=31), labels=labels))
