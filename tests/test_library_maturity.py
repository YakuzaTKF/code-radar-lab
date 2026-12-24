import copy
import datetime as dt
import unittest
from test_library import fixture,index,request,NOW
from library_maturity import validate_targets,targeted_order,library_health,task_questions
from research_library import build_index


class MaturityTests(unittest.TestCase):
    def target(self):
        return {'profile':'one','pillar':'resume','source':'sample/source',
                'paths':['src/checkpoint.py'],'observed_at':NOW.isoformat()}

    def test_targets_reject_unknown_front_unsafe_path_and_oversized_input(self):
        p,_,_=fixture()
        for changes in [{'profile':'other'},{'pillar':'other'},{'paths':['../escape.py']},{'source':'invalid'}]:
            with self.assertRaises(ValueError):validate_targets({'targets':[{**self.target(),**changes}]},[p],NOW)
        with self.assertRaises(ValueError):validate_targets({'targets':[self.target()]*101},[p],NOW)

    def test_expired_targets_do_not_remain_permanent_priority(self):
        p,_,_=fixture()
        self.assertFalse(validate_targets({'targets':[self.target()]},[p],NOW+dt.timedelta(days=31)))
        self.assertFalse(validate_targets({'targets':[self.target()]},[p],NOW-dt.timedelta(seconds=1)))

    def test_gap_lane_is_bounded_and_does_not_refresh_recent_source(self):
        names=['sample/other','sample/source'];t=self.target()
        self.assertEqual(targeted_order(names,[t],{}, {},NOW)[0],'sample/source')
        self.assertEqual(targeted_order(names,[t],{'one':index()}, {},NOW),names)
        recent={'sample/source':{'observed_at':NOW.isoformat()}}
        self.assertEqual(targeted_order(names,[t],{},recent,NOW),names)
        self.assertEqual(len(targeted_order(names,[t],{}, {},NOW)),len(names))

    def test_new_path_request_can_deepen_recent_analysis_once(self):
        names=['sample/other','sample/source'];target=self.target()
        previous={'sample/source':{'observed_at':(NOW-dt.timedelta(minutes=5)).isoformat(),
                                  'context_pack':{'files':[{'path':'src/other.py'}]}}}
        self.assertEqual(targeted_order(names,[target],{},previous,NOW)[0],'sample/source')
        previous['sample/source']['observed_at']=NOW.isoformat()
        self.assertEqual(targeted_order(names,[target],{},previous,NOW),names)
        previous['sample/source']['observed_at']=(NOW-dt.timedelta(minutes=5)).isoformat()
        previous['sample/source']['context_pack']['files'].append({'path':'src/checkpoint.py'})
        self.assertEqual(targeted_order(names,[target],{},previous,NOW),names)

    def test_cumulative_health_does_not_confuse_empty_round_with_empty_library(self):
        out=library_health(index(),[],NOW)
        self.assertEqual(out['pillars'][0]['references'],1)
        self.assertEqual(out['pillars'][1]['references'],0)
        self.assertEqual(out['checked_cards'],0)
        self.assertEqual(out['citation_audit'][0]['status'],'retained_archive_not_rechecked_this_run')

    def test_expired_cards_do_not_count_as_coverage(self):
        self.assertFalse(any(p['references'] for p in library_health(index(),[],NOW+dt.timedelta(days=31))['pillars']))

    def test_archive_audit_detects_text_not_matching_original_file(self):
        p,c,s=fixture();idx=build_index(p,{'ideas':[c]},[s],now=NOW)
        self.assertEqual(library_health(idx,[s],NOW)['citation_mismatches'],0)
        s['context_pack']['files'][0]['text']='different archived content'
        self.assertEqual(library_health(idx,[s],NOW)['citation_mismatches'],1)

    def test_archive_audit_does_not_accept_another_revision(self):
        p,c,s=fixture();idx=build_index(p,{'ideas':[c]},[s],now=NOW);s['commit']='b'*40
        self.assertEqual(library_health(idx,[s],NOW)['checked_cards'],0)

    def test_real_task_observation_does_not_invent_labels_or_benefit(self):
        doc={'profile':'one','questions':[{'id':'task-1','task_url':'https://github.com/sample/consumer/issues/1','request':request()}]}
        out=task_questions(index(),doc,now=NOW)
        self.assertEqual(out['cases'][0]['returned'],1)
        self.assertFalse(out['cases'][0]['labels_available'])
        self.assertIsNone(out['precision']);self.assertIsNone(out['ai_task_benefit'])

    def test_real_task_questions_cannot_use_another_consumer_or_pillar(self):
        for url,req in [('https://github.com/other/product/issues/1',request()),
                        ('https://github.com/sample/consumer/issues/1',request(pillar='wrong'))]:
            with self.assertRaises(ValueError):task_questions(index(),{'profile':'one','questions':[{
                'id':'task-1','task_url':url,'request':req}]},now=NOW)


if __name__=='__main__':unittest.main()
