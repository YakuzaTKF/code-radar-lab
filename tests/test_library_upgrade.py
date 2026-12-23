import unittest
from test_library import index, request, fixture, NOW
from research_library import retrieve, build_index, section_passage
from library_eval import evaluate


class UpgradeTests(unittest.TestCase):
    def test_complete_function_avoids_unrelated_header_and_preserves_lines(self):
        p,c,s=fixture();doc=s['context_pack']['files'][0]
        doc['text']='# unrelated header\n'*100+doc['text']
        out=build_index(p,{'ideas':[c]},[s],now=NOW)['cards'][0]['evidence'][0]
        self.assertEqual(out['start_line'],110)
        self.assertEqual(out['context_kind'],'complete_python_function')
        self.assertTrue(out['text'].startswith('def persist_checkpoint'))
        self.assertEqual(out['end_line'],out['start_line']+len(out['text'].splitlines())-1)

    def test_partial_or_oversized_function_is_not_invented(self):
        self.assertIsNone(section_passage('    return persist_checkpoint(queue)\n','durable-state'))
        self.assertIsNone(section_passage('def queue_checkpoint():\n'+('    checkpoint = queue.pending\n'*100),'durable-state'))

    def test_required_symbols_match_actual_evidence_not_title(self):
        idx=index();idx['cards'][0]['title']='HyperNebulaCheckpoint2027'
        self.assertFalse(retrieve(idx,request(required_identifiers=['HyperNebulaCheckpoint2027']),now=NOW)['items'])
        self.assertTrue(retrieve(idx,request(required_identifiers=['persist_checkpoint']),now=NOW)['items'])
        with self.assertRaises(ValueError):retrieve(idx,request(required_identifiers='bad'),now=NOW)

    def test_missing_label_is_noncomparable_and_metrics_are_rank_aware(self):
        cases=[{'id':'yes','request':request(),'expected_ids':['a'*20]},
               {'id':'missing','request':request(),'expected_ids':['b'*20]},
               {'id':'no','request':request(required_identifiers=['UnknownQueue2027']),'expected_ids':[]}]
        out=evaluate(index(),cases,now=NOW)
        self.assertEqual(out['label_revision_mismatch_cases'],1)
        self.assertEqual(out['mrr_at_k'],1.)
        self.assertEqual(out['ndcg_at_k'],1.)
        self.assertEqual(out['false_acceptance_rate'],0.)
        self.assertGreaterEqual(out['p95_latency_ms'],out['p50_latency_ms'])


if __name__=='__main__':unittest.main()
