import hashlib
import unittest
from license_policy import resolve_license,validate_license_evidence,reference_terms
from test_semantic import fixture,Encoder
from semantic_filter import screen


class LicenseTests(unittest.TestCase):
    def test_reviewed_notice_requires_exact_bytes_at_current_commit(self):
        class API:
            def file(self,name,path,commit):
                assert commit=='a'*40
                return b'reviewed notice'
        row={'source':'sample/source','path':'LICENSE','sha256':hashlib.sha256(b'reviewed notice').hexdigest(),'spdx_id':'MIT'}
        proof=validate_license_evidence({'evidence':[row]})
        out=resolve_license(API(),'sample/source','a'*40,{'license':{'spdx_id':'NOASSERTION'}},proof)
        self.assertEqual(out['license']['spdx_id'],'MIT')
        row['sha256']='b'*64
        out=resolve_license(API(),'sample/source','a'*40,{'license':{'spdx_id':'NOASSERTION'}},[row])
        self.assertEqual(out['license']['spdx_id'],'NOASSERTION')

    def test_unknown_or_conflicting_known_license_is_not_overridden(self):
        class API:
            def file(self,*args):raise AssertionError('must not fetch')
        meta={'license':{'spdx_id':'PolyForm-Noncommercial-1.0.0'}}
        self.assertEqual(resolve_license(API(),'sample/source','a'*40,meta,[]),meta)
        with self.assertRaises(ValueError):validate_license_evidence({'evidence':[{'source':'sample/source','path':'../LICENSE','sha256':'a'*64,'spdx_id':'MIT'}]})

    def test_known_copyleft_reference_can_be_screened_without_adoption_approval(self):
        c,s,p=fixture();c['blockers']=['reference_only_license_review'];s['metadata']={'license':{'spdx_id':'MPL-2.0'}}
        out,review=screen({'project':{'ideas':[c],'shortlist':[]}},[s],[p],Encoder())
        self.assertEqual(review['accepted'],1)
        self.assertIn('reference_only_license_review',out['project']['ideas'][0]['blockers'])
        self.assertFalse(reference_terms('MPL-2.0')['integration_approved'])

    def test_private_research_keeps_distribution_and_network_conditions(self):
        terms=reference_terms('AGPL-3.0-or-later')
        self.assertTrue(terms['recognized'])
        self.assertIn('network_service_source_obligations_when_applicable',terms['conditions'])
        self.assertTrue(terms['private_repository_does_not_erase_license_conditions'])
        self.assertFalse(reference_terms(None)['recognized'])


if __name__=='__main__':unittest.main()
