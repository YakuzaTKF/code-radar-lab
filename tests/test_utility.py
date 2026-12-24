import copy
import hashlib
import unittest
from context_pack import select
from discovery import mechanism_matches
from library_maturity import targeted_order,task_questions
from research_library import retrieve,digest
from test_library import fixture,index,request,NOW


class UtilityTests(unittest.TestCase):
    def evidence_snapshot(self):
        commit='a'*40;path='src/engine.py'
        code='def worker(queue):\n    checkpoint = queue.persist()\n    queue.limit = 4\n    return queue.resume(checkpoint)\n'
        paths=[*(f'.github/workflows/session_resume_{i}.yml' for i in range(5)),path,'tests/test_session_resume.py']
        return {'source':'sample/source','commit':commit,'metadata':{},
            'entries':[{'path':p,'type':'blob','mode':'100644'} for p in paths],
            'context_pack':{'commit':commit,'files':[{'path':path,'text':code,
                'sha256':hashlib.sha256(code.encode()).hexdigest(),
                'source_url':f'https://github.com/sample/source/blob/{commit}/{path}'}]}}

    def test_actual_code_is_not_lost_behind_first_four_workflow_paths(self):
        snap=self.evidence_snapshot()
        result={m['id']:m for m in mechanism_matches(snap)}
        self.assertEqual(result['durable-state']['paths'],['src/engine.py'])
        self.assertIn('src/engine.py',result['bounded-work']['paths'])

    def test_wrong_commit_or_external_url_cannot_supply_code_anchors(self):
        for kind in ('commit','url'):
            snap=self.evidence_snapshot()
            if kind=='commit':snap['context_pack']['commit']='b'*40
            else:snap['context_pack']['files'][0]['source_url']='https://other.invalid/engine.py'
            self.assertNotIn('durable-state',{m['id'] for m in mechanism_matches(snap)})

    def test_test_source_cannot_promote_an_implementation(self):
        snap=self.evidence_snapshot();doc=snap['context_pack']['files'][0]
        path='tests/test_session_resume.py';doc['path']=path
        doc['source_url']=f'https://github.com/sample/source/blob/{snap["commit"]}/{path}'
        self.assertNotIn('durable-state',{m['id'] for m in mechanism_matches(snap)})

    def test_normal_selection_prioritizes_implementation_over_config_and_keeps_test(self):
        entries=[{'path':p,'type':'blob','mode':'100644','size':100} for p in
            ['.github/ISSUE_TEMPLATE/download_retry.yml','src/engine.py','tests/test_engine.py']]
        self.assertEqual(select(entries,['download','retry'],limit=2),['src/engine.py','tests/test_engine.py'])

    def test_query_diagnoses_empty_front_missing_api_and_unmatched_question(self):
        idx=index()
        self.assertEqual(retrieve(idx,request(pillar='cache'),now=NOW)['diagnostic']['reason'],'no_fresh_references_in_pillar')
        self.assertEqual(retrieve(idx,request(required_identifiers=['MissingAPI']),now=NOW)['diagnostic']['reason'],'required_identifiers_missing')
        self.assertEqual(retrieve(idx,request(question='unrelatedxyz'),now=NOW)['diagnostic']['reason'],'no_matching_passage')

    def test_unanswered_task_prioritizes_a_front_even_with_existing_cards(self):
        idx=index();target={'profile':'one','pillar':'resume','source':'sample/source'}
        doc={'profile':'one','corpus_digest':digest(idx),'cases':[{'pillar':'resume','status':'insufficient_evidence'}]}
        names=['sample/other','sample/source']
        self.assertEqual(targeted_order(names,[target],{'one':idx},{},NOW,task_evaluations={'one':doc})[0],'sample/source')
        doc['corpus_digest']='stale'
        self.assertEqual(targeted_order(names,[target],{'one':idx},{},NOW,task_evaluations={'one':doc}),names)

    def test_task_diagnoses_stay_scoped_and_do_not_invent_quality_labels(self):
        doc={'profile':'one','questions':[{'id':'case','task_url':'https://github.com/sample/consumer/issues/1',
             'request':request(pillar='cache')}]}
        out=task_questions(index(),doc,now=NOW)
        self.assertEqual(out['unanswered_pillars'],['cache'])
        self.assertEqual(out['cases'][0]['diagnostic']['reason'],'no_fresh_references_in_pillar')
        self.assertIsNone(out['precision']);self.assertIsNone(out['ai_task_benefit'])

    def test_generated_project_goal_does_not_create_lexical_evidence(self):
        idx=index();idx['cards'][0]['title']='UniqueManufacturedClaim'
        idx['cards'][0]['need']=['UniqueManufacturedClaim']
        out=retrieve(idx,request(question='UniqueManufacturedClaim'),now=NOW)
        self.assertFalse(out['items']);self.assertEqual(out['diagnostic']['reason'],'no_matching_passage')

    def test_embedded_and_upstream_specific_test_paths_are_not_implementation(self):
        from context_pack import implementation_document
        for path in ['src/session_end_tests.rs','testing/fixture.py','t/unit/test_queues.py']:
            self.assertFalse(implementation_document(path,'durable-state'))

    def test_task_budget_keeps_new_source_and_does_not_promote_failed_ci(self):
        from discovery import opportunities
        from harvest import route
        profile={'id':'one','keywords':['agent','terminal'],'domain_keywords':['agent'],
            'seeds':[],'queries':[],'pillars':[
                {'id':'resume','keywords':['session','resume'],'goal':'Recover tasks','acceptance':'No duplicate'},
                {'id':'verify','keywords':['workflow','dependency'],'goal':'Select tests','acceptance':'Preserve full tests'}]}
        snapshots=[]
        for i in range(30):
            s=self.evidence_snapshot();s['source']=f'aaa/source{i}';s['metadata']={'description':'agent terminal','license':{'spdx_id':'MIT'}}
            s['ci_evidence']={'success':1,'failed':0,'pending':0,'limited':False}
            for f in s['context_pack']['files']:f['source_url']=f"https://github.com/{s['source']}/blob/{s['commit']}/{f['path']}"
            snapshots.append(s)
        new=self.evidence_snapshot();new['source']='zzz/framework';new['metadata']={'description':'testing framework','license':{'spdx_id':'MIT'}}
        new['ci_evidence']={'success':1,'failed':0,'pending':0,'limited':False}
        doc=new['context_pack']['files'][0];doc['text']='def select_fixture_tests(collect):\n    dependency = collect.fixture()\n    return dependency\n'
        doc['source_url']=f"https://github.com/{new['source']}/blob/{new['commit']}/{doc['path']}"
        snapshots.append(new)
        for s in snapshots:s['metadata']['pushed_at']=NOW.isoformat()
        def selected():
            return opportunities([profile],snapshots,route(snapshots,[profile]),priority_pillars={'one':{'verify'}},priority_sources={'one':{'zzz/framework'}})['one']['ideas']
        self.assertTrue(any(c['source']=='zzz/framework' and c['mechanism']=='test-isolation' for c in selected()))
        self.assertLessEqual(len(selected()),24)
        new['ci_evidence']['failed']=1
        self.assertFalse(any(c['source']=='zzz/framework' for c in selected()))

    def test_large_python_file_yields_complete_real_function_instead_of_imports(self):
        from context_pack import pack
        from research_library import section_passage
        from test_harvest import FakeAPI
        api=FakeAPI();original=api.file
        function='    def resume_queue(self, checkpoint):\n        pending = self.persist(checkpoint)\n        return self.resume(pending)\n'
        source='# unrelated header\n'*800+'class Worker:\n'+function
        api.file=lambda name,path,commit:source.encode() if path.endswith('.py') else original(name,path,commit)
        entries=[{'path':p,'type':'blob','mode':'100644','size':len(source)} for p in ['LICENSE','src/engine.py']]
        context=pack(api,'sample/source','a'*40,entries,['persist','resume','checkpoint'])
        doc=next(f for f in context['files'] if f['path']=='src/engine.py')
        self.assertEqual(doc['text'],function);self.assertEqual(doc['excerpt_start_line'],802)
        self.assertEqual(doc['sha256'],hashlib.sha256(source.encode()).hexdigest())
        self.assertEqual(section_passage(doc['text'],'durable-state'),(0,function))


if __name__=='__main__':unittest.main()
