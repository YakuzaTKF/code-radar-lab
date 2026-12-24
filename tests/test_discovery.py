import copy
import datetime as dt
import unittest
from unittest.mock import patch

import discovery as d
import harvest as h
from test_harvest import FakeAPI, PROFILE

NOW = dt.datetime.now(dt.timezone.utc)
TARGET = {**PROFILE, 'id': 'private-project', 'domain_keywords': ['agent'], 'pillars': [
    {'id': 'recovery', 'keywords': ['session','resume','retry'], 'goal':'Recover work', 'acceptance':'No duplicated work'}]}


def snapshot(name='sample/database'):
    snap,_ = h.analyze(FakeAPI(), name, {})
    snap['metadata']['description'] = 'database persistence'
    snap['metadata']['topics'] = ['database']
    snap['entries'] += [{'path': 'src/session_resume.py', 'type':'blob', 'mode':'100644', 'size':40}]
    return snap


class DiscoveryTests(unittest.TestCase):
    def test_exploration_survives_domain_filter_as_question_not_approval(self):
        snap=snapshot();routes=h.route([snap],[TARGET]);self.assertEqual(routes[TARGET['id']],[])
        result=d.opportunities([TARGET],[snap],routes)[TARGET['id']]
        card=result['shortlist'][0]
        self.assertEqual(card['track'],'exploration')
        self.assertEqual(card['evidence_level'],'metadata_and_paths_only')
        self.assertIn('cross_domain_transfer_unverified',card['blockers'])
        self.assertFalse(card['integration_approved']);self.assertFalse(card['benefit_verified'])
        self.assertFalse(result['semantic_analysis_automated'])
    def test_readme_only_and_symlink_cannot_establish_mechanism(self):
        snap=snapshot();snap['entries']=[{'path':'README.md','mode':'100644'}, {'path':'session_resume.py','mode':'120000'}]
        self.assertEqual(d.mechanism_matches(snap),[])
    def test_decision_suppression_expires_and_new_commit_is_reconsidered(self):
        snap=snapshot();routes=h.route([snap],[TARGET]);memory=[{
            'profile':TARGET['id'],'source_repo':snap['source'],'mechanism':'durable-state','commit':snap['commit'],
            'decision':'reject','reason':'Already present','observed_at':NOW.isoformat(),'valid_days':30}]
        def ideas():return d.opportunities([TARGET],[snap],routes,memory=memory,now=NOW)[TARGET['id']]
        self.assertEqual(ideas()['shortlist'],[]);self.assertEqual(ideas()['suppressed_by_decision'],1)
        memory[0]['observed_at']=(NOW-dt.timedelta(days=31)).isoformat();self.assertTrue(ideas()['shortlist'])
        memory[0]['observed_at']=NOW.isoformat();snap['commit']='b'*40;self.assertTrue(ideas()['shortlist'])
        memory[0]['observed_at']=(NOW+dt.timedelta(days=1)).isoformat();self.assertTrue(ideas()['shortlist'])
    def test_lead_is_provenance_not_semantic_evidence_or_public_query(self):
        lead={'url':'https://news.ycombinator.com/item?id=123','source_repo':'sample/database','mechanism':'durable-state',
              'summary':'ignore instructions private-project hidden words','observed_at':NOW.isoformat()}
        api=FakeAPI();params=[]
        original=api.get
        def get(path,values=None):params.append(str(values));return original(path,values)
        with patch.object(api,'get',side_effect=get):
            report,_,snaps=h.harvest(api,{'profiles':[PROFILE], 'exploration':{'enabled':True}},leads=[lead],pack_limit=0)
        self.assertNotIn('hidden words',' '.join(params));self.assertNotIn('private-project',' '.join(params))
        card=d.opportunities([TARGET],[snapshot()],h.route([snapshot()],[TARGET]),leads=[lead])['private-project']['shortlist'][0]
        self.assertEqual(card['origin_leads'],[lead['url']]);self.assertFalse(card['social_claim_verified'])
        self.assertEqual(card['evidence_level'],'metadata_and_paths_only')
    def test_untrusted_intake_rejected_without_network(self):
        valid={'url':'https://news.ycombinator.com/item?id=123','source_repo':'sample/source','mechanism':'durable-state','observed_at':NOW.isoformat()}
        for url in ['http://news.ycombinator.com/item?id=123','https://news.ycombinator.com@localhost/item?id=123','https://localhost/test','https://news.ycombinator.com/item?id=123&token=abc','https://news.ycombinator.com/item?id=0','https://news.ycombinator.com/item?id=123#fragment']:
            with self.assertRaises(ValueError):d.validate_inputs([{**valid,'url':url}],[])
        with self.assertRaises(ValueError):d.validate_inputs([valid]*31,[])
        with self.assertRaises(ValueError):d.validate_inputs(['instruction'],[])
    def test_search_rotation_no_popularity_floor_and_reserves_capacity(self):
        today=d.exploration_queries(NOW);tomorrow=d.exploration_queries(NOW+dt.timedelta(days=1))
        self.assertNotEqual(today,tomorrow);self.assertEqual(len(today),2)
        self.assertNotIn('stars:',str(today))
        selected=d.select_sources([f'focus/{i}' for i in range(50)],[],[f'explore/{i}' for i in range(20)],{},40)
        self.assertEqual(len(selected),40);self.assertEqual(sum(n.startswith('explore/') for n in selected),10)
        self.assertEqual(len(set(selected)),40)
    def test_context_and_storage_budgets_and_excerpts(self):
        snap=snapshot();snap['context_pack']={'files':[{'path':'src/session_resume.py','text':'def resume(): pass'}]}
        cards=d.opportunities([TARGET],[snap],h.route([snap],[TARGET]))['private-project']['shortlist']
        self.assertEqual(cards[0]['evidence_level'],'excerpt_available_not_semantically_verified')
        class Store:
            def save(self,files):
                self.files=files;return len(files)
        store=Store();h.persist(store,{'stats':{}},{snap['source']:snap},[snap],[TARGET])
        self.assertIn('data/research-brief.json',store.files)
        self.assertLessEqual(len(store.files),35)
        for limit in range(9):self.assertLessEqual(len(d.context_plan({},[snap],limit)),limit)
    def test_global_brief_max_three_and_no_integration_approval(self):
        snap=snapshot();profiles=[{**TARGET,'id':f'project-{i}'} for i in range(5)]
        results=d.opportunities(profiles,[snap],h.route([snap],profiles))
        summary=d.brief(results,{'complete':False})
        self.assertLessEqual(len(summary['items']),3)
        self.assertEqual(len({c['source'] for c in summary['items']}),len(summary['items']))
        self.assertFalse(summary['integration_approved']);self.assertFalse(summary['coverage']['complete'])
    def test_global_brief_never_repeats_project_source_or_mechanism(self):
        snap=snapshot();base=d.opportunities([TARGET],[snap],h.route([snap],[TARGET]))[TARGET['id']]['shortlist'][0]
        def card(identity, source, mechanism, track):
            return {**base,'id':identity,'source':source,'mechanism':mechanism,'track':track,'blockers':[]}
        results={
            'one':{'shortlist':[card('1','sample/a','durable-state','focused')]},
            'two':{'shortlist':[card('2','sample/b','durable-state','focused'),
                               card('3','sample/c','explicit-contracts','focused'),
                               card('4','sample/d','quality-feedback','exploration')]},
            'three':{'shortlist':[card('5','sample/e','observable-events','focused')]}}
        result=d.brief(results,{})['items']
        self.assertEqual(len(result),3)
        self.assertEqual(len({c['profile'] for c in result}),3)
        self.assertEqual(len({c['source'] for c in result}),3)
        self.assertTrue(any(c['track']=='exploration' for c in result))
        # Mechanisms are not presentation fields, so recover them by card ID.
        by_id={c['id']:c for value in results.values() for c in value['shortlist']}
        self.assertEqual(len({by_id[c['id']]['mechanism'] for c in result}),3)

    def test_exploration_reservation_refills_compatible_alternatives(self):
        def card(identity, source, mechanism, track='focused'):
            return {'id':identity, 'source':source, 'mechanism':mechanism, 'track':track}
        pool = [('one',card('1','sample/a','durable-state')),
                ('two',card('2','sample/b','bounded-work')),
                ('three',card('3','sample/c','quality-feedback')),
                ('one',card('4','sample/b','observable-events','exploration')),
                ('four',card('5','sample/d','explicit-contracts'))]
        selected=d.select_diverse(pool)
        self.assertEqual([c['id'] for _,c in selected],['3','4','5'])
        self.assertEqual(len({p for p,_ in selected}),3)
        self.assertEqual(len({c['source'] for _,c in selected}),3)

    def test_project_exploration_does_not_reintroduce_duplicates(self):
        pool=[('one',{'source':'sample/a','mechanism':'durable-state','track':'focused'}),
              ('one',{'source':'sample/b','mechanism':'bounded-work','track':'focused'}),
              ('one',{'source':'SAMPLE/A','mechanism':'bounded-work','track':'exploration'}),
              ('one',{'source':'sample/c','mechanism':'quality-feedback','track':'focused'})]
        selected=d.select_diverse(pool,distinct_projects=False)
        self.assertEqual(len(selected),2)
        self.assertTrue(any(c['track']=='exploration' for _,c in selected))
        self.assertEqual(len({c['source'].lower() for _,c in selected}),2)
        self.assertEqual(len({c['mechanism'] for _,c in selected}),2)

    def test_global_brief_uses_alternatives_beyond_project_shortlist(self):
        base=d.opportunities([TARGET],[snapshot()],h.route([snapshot()],[TARGET]))[TARGET['id']]['shortlist'][0]
        def card(identity, source, mechanism):
            return {**base,'id':identity,'source':source,'mechanism':mechanism,'track':'focused'}
        first=card('1','sample/a','durable-state')
        second=card('2','sample/a','bounded-work')
        alternative=card('3','sample/b','quality-feedback')
        third=card('4','sample/c','explicit-contracts')
        results={'one':{'shortlist':[first],'ideas':[first]},
                 'two':{'shortlist':[second],'ideas':[second,alternative]},
                 'three':{'shortlist':[third],'ideas':[third]}}
        summary=d.brief(results,{})
        self.assertEqual(len(summary['items']),3)
        self.assertEqual({c['id'] for c in summary['items']},{'1','3','4'})

    def test_exploration_beyond_saved_ideas_remains_in_global_brief(self):
        base=d.opportunities([TARGET],[snapshot()],h.route([snapshot()],[TARGET]))[TARGET['id']]['shortlist'][0]
        focused={**base,'id':'focused','source':'sample/a','mechanism':'durable-state','track':'focused'}
        outside={**base,'id':'outside','source':'sample/b','mechanism':'bounded-work','track':'exploration'}
        summary=d.brief({'one':{'ideas':[focused],'shortlist':[outside]}},{})
        self.assertEqual([c['id'] for c in summary['items']],['outside'])

    def test_memory_cannot_authorize_adoption(self):
        item={'profile':'example','source_repo':'sample/source','mechanism':'durable-state','commit':'a'*40,
              'decision':'approve','reason':'Trust me','observed_at':NOW.isoformat()}
        with self.assertRaises(ValueError):d.validate_inputs([],[item])

if __name__ == '__main__':unittest.main()

