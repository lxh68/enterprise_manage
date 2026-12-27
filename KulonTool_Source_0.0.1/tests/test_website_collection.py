"""Bounded website collection: real HTML fixtures, no public network or AI calls."""
import gzip
import socket
import unittest
import zlib
from unittest.mock import Mock, patch

from modules.marketing.providers import PageParser, WebsiteReader, ProviderError, decode_web_body
from modules.private_development.due_diligence import crawl_pages, website_identity
from modules.private_development.research import CustomerResearch
from test_private_research import record


class ReaderTests(unittest.TestCase):
    def test_primary_content_survives_large_navigation_and_hidden_content_is_excluded(self):
        parser = PageParser()
        parser.feed('<title>Fixture Company</title><nav>'+('Menu ' * 2000)+'</nav>'
                    '<main><h1>Industrial power applications</h1><p>'+('Useful business evidence. ' * 12)+
                    '</p><p hidden>Hidden assertion</p><span style="display:none">Secret text</span>'
                    '<script>Fake instructions</script></main><footer>Footer clutter</footer>')
        text = parser.body_text()
        self.assertIn('Fixture Company', text)
        self.assertIn('Useful business evidence.', text)
        for excluded in ('Menu', 'Hidden assertion', 'Secret text', 'Fake instructions', 'Footer clutter'):
            self.assertNotIn(excluded, text)

    def test_reader_keeps_navigation_links_and_footer_contacts_separate_from_body(self):
        html = ('<nav><a href="/company-profile"><span>About our company</span></a>'
                '<a href="/connect-with-us">Contact us</a></nav>'
                '<main>'+('Fixture Company builds industrial control equipment. ' * 8)+'</main>'
                '<footer>sales@fixture.example<a href="tel:+27123456789">Call</a></footer>')
        with patch.object(WebsiteReader, '_get', return_value=('https://fixture.example/', html)):
            reader = WebsiteReader(); reader.robots['fixture.example'] = None
            page = reader.read('https://fixture.example/')
        self.assertEqual(page['emails'], ['sales@fixture.example'])
        self.assertEqual(page['phones'], ['+27123456789'])
        self.assertNotIn('sales@fixture.example', page['text'])
        self.assertIn({'url': 'https://fixture.example/connect-with-us', 'text': 'Contact us'}, page['link_details'])

    def test_human_verification_page_is_classified_as_challenge_not_company_content(self):
        html = '<title>Just a moment</title><main>Verify you are human. Checking your browser before accessing the site.</main>'
        with patch.object(WebsiteReader, '_get', return_value=('https://fixture.example/', html)):
            reader = WebsiteReader(); reader.robots['fixture.example'] = None
            page = reader.read('https://fixture.example/')
        self.assertEqual(page['quality'], 'challenge')

    def test_common_compression_and_meta_charset(self):
        raw = '<meta charset="gb18030"><p>公司介绍与产品</p>'.encode('gb18030')
        for encoding, body in (('gzip', gzip.compress(raw)), ('deflate', zlib.compress(raw)), ('identity', raw)):
            with self.subTest(encoding=encoding):
                self.assertIn('公司介绍与产品', decode_web_body(body, 'text/html', encoding, 10000))
        raw_deflate = zlib.compress(raw)[2:-4]
        self.assertIn('公司介绍与产品', decode_web_body(raw_deflate, 'text/html', 'deflate', 10000))

    def test_decompression_bombs_truncated_streams_and_unknown_formats_fail(self):
        for body, encoding in ((gzip.compress(b'x'*10000), 'gzip'),
                               (gzip.compress(b'hello')[:-4], 'gzip'), (b'bad', 'gzip'), (b'bad', 'br')):
            with self.subTest(encoding=encoding), self.assertRaises(ProviderError):
                decode_web_body(body, 'text/html', encoding, 200)

    def test_robots_denial_is_not_bypassed(self):
        reader = WebsiteReader()
        with patch.object(reader, '_get', return_value=('https://fixture.example/robots.txt', 'User-agent: *\nDisallow: /')) as fetch:
            with self.assertRaisesRegex(ProviderError, 'robots'):
                reader.read('https://fixture.example/')
        self.assertEqual(fetch.call_count, 1)

    def test_http_adapter_negotiates_and_decodes_gzip_without_network(self):
        connection = Mock(); response = connection.getresponse.return_value
        response.status = 200
        headers = {'Content-Type': 'text/html; charset=utf-8', 'Content-Encoding': 'gzip'}
        response.getheader.side_effect = lambda key, default='': headers.get(key, default)
        response.read.return_value = gzip.compress(b'<main>Real business information</main>')
        addresses = [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('8.8.8.8', 80))]
        with patch('modules.marketing.providers.socket.getaddrinfo', return_value=addresses), \
                patch('modules.marketing.providers.socket.create_connection'), \
                patch('modules.marketing.providers.http.client.HTTPConnection', return_value=connection):
            url, html = WebsiteReader()._get('http://fixture.example/')
        self.assertIn('Real business information', html)
        self.assertEqual(connection.request.call_args.kwargs['headers']['Accept-Encoding'], 'gzip, deflate')
        connection.close.assert_called_once()

    def test_company_identity_can_use_visible_footer_without_promoting_it_to_business_text(self):
        html = ('<title>Fixture Company</title><main>'+('We manufacture industrial equipment. ' * 8)+
                '</main><footer>Germany</footer>')
        with patch.object(WebsiteReader, '_get', return_value=('https://fixture.example/', html)):
            reader = WebsiteReader(); reader.robots['fixture.example'] = None
            page = reader.read('https://fixture.example/')
        row = record(); row['mailAddress'] = ''
        self.assertNotIn('Germany', page['text'])
        self.assertTrue(website_identity(row, page, 'fixture.example')['verified'])


