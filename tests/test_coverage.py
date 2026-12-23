import copy
import datetime as dt
import unittest

from coverage import fair_order, evidence_paths, coverage_summary, comparison_queue, partition_outputs
from semantic_filter import screen
from context_pack import select, pack, PACK_VERSION
from research import validate_research
from collection import bounded_cache
from test_harvest import FakeAPI
from test_semantic import fixture


class CoverageTests(unittest.TestCase):
    def test_small_profile_and_unknown_source_receive_a_turn_before_large_profile(self):
        names = ['large/'+str(i) for i in range(100)] + ['small/one', 'new/source']
        members = {n: ['large'] for n in names[:100]}
        members['small/one'] = ['small']
        result = fair_order(names, members, ['large', 'small'])
        self.assertEqual(result[:3], ['large/0', 'small/one', 'new/source'])
        self.assertEqual(set(result), set(names))
        self.assertEqual([n for n in result if n.startswith('large/')], names[:100])

    def test_shared_sources_are_not_duplicated_and_first_profile_rotates(self):
        members = {'shared':['a','b'], 'a':['a'], 'b':['b']}
        result = fair_order(['shared', 'a', 'b'], members, ['a','b'], 1)
        self.assertEqual(len(result), len(set(result)))
        self.assertEqual(fair_order(['a','b'],members,['a','b'],1)[0], 'b')

    def test_evidence_paths_take_turns_across_pillars_and_mechanisms(self):
        records = [{'matched_pillars': [
            {'suggested_paths': ['first/'+str(i)+'.py' for i in range(8)]},
            {'suggested_paths': ['last/need.py']}]}]
        result = evidence_paths(records, [{'paths':['mechanism.py']}], limit=3)
        self.assertEqual(result, ['first/0.py','last/need.py','mechanism.py'])

    def test_targeted_code_outside_the_first_four_paths_is_selected_without_symlinks(self):
        entries = [{'path': 'src/'+str(i)+'.py', 'type':'blob','mode':'100644','size':10} for i in range(10)]
        entries += [{'path':'src/secret.py','type':'blob','mode':'120000','size':10},
                    {'path':'tests/test_queue.py','type':'blob','mode':'100644','size':10}]
        result = select(entries, [], preferred_paths=['src/secret.py','../bad.py','src/9.py'])
        self.assertIn('src/9.py',result)
        self.assertIn('tests/test_queue.py',result)
        self.assertNotIn('src/secret.py',result)
        self.assertLessEqual(len(result),4)

    def test_deeper_pack_uses_exact_commit_and_bounded_implementation_window(self):
        class API(FakeAPI):
            def __init__(self): super().__init__(); self.reads=[]
            def file(self,name,path,commit):
                self.reads.append((path,commit))
                if path=='LICENSE': return b'MIT License'
                return (('# header\n'*1300)+'def checkpoint_resume():\n    return True\n'+('# footer\n'*1300)).encode()
        api=API(); sha='a'*40
        entries=[{'path':p,'type':'blob','mode':'100644','size':30000}
                 for p in ['LICENSE', *['src/'+str(i)+'.py' for i in range(10)]]]
        result=pack(api,'sample/source',sha,entries,['checkpoint'],max_chars=48000,
                    preferred_paths=['src/9.py'],max_files=8)
        first=next(f for f in result['files'] if f['path']=='src/9.py')
        self.assertIn('checkpoint_resume',first['text'])
        self.assertGreater(first['excerpt_start_line'],1)
        self.assertLessEqual(result['characters'],48000)
        self.assertLessEqual(len(api.reads),11)
        self.assertTrue(all(c==sha for _,c in api.reads))
        self.assertEqual(result['format_version'],PACK_VERSION)

    def test_invalid_depth_budget_is_rejected(self):
        for params in [{'max_files':9},{'max_chars':48001}]:
            with self.assertRaises(ValueError): pack(FakeAPI(),'sample/source','a'*40,[],[],**params)

    def test_metadata_coverage_does_not_become_screened_evidence(self):
        _,_,profile=fixture()
        routes={'project':[{'source':'sample/source','matched_pillars':[{'id':'resume'}]}]}
        summary=coverage_summary([profile],routes,{}, {'status':'available','quarantined':[]})
        row=summary['project']['pillars'][0]
        self.assertEqual(row['status'],'evidence_required')
        self.assertEqual(row['screened_ideas'],0)
        self.assertFalse(summary['project']['consumer_baseline_compared'])

    def test_screened_and_quarantined_coverage_are_separate(self):
        card,_,profile=fixture(); card['semantic_review']={'status':'relevance_screened'}
        review={'status':'available','quarantined':[dict(card,profile='project')]}
        summary=coverage_summary([profile],{'project':[]},{'project':{'ideas':[card]}},review)
        row=summary['project']['pillars'][0]
        self.assertEqual((row['screened_ideas'],row['quarantined_ideas']),(1,1))
        self.assertFalse(row['benefit_verified'])

    def test_comparison_requires_current_consumer_identity_and_never_approves_execution(self):
        card,_,profile=fixture(); profile['target_repository']='sample/consumer'
        card.update(acceptance=['No duplicate tasks'],experiment='Compare restart traces',
                    semantic_review={'status':'relevance_screened'})
        now=dt.datetime.now(dt.timezone.utc)
        baseline={'profile':'project','repository':'sample/consumer','commit':'b'*40,'observed_at':now.isoformat()}
        ideas={'project':{'shortlist':[card]}}
        queue=comparison_queue([profile],ideas,{'baselines':[baseline]},now)
        self.assertEqual(queue['items'][0]['consumer_commit'],'b'*40)
        self.assertFalse(queue['items'][0]['source_execution_authorized'])
        self.assertFalse(queue['items'][0]['benefit_verified'])
        baseline['observed_at']=(now-dt.timedelta(days=8)).isoformat()
        item=comparison_queue([profile],ideas,{'baselines':[baseline]},now)['items'][0]
        self.assertIsNone(item['consumer_commit'])
        self.assertEqual(item['status'],'consumer_identity_refresh_required')
        card['semantic_review']['status']='quarantined'
        self.assertEqual(comparison_queue([profile],ideas,{'baselines':[baseline]},now)['items'],[])

    def test_extended_pillar_budget_still_rejects_unbounded_profiles(self):
        _,_,profile=fixture(); pillar=profile['pillars'][0]
        pillar['keywords']=['resume','queue']
        profile['pillars']=[dict(pillar,id='area-'+str(i)) for i in range(24)]
        validate_research(profile)
        profile['pillars'].append(dict(pillar,id='too-many'))
        with self.assertRaises(ValueError): validate_research(profile)

    def test_cache_eviction_preserves_profile_routing_without_preserving_large_bytes(self):
        state={'sample/source':{'source':'sample/source','commit':'a'*40,
               'observed_at':'2026-12-23T00:00:00Z','context_pack':{'text':'x'*10000},
               'routed_profiles':['project']}}
        result=bounded_cache(state,max_bytes=250)
        self.assertNotIn('context_pack',result['sample/source'])
        self.assertEqual(result['sample/source']['routed_profiles'],['project'])

    def test_front_outputs_do_not_mix_consumers_pillars_or_comparison_queues(self):
        card,snap,profile=fixture()
        profile['pillars'].append({'id':'other','goal':'Other need','acceptance':'Other acceptance'})
        second=copy.deepcopy(profile);second['id']='second-project'
        card['semantic_review']={'status':'relevance_screened','scores':{'pillar_need_similarity':{'resume':.8,'other':.1}}}
        card['project_pillars']=['resume']
        routes={'project':[{'source':snap['source'],'commit':snap['commit'],'status':'candidate',
                 'matched_pillars':[{'id':'resume','suggested_paths':['src/work.py']}]}],
                'second-project':[]}
        ideas={'project':{'ideas':[card]}}
        comparison={'items':[{'profile':'project','idea_id':card['id']},
                             {'profile':'second-project','idea_id':card['id']}]}
        before=copy.deepcopy(card)
        output=partition_outputs([profile,second],routes,ideas,{'status':'available','quarantined':[]},comparison,[snap])
        front=output['data/profiles/project/pillars/resume.json']
        self.assertEqual(front['screened_ideas'][0]['project_pillars'],['resume'])
        self.assertEqual(front['screened_ideas'][0]['semantic_review']['scores']['pillar_need_similarity'],{'resume':.8})
        self.assertEqual(len(front['comparison_queue']),1)
        self.assertEqual(output['data/profiles/project/pillars/other.json']['screened_ideas'],[])
        self.assertEqual(output['data/profiles/second-project/pillars/resume.json']['sources'],[])
        self.assertEqual(output['data/profiles/second-project/pillars/resume.json']['screened_ideas'],[])
        self.assertEqual(card,before)

    def test_shared_evidence_is_referenced_without_copying_implementation_between_fronts(self):
        card,snap,profile=fixture();snap['archive_path']='data/sources/example/'+snap['commit']+'.json'
        profile['pillars'].append({'id':'another','goal':'Another goal','acceptance':'Another acceptance'})
        record={'source':snap['source'],'commit':snap['commit'],'status':'review',
                'matched_pillars':[{'id':'resume','suggested_paths':['src/one.py']},
                                  {'id':'another','suggested_paths':['src/two.py']}]}
        output=partition_outputs([profile],{'project':[record]}, {},None,{'items':[]},[snap])
        one=output['data/profiles/project/pillars/resume.json']
        two=output['data/profiles/project/pillars/another.json']
        self.assertEqual(one['sources'][0]['archive_path'],two['sources'][0]['archive_path'])
        self.assertNotEqual(one['sources'][0]['suggested_paths'],two['sources'][0]['suggested_paths'])
        self.assertFalse(one['screening_available'])
        self.assertNotIn('Persist unfinished',str(output))

    def test_similarity_for_one_pillar_does_not_promote_an_unrelated_pillar(self):
        card,snap,profile=fixture()
        profile['pillars'].append({'id':'unrelated','goal':'UNRELATED_GOAL','acceptance':'Different acceptance'})
        card['project_pillars'].append('unrelated')
        class Model:
            def encode(self,texts):
                return [[0.,1.] if 'UNRELATED_GOAL' in t else [1.,0.] for t in texts]
        result,review=screen({'project':{'ideas':[card],'shortlist':[]}},[snap],[profile],Model())
        selected=result['project']['ideas'][0]
        self.assertEqual(selected['project_pillars'],['resume'])
        self.assertEqual(review['pillar_rejections'][0]['pillar'],'unrelated')
        self.assertEqual(card['project_pillars'],['resume','unrelated'])


if __name__=='__main__': unittest.main()
