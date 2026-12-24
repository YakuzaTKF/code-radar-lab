import unittest
from harvest import ci_evidence


class CIEvidenceTests(unittest.TestCase):
    def test_paginated_checks_find_failure_beyond_first_page_at_exact_commit(self):
        class API:
            def get(self,path,params):
                assert '/commits/'+'a'*40+'/check-runs' in path
                assert params['per_page']==100
                return {'total_count':151,'check_runs':[{'status':'completed','conclusion':'success'}]*100} if params['page']==1 else {
                    'total_count':151,'check_runs':[{'status':'completed','conclusion':'success'}]*50+[{'status':'completed','conclusion':'failure'}]}
        out=ci_evidence(API(),'sample/source','a'*40)
        self.assertEqual(out['reported'],151);self.assertEqual(out['failed'],1);self.assertFalse(out['limited'])

    def test_pagination_is_bounded_and_incomplete_evidence_stays_limited(self):
        class API:
            calls=0
            def get(self,path,params):
                self.calls+=1
                return {'total_count':500,'check_runs':[{'status':'completed','conclusion':'success'}]*100}
        api=API();out=ci_evidence(api,'sample/source','a'*40)
        self.assertEqual(api.calls,3);self.assertEqual(out['reported'],300);self.assertTrue(out['limited'])

    def test_empty_page_cannot_hide_missing_checks(self):
        class API:
            def get(self,path,params):return {'total_count':20,'check_runs':[]}
        self.assertTrue(ci_evidence(API(),'sample/source','a'*40)['limited'])


if __name__=='__main__':unittest.main()
