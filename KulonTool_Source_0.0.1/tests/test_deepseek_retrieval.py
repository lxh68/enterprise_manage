"""Official Search/Fetch contracts, shared budgets and evidence; no paid calls."""
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from modules.marketing.providers import ProviderError, Credentials
from modules.marketing.retrieval import (DeepSeek, PublicCache, ResearchReader, ResearchSearch,
                                        load_deepseek_key, markdown_page, research_providers)
from modules.private_development.research import CustomerResearch
from test_private_research import record
from copy import deepcopy
from modules.marketing.service import AcquisitionService
from modules.marketing.store import MarketingStore
from modules.marketing.profiles import DEFAULT_PROFILE
from test_marketing_acquisition import analysis, TEXT as NEW_TEXT

KEY = 'sk-synthetic-public-fixture-not-a-real-key'
URL = 'https://fixture.example/'
TEXT = 'Fixture Company manufactures industrial control cabinets in Germany. '+('Industrial power applications. '*8)


class RetrievalTests(unittest.TestCase):
    def api(self):
        transport = Mock(return_value={'results': [{'url': URL, 'title': 'Fixture Company',
                                                   'snippet': 'Unverified snippet', 'summary': 'Unverified summary', 'content': TEXT}]})
        return DeepSeek(KEY, transport=transport, cache=PublicCache()), transport

    def pair(self, primary=None):
        api, transport = self.api()
        direct = Mock(); direct.read.return_value = {'url': URL, 'text': TEXT, 'links': [], 'emails': [], 'phones': []}
        reader = ResearchReader(direct, api)
        primary = primary or Mock()
        primary.search.return_value = [{'url': URL, 'title': 'Fixture Company'}]
        return ResearchSearch(primary, api, reader), reader, transport

    def test_search_contract_query_limits_and_no_fake_country_or_pagination(self):
        api, transport = self.api()
        rows, cached = api.search('"'+('Long company name '*20)+'" official website', 'za')
        payload = transport.call_args.args[2]
        self.assertLessEqual(len(payload['query']), 128)
        self.assertIn('South Africa', payload['query'])
        self.assertNotIn('localization', payload)
        self.assertNotIn('page', payload)
        self.assertTrue(payload['need_content'])
        self.assertEqual(rows[0]['content'], TEXT)
        self.assertNotIn(KEY, repr(api))
        with self.assertRaises(ProviderError):api.search('company', page=2)
        self.assertEqual(transport.call_count, 1)

    def test_cache_reuses_public_content_without_second_paid_call(self):
        api, transport = self.api()
        api.search('Fixture Company', 'de')
        _, cached = api.search('Fixture Company', 'de')
        self.assertTrue(cached)
        self.assertEqual(transport.call_count, 1)
        transport.return_value = {'title': 'Fixture', 'content': TEXT}
        api.fetch(URL); _, cached = api.fetch(URL)
        self.assertTrue(cached)
        self.assertEqual(transport.call_count, 2)

    def test_merge_deduplicates_and_never_sends_page_content_as_a_search_summary(self):
        search, reader, transport = self.pair()
        rows = search.search('Fixture Company', count=3)
        self.assertEqual(len(rows), 1)
        self.assertNotIn('content', rows[0])
        self.assertIn(URL, reader.seeds)
        self.assertEqual(search.report()['search_requests'], 2)

    def test_page_two_stays_on_serper_and_respects_total_budget(self):
        search, reader, transport = self.pair()
        search.set_budget(2)
        search.search('Fixture Company', page=2)
        search.search('Another company', page=3)
        transport.assert_not_called()
        with self.assertRaisesRegex(ProviderError, '预算'):search.search('third')

    def test_primary_failure_can_use_deepseek_and_deepseek_failure_keeps_primary(self):
        search, reader, transport = self.pair()
        search.primary.search.side_effect = ProviderError('Unavailable')
        self.assertEqual(search.search('Fixture Company')[0]['url'], URL)
        search, reader, transport = self.pair()
        transport.side_effect = ProviderError('Authentication failed', {'http_status': 401})
        self.assertEqual(search.search('Fixture Company')[0]['url'], URL)
        self.assertTrue(search.disabled)
        self.assertNotIn(KEY, str(search.report()))

    def test_search_body_is_reused_when_local_reading_fails_without_fetch(self):
        search, reader, transport = self.pair()
        search.search('Fixture Company')
        reader.direct.read.side_effect = ProviderError('Connection timeout')
        page = reader.read(URL)
        self.assertEqual(page['method'], 'deepseek_search')
        self.assertEqual(reader.fetch_requests, 0)
        self.assertEqual(transport.call_count, 1)

    def test_fetch_fallback_is_bounded_and_preserves_provenance(self):
        search, reader, transport = self.pair()
        transport.return_value = {'title': 'Fixture Company', 'content': TEXT}
        reader.direct.read.side_effect = ProviderError('Connection timeout')
        for i in range(3):
            page = reader.read(URL+'page'+str(i))
            self.assertEqual(page['method'], 'deepseek_fetch')
            self.assertIn('retrieved_at', page)
        with self.assertRaises(ProviderError):reader.read(URL+'fourth')
        self.assertEqual(transport.call_count, 3)

    def test_access_denial_and_private_network_are_not_bypassed(self):
        for reason in ('robots forbidden', 'HTTP 403', '网页跳转到了其他域名', '已跳过非公网网页地址'):
            search, reader, transport = self.pair()
            reader.direct.read.side_effect = ProviderError(reason)
            with self.assertRaises(ProviderError):reader.read(URL)
            transport.assert_not_called()
        with self.assertRaises(ProviderError):reader.read('http://127.0.0.1/')

    def test_existing_search_index_body_can_be_used_after_direct_403_without_fetch_bypass(self):
        search, reader, transport = self.pair()
        search.search('Fixture Company')
        reader.direct.read.side_effect = ProviderError('HTTP 403')
        page = reader.read(URL)
        self.assertEqual(page['method'], 'deepseek_search')
        self.assertEqual(reader.fetch_requests, 0)
        self.assertEqual(transport.call_count, 1)

    def test_markdown_links_contacts_and_public_origin_are_normalized(self):
        page = markdown_page({'url': URL, 'title': 'Fixture', 'provider': 'deepseek_fetch', 'retrieved_at': 'fixture',
                              'content': TEXT+' [Products](/products) [Unsafe](http://127.0.0.1/) [Other](https://other.example/products) sales@fixture.example'})
        self.assertEqual(page['links'], [URL+'products'])
        self.assertEqual(page['emails'], ['sales@fixture.example'])

    def test_cancel_never_calls_external_fetch(self):
        search, reader, transport = self.pair()
        cancel = threading.Event(); cancel.set()
        with self.assertRaisesRegex(ProviderError, '停止'):reader.read(URL, cancel)
        transport.assert_not_called()
        reader.direct.read.assert_not_called()

    def test_key_file_is_optional_and_never_returned_to_result(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'fixture.key';path.write_text(KEY)
            with patch.dict('os.environ', {'KULONTOOL_DEEPSEEK_KEY_FILE': str(path)}):
                self.assertEqual(load_deepseek_key(), KEY)
                search, reader = research_providers(Credentials('https://invalid.example','fixture','fixture'))
                self.assertIsInstance(search, ResearchSearch)
                self.assertNotIn(KEY, str(search.report()))
            path.write_text('malformed')
            with patch.dict('os.environ', {'KULONTOOL_DEEPSEEK_KEY_FILE': str(path)}):
                search, reader = research_providers(Credentials('https://invalid.example','fixture','fixture'))
                self.assertIsInstance(reader, ResearchReader)
                self.assertEqual(reader.max_fetches, 0)

    def test_private_pipeline_uses_body_quotes_and_keeps_search_snippets_unverified(self):
        search, reader, transport = self.pair()
        row = record();row['web'] = ''
        reader.direct.read.side_effect = ProviderError('Connection timeout')
        ai = Mock(); ai.complete.return_value = ({'facts': [{'source_id':0,'text':'生产工业控制柜',
            'quote':'manufactures industrial control cabinets','topic':'business'}],
            'strategy':{'template_id':'din-rail-power','reason':'Confirm application needs'}}, {})
        result = CustomerResearch(search, reader, ai).analyze(row,
            campaign={'objective':'first_contact','dimensions':['website'],'collect_contacts':True})
        self.assertEqual(result['sources'][0]['method'], 'deepseek_search')
        self.assertEqual(len(result['facts']), 1)
        self.assertEqual(result['facts'][0]['url'], URL)
        self.assertLessEqual(result['retrieval']['budget_used'], 7)
        self.assertEqual(ai.complete.call_count, 1)

    def test_new_customer_discovery_and_selected_analysis_share_retrieval_and_budget(self):
        search, reader, transport = self.pair()
        reader.direct.read.side_effect = lambda url, cancel=None: {
            'url':url, 'text':NEW_TEXT+' '+url,
            'links':[URL+'about', URL+'products', URL+'contact'], 'emails':['public@fixture.example']}
        with tempfile.TemporaryDirectory() as directory:
            store = MarketingStore(Path(directory)/'new.sqlite3')
            credentials = Credentials('https://invalid.example','fixture','fixture')
            service = AcquisitionService(store, search, reader, credentials)
            profile = deepcopy(DEFAULT_PROFILE)
            profile['exclude_signals'].remove('已是我司现有客户')
            service.discover(profile, {'batch':1,'searches':2,'model':'gpt-6.1-sol','ai_plan':False})
            task = store.tasks()[0]
            self.assertLessEqual(task['search_calls'], 2)
            identity = next(iter(service.leads))
            self.assertNotIn('website_collection', service.leads[identity])
            with patch('modules.marketing.service.AIClient.complete', return_value=(analysis(profile), {})):
                result = service.analyze(identity)
            lead = service.leads[identity]
            self.assertIn('website_collection', lead)
            self.assertLessEqual(len(lead['pages']), 8)
            self.assertLessEqual(sum(len(p['text']) for p in lead['pages']), 48000)
            self.assertTrue(result['facts'])
            self.assertTrue(lead['public_emails'])

    def test_wrong_crm_website_is_not_used_and_public_search_can_recover(self):
        search, reader, transport = self.pair()
        row = record();row['web'] = 'https://wrong.example/'
        reader.direct.read.side_effect = lambda url, cancel=None: {
            'url':url, 'text':('Unrelated business in another country. '*5 if 'wrong' in url else TEXT),
            'links':[], 'emails':[], 'phones':[]}
        ai = Mock();ai.complete.return_value = ({'facts':[], 'strategy':{'template_id':'din-rail-power','reason':'Confirm application'}}, {})
        result = CustomerResearch(search, reader, ai).analyze(row,
            campaign={'objective':'first_contact','dimensions':['website'],'collect_contacts':False})
        self.assertEqual(result['due_diligence']['identity']['website_discovery']['status'], 'discovered_verified')
        self.assertTrue(all(s['url'].startswith(URL) for s in result['sources']))

    def test_private_discovery_reserves_budget_for_selected_market_dimensions(self):
        search, reader, transport = self.pair();search.supplement_official_only = True
        row = record();row['web'] = ''
        ai = Mock();ai.complete.return_value = ({'facts':[], 'strategy':{'template_id':'din-rail-power','reason':'Confirm needs'}}, {})
        result = CustomerResearch(search, reader, ai).analyze(row)
        self.assertLessEqual(search.requests, 7)
        self.assertEqual(search.supplement, 1)
        self.assertGreater(result['dimensions']['country']['verified_pages'], 0)
        self.assertGreater(result['dimensions']['industry']['verified_pages'], 0)


if __name__ == '__main__':unittest.main()
