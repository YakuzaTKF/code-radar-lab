import base64
import json
import unittest
import zlib
from unittest.mock import patch

import harvest
from radar import SourceError
from research_state import compact_state, read_entries
from test_harvest import FakeAPI, PROFILE


class StateTests(unittest.TestCase):
    def test_lossless_roundtrip_preserves_metadata_context_and_legacy(self):
        snap, _ = harvest.analyze(FakeAPI(), 'sample/source', {})
        snap['context_pack'] = {'files': ['source']}
        state = {'sample/source': snap}
        compact = compact_state(state)
        self.assertEqual(read_entries(compact['sample/source']), snap['entries'])
        self.assertEqual(read_entries(snap), snap['entries'])
        self.assertEqual(compact['sample/source']['context_pack'], snap['context_pack'])
        self.assertIn('entries', snap)
        self.assertEqual(compact_state(compact), compact)

    def test_cached_compressed_tree_is_reused_while_checks_refresh(self):
        api = FakeAPI()
        _, state, _ = harvest.harvest(api, {'profiles': [PROFILE]}, pack_limit=0)
        count = api.tree_requests
        api.check_failed = True
        report, _, _ = harvest.harvest(api, {'profiles': [PROFILE]}, compact_state(state), pack_limit=0)
        self.assertEqual(api.tree_requests, count)
        self.assertEqual(report['channels']['generic'][0]['status'], 'review')

    def test_invalid_truncated_trailing_and_oversized_state_rejected(self):
        raw = zlib.compress(b'[]')
        for value in ('bad!', base64.b64encode(raw[:-1]).decode(), base64.b64encode(raw+b'extra').decode()):
            with self.assertRaises(SourceError):
                read_entries({'entries_zlib_base64': value})
        with patch('research_state.MAX_RESPONSE', 100):
            value = base64.b64encode(zlib.compress(b' ' * 101)).decode()
            with self.assertRaises(SourceError):
                read_entries({'entries_zlib_base64': value})

    def test_large_tree_storage_is_smaller_without_raising_budget(self):
        entries = [{'path': f'src/module_{i:05}/frame_worker.py', 'type': 'blob', 'mode': '100644', 'size': 1000} for i in range(16000)]
        state = {'sample/source': {'entries': entries}}
        encoded = compact_state(state)
        self.assertEqual(read_entries(encoded['sample/source']), entries)
        self.assertLess(len(json.dumps(encoded)), len(json.dumps(state))//4)


if __name__ == '__main__':
    unittest.main()
