import unittest
from unittest.mock import patch
from vault_store import StorageHTTP
from radar import SourceError
import test_harvest


class StorageReconciliationTests(unittest.TestCase):
    def vault(self):return test_harvest.VaultTests().make()
    def first(self):
        return [{'object':{'sha':'head'}},{'tree':{'sha':'base'}},{'sha':'tree'},{'sha':'candidate'},StorageHTTP(422)]

    def test_ref_rejection_after_applied_commit_is_reconciled_without_replay(self):
        vault=self.vault()
        with patch.object(vault,'call',side_effect=self.first()+[{'object':{'sha':'candidate'}}]) as calls:
            self.assertEqual(vault.save({'data/new.json':{}}),1)
        self.assertEqual(sum(c.args[0]=='PATCH' for c in calls.call_args_list),1)

    def test_disjoint_new_head_rebases_once_without_force(self):
        vault=self.vault()
        before={'tree':[{'path':'data/other.json','sha':'old','mode':'100644','type':'blob'}]}
        after={'tree':[{'path':'data/other.json','sha':'changed','mode':'100644','type':'blob'}]}
        replies=self.first()+[{'object':{'sha':'fresh'}},{'tree':{'sha':'fresh-tree'}},before,after,
                              {'sha':'rebased-tree'},{'sha':'rebased-commit'},{}]
        with patch.object(vault,'call',side_effect=replies) as calls:
            self.assertEqual(vault.save({'data/new.json':{}}),1)
        commits=[c.args[2] for c in calls.call_args_list if c.args[0]=='POST' and c.args[1].endswith('/git/commits')]
        self.assertEqual(commits[-1]['parents'],['fresh'])
        self.assertTrue(all(c.args[2]['force'] is False for c in calls.call_args_list if c.args[0]=='PATCH'))

    def test_overlapping_or_truncated_tree_still_blocks_rebase(self):
        for kind in ['overlap','truncated']:
            before={'tree':[{'path':'data/new.json','sha':'old','mode':'100644','type':'blob'}]}
            after={'tree':[{'path':'data/new.json','sha':'changed','mode':'100644','type':'blob'}]}
            if kind=='truncated':after['truncated']=True
            vault=self.vault()
            with patch.object(vault,'call',side_effect=self.first()+[{'object':{'sha':'fresh'}},{'tree':{'sha':'fresh-tree'}},before,after]) as calls:
                with self.assertRaises(SourceError):vault.save({'data/new.json':{}})
            self.assertEqual(sum(c.args[0]=='PATCH' for c in calls.call_args_list),1)

    def test_explicit_revision_guard_is_never_relaxed(self):
        vault=self.vault()
        with patch.object(vault,'call',side_effect=self.first()+[{'object':{'sha':'fresh'}}]) as calls:
            with self.assertRaises(StorageHTTP):vault.save({'data/new.json':{}},expected_head='head')
        self.assertEqual(sum(c.args[0]=='PATCH' for c in calls.call_args_list),1)