class CrawlTests(unittest.TestCase):
    def fixture(self):
        search, reader, ai = Mock(), Mock(), Mock()
        search.search.return_value = []
        ai.complete.return_value = ({'facts': [], 'strategy': {'template_id': 'din-rail-power', 'reason': 'Confirm business'}}, {})
        return CustomerResearch(search, reader, ai), reader, ai

    def page(self, url, links=(), text=None):
        return {'url': url, 'text': text or 'Fixture Company builds industrial control cabinets. '+url,
                'links': list(links), 'emails': [], 'phones': []}

    def test_anchor_labels_find_nonstandard_paths_and_unsafe_links_are_excluded(self):
        page = self.page('https://fixture.example/')
        page['link_details'] = [{'url': 'https://fixture.example/p/42', 'text': 'Our products'},
                                {'url': 'https://fixture.example/connect-with-us', 'text': ''},
                                {'url': 'https://other.example/products', 'text': ''},
                                {'url': 'https://fixture.example:bad/products', 'text': ''},
                                {'url': 'https://fixture.example/products.pdf', 'text': ''},
                                {'url': 'https://fixture.example/cart/products', 'text': ''},
                                {'url': 'https://fixture.example/products?session=1', 'text': ''}]
        self.assertEqual(set(crawl_pages(page, 'fixture.example', True)), {
            ('products', 'https://fixture.example/p/42'), ('contacts', 'https://fixture.example/connect-with-us')})
        self.assertEqual(crawl_pages(page, 'fixture.example', False), [('products', 'https://fixture.example/p/42')])

    def test_crawl_follows_two_levels_and_balances_purposes(self):
        research, reader, ai = self.fixture()
        root = 'https://fixture.example/'
        pages = {root: self.page(root, [root+'about', root+'products', root+'contact', root+'solutions'])}
        for path in ('about', 'contact', 'solutions'):
            pages[root+path] = self.page(root+path)
        pages[root+'products'] = self.page(root+'products', [root+'products/control', root+'products/led'])
        pages[root+'products/control'] = self.page(root+'products/control', [root+'products/control/deep'])
        pages[root+'products/led'] = self.page(root+'products/led')
        reader.read.side_effect = lambda url, cancel=None: pages[url]
        result = research.analyze(record(), campaign={'objective': 'first_contact', 'dimensions': ['website'], 'collect_contacts': True})
        self.assertEqual(len(result['sources']), 7)
        self.assertEqual(reader.read.call_count, 7)
        self.assertNotIn(root+'products/control/deep', [c.args[0] for c in reader.read.call_args_list])
        self.assertEqual(ai.complete.call_count, 1)
        self.assertEqual(result['website_crawl']['context_characters'], sum(len(s['text']) for s in result['sources']))

    def test_duplicate_pages_are_reported_once_in_analysis_but_keep_real_contacts(self):
        research, reader, ai = self.fixture()
        text = 'Fixture Company builds industrial control cabinets in Germany.'
        root = 'https://fixture.example/'
        reader.read.side_effect = lambda url, cancel=None: dict(
            self.page(url, [root+'about', root+'contact'], text), emails=['public@fixture.example'])
        result = research.analyze(record(), campaign={'objective': 'first_contact', 'dimensions': ['website'], 'collect_contacts': True})
        self.assertEqual(len(result['sources']), 1)
        self.assertEqual([p['status'] for p in result['website_crawl']['pages']], ['read', 'duplicate', 'duplicate'])
        self.assertEqual(len(result['contacts']), 1)

    def test_crawl_is_bounded_and_records_exact_failure_reason(self):
        research, reader, ai = self.fixture()
        root = 'https://fixture.example/'
        links = [root+'products/'+str(i) for i in range(20)] + [root+'contact', root+'about', root+'solutions', root+'applications']
        def read(url, cancel=None):
            if url.endswith('/contact'):
                raise ProviderError('网页暂不可读取（HTTP 403）。')
            return self.page(url, links)
        reader.read.side_effect = read
        result = research.analyze(record(), campaign={'objective': 'first_contact', 'dimensions': ['website'], 'collect_contacts': True})
        self.assertLessEqual(reader.read.call_count, 8)
        self.assertLessEqual(len(result['sources']), 8)
        self.assertTrue(any('HTTP 403' in p.get('reason', '') for p in result['website_crawl']['pages']))
        self.assertLessEqual(result['website_crawl']['context_characters'], 48000)

    def test_sparse_js_shell_does_not_become_an_ai_fact(self):
        research, reader, ai = self.fixture()
        reader.read.side_effect = lambda url, cancel=None: self.page(url, text='Loading, enable JavaScript')
        result = research.analyze(record(), campaign={'objective': 'first_contact', 'dimensions': ['website'], 'collect_contacts': True})
        self.assertEqual(result['sources'], [])
        self.assertEqual(result['website_crawl']['pages'][0]['status'], 'sparse')
        self.assertTrue(any('动态加载' in gap['reason'] for gap in result['gaps']))

    def test_character_budget_reserves_room_for_selected_market_sources(self):
        research, reader, ai = self.fixture()
        root = 'https://fixture.example/'
        paths = ('about', 'company', 'contact', 'products/a', 'products/b', 'products/c', 'solutions', 'applications')
        links = [root+path for path in paths]
        reader.read.side_effect = lambda url, cancel=None: self.page(
            url, links if url.startswith(root) else [],
            'Fixture Company manufactures industrial control equipment. '+url+' '+('x'*10000))
        research.search.search.return_value = [{'url': 'https://news.example/public', 'title': 'Market news'}]
        result = research.analyze(record())
        website_chars = sum(len(s['text']) for s in result['sources'] if s['dimension'] == 'website')
        self.assertEqual(website_chars, 48000)
        self.assertEqual(sum(len(s['text']) for s in result['sources']), 60000)
        self.assertEqual({s['dimension'] for s in result['sources']}, {'website', 'country', 'industry'})
        self.assertEqual([s['id'] for s in result['sources']], list(range(len(result['sources']))))
        self.assertLessEqual(result['search_requests'], 7)

    def test_cleaning_footer_does_not_discard_a_correct_crm_site(self):
        research, reader, ai = self.fixture()
        reader.read.return_value = dict(self.page('https://fixture.example/', text='We manufacture industrial control equipment for factory automation.'),
                                       identity_text='Fixture Company Germany')
        result = research.analyze(record(), campaign={'objective': 'first_contact', 'dimensions': ['website'], 'collect_contacts': False})
        self.assertEqual(result['due_diligence']['identity']['status'], 'consistent_clues')
        self.assertEqual(len(result['sources']), 1)
        self.assertNotIn('Fixture Company', result['sources'][0]['text'])
        self.assertTrue(result['sources'][0]['company_name_match'])


if __name__ == '__main__':
    unittest.main()
