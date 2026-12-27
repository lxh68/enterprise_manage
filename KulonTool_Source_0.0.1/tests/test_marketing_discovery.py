"""Multi-channel discovery with synthetic websites, zero paid requests."""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from modules.marketing.discovery import build_plan, CHANNELS, search_key, persona_key, official_lookup
from modules.marketing.profiles import DEFAULT_PROFILE
from modules.marketing.providers import Credentials, ProviderError, WebsiteReader, canonical_site, SerperSearch
from modules.marketing.service import AcquisitionService
from modules.marketing.store import MarketingStore

TEXT = 'Fixture company supplies industrial automation control panels and equipment. ' * 3


class FixtureReader:
    def __init__(self, fail_source=False):
        self.source_calls = 0
        self.fail_source = fail_source

    def read(self, url, cancel=None):
        return {'url': url, 'text': TEXT, 'links': [], 'emails': ['sales@fixture.example']}

    def read_source(self, url, cancel=None):
        self.source_calls += 1
        if self.fail_source:
            raise ProviderError('Website source unavailable')
        return {'url': url, 'text': 'Listing text is NOT official company evidence.',
                'external_links': ['https://one.example/', 'http://127.0.0.1/', 'https://two.example/']}


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = MarketingStore(Path(self.tmp.name)/'marketing.sqlite3')
        self.search = Mock()
        self.reader = FixtureReader()
        self.credentials = Credentials('https://invalid.example', '', '')
        self.service = AcquisitionService(self.store, self.search, self.reader, self.credentials)
        self.profile = deepcopy(DEFAULT_PROFILE)
        self.settings = {'searches': 2, 'batch': 5, 'ai_plan': False}

    def tearDown(self):
        self.tmp.cleanup()

    def test_plan_explores_five_sources_and_authorized_countries(self):
        plan = build_plan(self.profile, 5)
        self.assertEqual({row['channel'] for row in plan}, set(CHANNELS))
        self.assertTrue(all(row['gl'].upper() in self.profile['countries'] for row in plan))
        self.assertIn('Industrieautomation', plan[0]['q'])
        self.assertTrue(any('europages.nl' in row['q'] for row in plan))

    def test_preview_is_read_only_and_completed_queries_are_not_reissued(self):
        first = self.service.plan(self.profile, 3)
        self.assertEqual(first, self.service.plan(self.profile, 3))
        for row in first:
            self.store.save_query(dict(row, status='done', added=1))
        second = self.service.plan(self.profile, 3)
        self.assertFalse({search_key(row) for row in first} & {search_key(row) for row in second})

    def test_all_market_channel_pairs_are_explorable_even_with_five_countries(self):
        profile = dict(self.profile, countries=['DE','NL','FR','IT','ES'])
        history, pairs = [], set()
        for _ in range(5):
            plan = build_plan(profile, 5, history)
            pairs.update((row['gl'], row['channel']) for row in plan)
            history.extend(dict(row, status='done', added=1) for row in plan)
        self.assertEqual(len(pairs), 25)

    def test_region_only_profile_never_defaults_to_us_for_europe(self):
        profile = dict(self.profile, countries=[], regions=['western_europe'])
        self.assertTrue(all(row['gl'] != 'us' for row in build_plan(profile, 8)))

    def test_repeated_empty_channel_cools_down_instead_of_wasting_budget(self):
        history = [{'q': 'empty query '+str(i), 'gl':'de', 'channel':'b2b', 'status':'done', 'added':0} for i in range(2)]
        self.assertNotIn('b2b', {row['channel'] for row in build_plan(self.profile, 5, history)})

    def test_source_candidates_keep_provenance_and_use_only_official_pages(self):
        plan = [{'q':'website fixture','gl':'de','channel':'website'}, {'q':'directory fixture','gl':'de','channel':'b2b'}]
        self.search.search.side_effect = [[{'url':'https://one.example/','title':'One'}],
            [{'url':'https://www.wlw.de/fixture','title':'Fixture listing'}]]
        with patch.object(self.service, 'plan', return_value=plan):
            leads = self.service.discover(self.profile, self.settings)
        self.assertEqual(len(leads), 2)
        second = next(row for row in leads if row['website']=='two.example')
        self.assertEqual(second['discovery_source']['channel'], 'b2b')
        self.assertEqual(second['discovery_source']['source_url'], 'https://www.wlw.de/fixture')
        self.assertFalse(second['discovery_source']['source_verified'])
        self.assertNotIn('Listing text', second['pages'][0]['text'])
        stats = self.service.channel_stats()
        self.assertEqual(stats['b2b']['added'], 1)
        self.assertEqual(stats['b2b']['duplicates'], 1)
        self.assertEqual(stats['b2b']['requests'], 1)

    def test_unreadable_source_does_not_stop_other_channels(self):
        self.reader.fail_source = True
        self.search.search.side_effect = [[{'url':'https://www.wlw.de/fixture','title':'Listing'}],
                                         [{'url':'https://one.example/','title':'One'}]]
        plan = [{'q':'directory fixture','gl':'de','channel':'b2b'}, {'q':'website fixture','gl':'de','channel':'website'}]
        with patch.object(self.service, 'plan', return_value=plan):
            leads = self.service.discover(self.profile, self.settings)
        self.assertEqual(len(leads), 1)
        self.assertEqual(self.service.channel_stats()['b2b']['read_failures'], 1)

    def test_stop_resume_reuses_source_expansion_and_paid_search(self):
        plan = [{'q':'directory fixture','gl':'de','channel':'b2b'}]
        self.search.search.return_value = [{'url':'https://www.wlw.de/fixture','title':'Listing'}]
        settings = dict(self.settings, searches=1, batch=2)
        with patch.object(self.service, 'plan', return_value=plan):
            self.service.discover(self.profile, settings, lambda text,*_: self.service.stop() if text.startswith('已保存') else None)
        task = self.service.resumable(self.profile)
        restarted = AcquisitionService(self.store, self.search, self.reader, self.credentials)
        restarted.discover(self.profile, dict(settings, resume_id=task['id']))
        self.assertEqual(len(restarted.leads), 2)
        self.assertEqual(self.search.search.call_count, 1)
        self.assertEqual(self.reader.source_calls, 1)

    def test_directory_mode_does_not_make_platform_a_customer_or_relax_private_addresses(self):
        self.assertEqual(canonical_site('https://www.wlw.de/fixture', discovery=True)[0], 'wlw.de')
        for url in ('https://www.wlw.de/', 'https://www.europages.nl/'):
            with self.assertRaises(ProviderError):
                canonical_site(url)
        for url in ('http://127.0.0.1/', 'http://192.168.1.2/', 'https://user:password@public.example/'):
            with self.assertRaises(ProviderError):
                canonical_site(url, discovery=True)

    def test_public_source_reader_filters_external_links(self):
        html = '<a href="https://one.example/">Company</a><a href="http://127.0.0.1/">Bad</a><a href="https://facebook.com/fixture">Social</a>'
        def fetch(url, **kwargs):
            return (url, 'User-agent: *\nAllow: /') if url.endswith('/robots.txt') else (url, html)
        with patch.object(WebsiteReader, '_get', side_effect=fetch):
            page = WebsiteReader().read_source('https://www.wlw.de/fixture')
        self.assertEqual(page['external_links'], ['https://one.example/'])

    def test_search_page_is_an_explicit_bounded_provider_request(self):
        with patch('modules.marketing.providers.json_request', return_value={'organic': []}) as request:
            SerperSearch(self.credentials).search('fixture company', 'de', page=2)
        self.assertEqual(request.call_args.args[2]['page'], 2)
        self.assertEqual(request.call_args.args[2]['gl'], 'de')
        with self.assertRaises(ProviderError):
            SerperSearch(self.credentials).search('fixture company', 'de', page=4)

    def test_local_and_english_queries_alternate_for_each_country(self):
        plan = build_plan(self.profile, 5)
        german = [query for query in plan if query['gl']=='de']
        self.assertEqual([query['language'] for query in german[:2]], ['de','en'])

    def test_blocked_company_profile_uses_remaining_budget_for_official_lookup(self):
        self.reader.fail_source = True
        listing = {'url':'https://www.wlw.de/company/fixture-controls','title':'Fixture Controls GmbH | wlw'}
        self.search.search.side_effect = [[listing], [{'url':'https://one.example/','title':'Fixture Controls'}]]
        plan = [{'q':'directory fixture','gl':'de','channel':'b2b','persona':persona_key(self.profile)},
                {'q':'exhibition fixture','gl':'de','channel':'exhibition'}]
        with patch.object(self.service, 'plan', return_value=plan):
            leads = self.service.discover(self.profile, self.settings)
        self.assertEqual(self.search.search.call_count, 2)
        self.assertTrue(self.search.search.call_args.args[0].startswith('"Fixture Controls GmbH"'))
        self.assertEqual(len(leads), 1)
        self.assertEqual(leads[0]['discovery_source']['source_url'], listing['url'])
        self.assertEqual(leads[0]['discovery_source']['source_kind'], 'search_resolution')

    def test_unresolved_official_lookup_waits_for_next_batch_without_extra_paid_call(self):
        self.reader.fail_source = True
        self.search.search.return_value = [{'url':'https://www.wlw.de/company/fixture-controls','title':'Fixture Controls GmbH | wlw'}]
        plan = [{'q':'directory fixture','gl':'de','channel':'b2b','persona':persona_key(self.profile)}]
        with patch.object(self.service, 'plan', return_value=plan):
            self.service.discover(self.profile, dict(self.settings, searches=1))
        self.assertEqual(self.search.search.call_count, 1)
        next_plan = self.service.plan(self.profile, 1)
        self.assertEqual(next_plan[0]['query_kind'], 'official_lookup')
        foreign = dict(self.profile, countries=['NL'])
        self.assertNotIn('query_kind', build_plan(foreign, 1, self.store.query_history())[0])

    def test_generic_directory_title_does_not_invent_a_company(self):
        query = {'q':'fixture','gl':'de','channel':'b2b'}
        self.assertIsNone(official_lookup({'url':'https://www.wlw.de/company/directory','title':'Supplier directory | wlw'}, query))
        self.assertIsNone(official_lookup({'url':'https://www.wlw.de/search','title':'Fixture Controls GmbH | wlw'}, query))
        self.assertIsNone(official_lookup({'url':'https://www.wlw.de/company/info','title':'Company Profile | wlw'}, query))


if __name__ == '__main__':
    unittest.main()
