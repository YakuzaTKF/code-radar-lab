import copy
import json
import unittest
from unittest.mock import patch, MagicMock
import urllib.error

from diagnostics import validate_source, failure_record, SourceFormatError
from department import measurements
from semantic_filter import screen
from test_semantic import fixture
from test_harvest import FakeAPI, PROFILE
from radar import request_json, BudgetExhausted
import harvest as h


class DepartmentTests(unittest.TestCase):
    def test_malformed_source_is_isolated_and_retains_prior_evidence(self):
        class API(FakeAPI):
            def public_repo(self,name):
                data=super().public_repo(name)
                if name=='bad/source': data['topics']=None
                return data
        profile={**PROFILE,'seeds':['bad/source','sample/source']}
        prior={'bad/source':{'source':'bad/source','observed_at':'','archive_path':'data/old.json'}}
        report,state,snaps=h.harvest(API(),{'profiles':[profile]},previous=prior,pack_limit=0)
        self.assertEqual(len(snaps),1)
        self.assertFalse(report['stats']['complete'])
        self.assertEqual(state['bad/source']['archive_path'],'data/old.json')
        self.assertEqual(report['failures'][0]['error']['code'],'source_schema_invalid')

    def test_source_schema_rejects_null_dates_and_non_numeric_sizes(self):
        api=FakeAPI(); metadata=api.public_repo('sample/source')
        for meta,entries in [({**metadata,'pushed_at':None},[]),
                             (metadata,[{'path':'src/a.py','type':'blob','size':None}])]:
            with self.assertRaises(SourceFormatError):validate_source(meta,entries,'a'*40)

    def test_failure_diagnostics_never_serialize_exception_values(self):
        try: raise KeyError('hidden/repo TOKEN SECRET /private/path')
        except KeyError as error: result=failure_record(error,'public_discovery')
        raw=json.dumps(result)
        for secret in ['hidden/repo','TOKEN','SECRET','/private/path']:self.assertNotIn(secret,raw)
        self.assertEqual(result['code'],'missing_field')

    def test_knowledge_integrity_has_a_safe_diagnostic_without_exception_values(self):
        from knowledge_store import KnowledgeIntegrityError
        result = failure_record(KnowledgeIntegrityError('hidden/repo SECRET'), 'private_storage_write')
        self.assertEqual(result['kind'], 'KnowledgeIntegrityError')
        self.assertEqual(result['code'], 'knowledge_integrity_invalid')
        self.assertNotIn('SECRET', json.dumps(result))
        self.assertNotIn('hidden/repo', json.dumps(result))

    def test_network_reads_retry_and_every_attempt_consumes_budget(self):
        response=MagicMock();response.__enter__.return_value.read.return_value=b'{}'
        opener=MagicMock();opener.open.side_effect=[urllib.error.URLError('transient'),response]
        reservations=[]
        with patch('radar.urllib.request.build_opener',return_value=opener),patch('radar.time.sleep'):
            self.assertEqual(request_json('api.github.com','/test',before_request=reservations.append),{})
        self.assertEqual(reservations,['/test','/test'])
        def exhausted(path):raise BudgetExhausted()
        with patch('radar.urllib.request.build_opener',return_value=opener):
            with self.assertRaises(BudgetExhausted):request_json('api.github.com','/test',before_request=exhausted)
        self.assertEqual(opener.open.call_count,2)

    def test_disjoint_passages_cannot_jointly_approve_an_idea(self):
        card,snap,profile=fixture()
        snap['context_pack']['files'][0]['text']='NEED checkpoint resume '+('alpha '*67)+'MECHANISM '+('beta '*69)
        class SplitEncoder:
            def encode(self,texts):
                return [[1.,0.] if t.startswith(('NEED','Resume')) else [0.,1.] for t in texts]
        _,review=screen({'project':{'ideas':[card],'shortlist':[]}},[snap],[profile],SplitEncoder())
        self.assertEqual(review['accepted'],0)
        self.assertIn('joint_passage_relevance_not_demonstrated',review['quarantined'][0]['semantic_review']['reasons'])

    def test_issue_template_and_ambiguous_memory_name_are_not_implementation_proof(self):
        from test_semantic import Encoder
        for path,text in [('.github/ISSUE_TEMPLATE/bug_report.yml','checkpoint resume '+('text '*30)),
                          ('src/locale-memory.tsx','localStorage.setItem("locale", lang);'+(' // language preference'*8))]:
            card,snap,profile=fixture()
            doc=snap['context_pack']['files'][0];doc['path']=path;doc['text']=text
            _,review=screen({'project':{'ideas':[card],'shortlist':[]}},[snap],[profile],Encoder())
            self.assertEqual(review['accepted'],0)

    def test_measured_yield_is_not_accuracy_and_tasks_do_not_cross_profiles(self):
        stats={'analyzed':5,'discovered':10,'core_api_requests':100,'new_context_packs':2}
        coverage={p:{'pillars':[{'id':'front','sources_routed':1,'screened_ideas':0}]} for p in ['one','two']}
        outputs=measurements(stats,coverage,{},None,{'items':[]})
        m=outputs['data/research-measurements.json']
        self.assertEqual(m['source_analysis_completion_rate'],.5)
        self.assertEqual(m['new_contexts_per_100_core_requests'],2)
        self.assertIsNone(m['precision']);self.assertIsNone(m['recall'])
        self.assertIsNone(m['screening_acceptance_rate'])
        for profile in coverage:
            file=outputs['data/profiles/'+profile+'/research-next-actions.json']
            self.assertTrue(all(t['profile']==profile for t in file['tasks']))
            self.assertEqual(file['tasks'][0]['kind'],'strengthen_evidence')
            self.assertFalse(file['product_benefit_verified'])


if __name__=='__main__':unittest.main()
