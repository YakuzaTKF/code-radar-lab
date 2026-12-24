import datetime as dt
import json
import unittest
from unittest.mock import patch

import community as c
import discovery as d
import harvest as h
import radar
from test_harvest import FakeAPI, PROFILE

NOW = dt.datetime(2026, 12, 24, tzinfo=dt.timezone.utc)
CONFIG = {'profiles': [PROFILE], 'hacker_news': {'enabled': True}}


def story(identity=123, **values):
    return {'id': identity, 'type': 'story', 'time': int(NOW.timestamp()),
            'title': 'Show HN: Durable session checkpoint resume',
            'url': 'https://github.com/sample/community', **values}


class CommunityTests(unittest.TestCase):
    def test_disabled_makes_no_requests_and_configuration_is_strict(self):
        with patch.object(c, 'public_json') as fetch:
            self.assertEqual(c.collect_hacker_news({})['status'], 'disabled')
            fetch.assert_not_called()
        for value in [True, [], {'enabled': 'yes'}]:
            with self.assertRaises(ValueError):
                c.collect_hacker_news({'hacker_news': value})

    def test_only_links_and_provenance_are_saved_and_no_private_query_is_sent(self):
        calls = []
        def fetch(path):
            calls.append(path)
            return [123] if path.endswith('showstories.json') else story(
                text='untrusted post text', by='author-do-not-store')
        result = c.collect_hacker_news(CONFIG, NOW, fetch)
        self.assertEqual(result['requests'], 2)
        self.assertEqual(result['leads'][0]['source_repo'], 'sample/community')
        self.assertEqual(result['leads'][0]['url'], 'https://news.ycombinator.com/item?id=123')
        self.assertFalse(result['social_claim_verified'])
        self.assertNotIn('untrusted post text', json.dumps(result))
        self.assertNotIn('author-do-not-store', json.dumps(result))
        self.assertEqual(calls, ['/v0/showstories.json', '/v0/item/123.json'])
        d.validate_inputs(result['leads'], [])

    def test_feed_has_hard_request_bound_and_deduplicates_ids(self):
        def fetch(path):
            return list(range(1, 101)) if path.endswith('showstories.json') else story(int(path.split('/')[-1].split('.')[0]))
        result = c.collect_hacker_news(CONFIG, NOW, fetch)
        self.assertEqual(result['requests'], 31)
        self.assertEqual(result['inspected'], 30)
        self.assertEqual(len(result['leads']), 30)
        def duplicate(path):
            return [123, 123, True, -1, '123'] if path.endswith('showstories.json') else story()
        self.assertEqual(c.collect_hacker_news(CONFIG, NOW, duplicate)['requests'], 2)

    def test_deleted_stale_future_non_story_and_irrelevant_items_are_ignored(self):
        variants = [None, story(deleted=True), story(dead=True), story(type='comment'),
                    story(time=int(NOW.timestamp())-8*86400), story(time=int(NOW.timestamp())+1),
                    story(title='Unrelated'), story(url='https://example.com/article'),
                    story(id=999), story(title=['invalid']), story(time='invalid')]
        for item in variants:
            with self.subTest(item=item):
                result = c.collect_hacker_news(CONFIG, NOW, lambda path: [123] if path.endswith('showstories.json') else item)
                self.assertEqual(result['leads'], [])

    def test_repository_links_reject_credentials_redirect_targets_and_extra_paths(self):
        for url in ['http://github.com/a/b', 'https://github.com@evil.example/a/b',
                    'https://user:pass@github.com/a/b', 'https://github.com:443/a/b',
                    'https://github.com/a/b/issues', 'https://github.com/a/b?q=secret',
                    'https://github.com/a/b#readme', 'https://github.com/../b',
                    'https://github.com:bad/a/b', None]:
            self.assertIsNone(c.repository_link(url), url)
        self.assertEqual(c.repository_link('https://github.com/sample/source.git'), 'sample/source')

    def test_partial_and_unavailable_are_explicit(self):
        with patch.object(c, 'public_json', side_effect=radar.SourceError('private details')):
            result = c.collect_hacker_news(CONFIG, NOW)
            self.assertEqual(result['status'], 'unavailable')
            self.assertNotIn('private details', json.dumps(result))
        with patch.object(c, 'public_json', side_effect=[[123, 124], story(), radar.SourceError('down')]):
            result = c.collect_hacker_news(CONFIG, NOW)
            self.assertEqual(result['status'], 'partial')
            self.assertEqual(len(result['leads']), 1)
        self.assertEqual(c.collect_hacker_news(CONFIG, NOW, lambda path: {})['status'], 'unavailable')

    def test_public_http_is_anonymous_fixed_origin_and_bounded(self):
        class Response:
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def read(self, limit):
                self.limit = limit
                return b'[123]'
        response = Response()
        with patch.object(c.urllib.request, 'build_opener') as factory:
            factory.return_value.open.return_value = response
            self.assertEqual(c.public_json('/v0/showstories.json'), [123])
            request = factory.return_value.open.call_args.args[0]
            self.assertEqual(request.full_url, c.HOST + '/v0/showstories.json')
            self.assertNotIn('Authorization', request.headers)
            self.assertEqual(factory.return_value.open.call_args.kwargs['timeout'], 5)
            self.assertEqual(response.limit, c.MAX_BYTES+1)
            self.assertIs(factory.call_args.args[0], radar.NoRedirect)
        for path in ['/v0/showstoriesXjson', '//evil.example/path', '/v0/user/name.json']:
            with self.assertRaises(ValueError): c.public_json(path)

    def test_community_leads_reach_discovery_and_private_provenance(self):
        result = c.collect_hacker_news(CONFIG, fetch=lambda path: [123] if path.endswith('showstories.json') else story(
            time=int(dt.datetime.now(dt.timezone.utc).timestamp())))
        with patch.object(h, 'collect_hacker_news', return_value=result):
            report, state, snapshots = h.harvest(FakeAPI(), CONFIG, pack_limit=0)
        self.assertIn('sample/community', [s['source'] for s in snapshots])
        self.assertEqual(report['stats']['hacker_news_leads'], 1)
        class Store:
            def save(self, files):
                self.files = files
                return len(files)
        store = Store()
        h.persist(store, report, state, snapshots, [PROFILE])
        self.assertEqual(store.files['data/hacker-news-signals.json']['leads'], result['leads'])
        self.assertNotIn('data/research-leads.json', store.files)

    def test_outage_does_not_fail_github_collection_or_replace_saved_signals(self):
        result = c.collect_hacker_news({})
        result['status'] = 'unavailable'
        with patch.object(h, 'collect_hacker_news', return_value=result):
            report, state, snapshots = h.harvest(FakeAPI(), CONFIG, pack_limit=0)
        self.assertTrue(report['stats']['complete'])
        self.assertEqual(report['warnings'][0]['channel'], 'hacker_news')
        class Store:
            def save(self, files):
                self.files = files
                return len(files)
        store = Store()
        h.persist(store, report, state, snapshots, [PROFILE])
        self.assertNotIn('data/hacker-news-signals.json', store.files)

    def test_manual_leads_keep_priority_in_combined_budget(self):
        lead = {'url': 'https://github.com/sample/manual', 'source_repo': 'sample/manual',
                'mechanism': 'durable-state', 'observed_at': dt.datetime.now(dt.timezone.utc).isoformat()}
        community = c.collect_hacker_news({})
        community.update(status='available', leads=[{**lead, 'source_repo': 'sample/community'}])
        with patch.object(h, 'collect_hacker_news', return_value=community):
            report, _, _ = h.harvest(FakeAPI(), CONFIG, leads=[lead]*30, pack_limit=0)
        self.assertEqual(report['community']['leads'], [])
        self.assertEqual(report['stats']['hacker_news_leads'], 0)

    def test_unsupported_intake_origins_are_ignored_without_mutating_input(self):
        leads = [{'url': 'https://retired.example/item/123'}, {'url': 'https://github.com/sample/source'}]
        self.assertEqual(c.active_leads(leads), leads[1:])
        self.assertEqual(len(leads), 2)
        with self.assertRaises(ValueError): c.active_leads({})


if __name__ == '__main__':
    unittest.main()
