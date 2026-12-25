import contextlib
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from storage_identity import main, resolve_target, verify_installation
from radar import SourceError


class StorageIdentityTests(unittest.TestCase):
    def test_target_remains_same_owner_and_separate_from_public_source(self):
        self.assertEqual(resolve_target('owner/private-data', 'owner/public-engine'), ('owner', 'private-data'))
        for target in ('other/private-data', 'owner/public-engine', 'owner/private\nrepo',
                       'owner/private/repo', 'https://host/owner/repo', '', None):
            with self.subTest(target=target), self.assertRaises(ValueError):
                resolve_target(target, 'owner/public-engine')

    def test_app_token_must_be_restricted_to_exactly_one_private_destination(self):
        valid = {'total_count': 1, 'repositories': [{'full_name': 'owner/private-data', 'private': True}]}
        verify_installation(valid, 'owner/private-data')
        for document in (None, [], {}, {'total_count': True, 'repositories': valid['repositories']},
                         {**valid, 'total_count': 2}, {**valid, 'repositories': []},
                         {**valid, 'repositories': valid['repositories'] * 2},
                         {**valid, 'repositories': [{'full_name': 'owner/other', 'private': True}]},
                         {**valid, 'repositories': [{'full_name': 'owner/private-data', 'private': False}]}):
            with self.subTest(document=document), self.assertRaises(ValueError):
                verify_installation(document, 'owner/private-data')

    def test_resolve_masks_leaf_before_writing_action_outputs(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'output'
            stdout = io.StringIO()
            with patch.dict(os.environ, {'VAULT_REPOSITORY': 'owner/private-data',
                            'GITHUB_REPOSITORY': 'owner/public-engine', 'GITHUB_OUTPUT': str(output)}, clear=True), \
                    patch('sys.argv', ['storage_identity', 'resolve']), contextlib.redirect_stdout(stdout):
                self.assertEqual(main(), 0)
            self.assertEqual(stdout.getvalue(), '::add-mask::private-data\n')
            self.assertEqual(output.read_text(), 'owner=owner\nrepository=private-data\n')

    def test_verify_uses_installation_endpoint_and_private_revision_without_writes(self):
        stdout = io.StringIO()
        with patch.dict(os.environ, {'VAULT_REPOSITORY': 'owner/private-data',
                        'GITHUB_REPOSITORY': 'owner/public-engine', 'VAULT_TOKEN': 'disposable-fixture'}, clear=True), \
                patch('sys.argv', ['storage_identity', 'verify']), patch('storage_identity.GitHub') as client, \
                patch('storage_identity.Vault') as vault, contextlib.redirect_stdout(stdout):
            client.return_value.get.return_value = {'total_count': 1, 'repositories': [
                {'full_name': 'owner/private-data', 'private': True}]}
            vault.return_value.revision.return_value = 'a' * 40
            self.assertEqual(main(), 0)
            client.return_value.get.assert_called_once_with('/installation/repositories', {'per_page': 2})
            vault.return_value.save.assert_not_called()
        self.assertNotIn('private-data', stdout.getvalue())
        self.assertNotIn('disposable-fixture', stdout.getvalue())

    def test_missing_app_token_fails_without_reading_or_falling_back_to_old_pat(self):
        error = io.StringIO()
        with patch.dict(os.environ, {'VAULT_REPOSITORY': 'owner/private-data',
                        'GITHUB_REPOSITORY': 'owner/public-engine', 'OLD_PAT': 'do-not-use'}, clear=True), \
                patch('sys.argv', ['storage_identity', 'verify']), patch('storage_identity.GitHub') as client, \
                contextlib.redirect_stderr(error):
            self.assertEqual(main(), 2)
            client.assert_not_called()
        self.assertNotIn('private-data', error.getvalue())
        self.assertNotIn('do-not-use', error.getvalue())

    def test_invalid_target_never_becomes_an_output_or_error_payload(self):
        output, error = io.StringIO(), io.StringIO()
        with patch.dict(os.environ, {'VAULT_REPOSITORY': 'other/private-target',
                        'GITHUB_REPOSITORY': 'owner/public-engine'}, clear=True), \
                patch('sys.argv', ['storage_identity', 'resolve']), \
                contextlib.redirect_stdout(output), contextlib.redirect_stderr(error):
            self.assertEqual(main(), 2)
        self.assertEqual(output.getvalue(), '')
        self.assertNotIn('private-target', error.getvalue())

    def test_provider_error_is_sanitized_and_never_falls_back(self):
        error = io.StringIO()
        with patch.dict(os.environ, {'VAULT_REPOSITORY': 'owner/private-data',
                        'GITHUB_REPOSITORY': 'owner/public-engine', 'VAULT_TOKEN': 'fixture'}, clear=True), \
                patch('sys.argv', ['storage_identity', 'verify']), patch('storage_identity.GitHub') as client, \
                patch('storage_identity.Vault') as vault, contextlib.redirect_stderr(error):
            client.return_value.get.side_effect = SourceError('private provider response')
            self.assertEqual(main(), 2)
            vault.assert_not_called()
        self.assertNotIn('private provider response', error.getvalue())

    def test_all_storage_workflows_mint_scoped_tokens_without_pat_references(self):
        workflows = Path(__file__).resolve().parents[1] / '.github/workflows'
        for name in ('harvest.yml', 'monitor.yml', 'knowledge-maintenance.yml', 'storage-identity.yml'):
            with self.subTest(workflow=name):
                text = (workflows / name).read_text()
                self.assertNotIn('secrets.VAULT_TOKEN', text)
                self.assertNotIn('secrets.TRIAL_READ_TOKEN', text)
                self.assertIn('VAULT_TOKEN: ${{ steps.vault-app.outputs.token }}', text)
                self.assertIn('repositories: ${{ steps.vault-target.outputs.repository }}', text)
                self.assertIn("github.event.repository.fork == false", text)
                self.assertIn("github.ref == 'refs/heads/main'", text)
                self.assertIn('collector/storage_identity.py verify', text)
                self.assertNotIn('skip-token-revoke: true', text)

    def test_preflight_has_no_write_or_scheduled_collection(self):
        path = Path(__file__).resolve().parents[1] / '.github/workflows/storage-identity.yml'
        text = path.read_text()
        self.assertIn('permission-contents: read', text)
        self.assertNotIn('schedule:', text)
        self.assertNotIn('harvest.py', text)
        self.assertNotIn('monitoring.py', text)
