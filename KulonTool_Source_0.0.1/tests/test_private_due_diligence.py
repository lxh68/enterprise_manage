import unittest
from unittest.mock import Mock

from modules.private_development.due_diligence import inner_pages, build_review, company_queries, website_identity, company_name_present, website_queries
from modules.private_development.research import CustomerResearch
from modules.marketing.providers import ProviderError
from test_private_research import record


class DueDiligenceTests(unittest.TestCase):
    def test_internal_pages_are_bounded_deduplicated_and_do_not_guess_paths(self):
        links = ['https://evil.example/about', 'https://fixture.example/about?lang=en#top',
                 'https://fixture.example/about?lang=de', 'https://fixture.example/products',
                 'https://fixture.example/contact', 'javascript:alert(1)', 'https://u:p@fixture.example/team']
        self.assertEqual(inner_pages(links, 'fixture.example', True), [
            ('company', 'https://fixture.example/about'), ('products', 'https://fixture.example/products'),
            ('contacts', 'https://fixture.example/contact')])
        self.assertEqual(len(inner_pages(links, 'fixture.example', False)), 2)
        self.assertEqual(inner_pages([], 'fixture.example', True), [])

    def test_company_queries_are_two_bounded_clues_not_registry_proof(self):
        queries = company_queries('Fixture "Company"\nLtd', 'fixture.example', '2026-08-01')
        self.assertEqual(len(queries), 2)
        self.assertTrue(all('fixture.example' in q for _, q in queries))
        self.assertTrue(all('\n' not in q for _, q in queries))
        self.assertEqual(company_queries('', '', '2026-08-01'), [])

    def test_identity_and_credit_stay_conservative_even_with_company_name(self):
        row = record();row['custName'] = 'Fixture Company';row['mailAddress'] = 'info@gmail.com'
        sources = [{'dimension': 'website', 'url': row['web'], 'text': 'Fixture Company builds control cabinets.'}]
        result = build_review(row, sources, [], [], [], [])
        self.assertEqual(result['identity']['status'], 'consistent_clues')
        self.assertEqual(result['identity']['legal_registration'], 'not_checked')
        self.assertIsNone(result['score'])
        self.assertEqual(result['decision'], 'human_review_required')
        self.assertTrue(result['review_notes'])
        self.assertIn('不据此认定欺诈', result['review_notes'][0])
        sources[0]['text'] = 'Another Company builds control cabinets.'
        self.assertEqual(build_review(row, sources, [], [], [], [])['identity']['status'], 'needs_confirmation')

    def test_missing_site_does_not_label_existing_customer_invalid(self):
        result = build_review(record(), [], [], [], [], [])
        self.assertIsNone(result['score'])
        self.assertIn('不能据此判定企业无效', result['review_notes'][0])
        self.assertFalse(result['contact_roles'])

    def test_discovered_site_needs_name_and_two_identity_clues(self):
        row = record(); row['custName'] = 'Fixture Company'; row['mailAddress'] = ''
        matching = website_identity(row, {'text': 'Fixture Company operates in Germany.'}, 'fixture.example')
        self.assertTrue(matching['verified'])
        self.assertFalse(website_identity(row, {'text': 'Fixture Company operates in France.'}, 'fixture.example')['verified'])
        self.assertFalse(website_identity(row, {'text': 'Other Company operates in Germany.'}, 'fixture.example')['verified'])
        self.assertFalse(website_identity(row, {'text': 'Fixture Company operates in Germany.'}, 'directory.example')['verified'])

    def test_legal_suffix_can_differ_without_matching_short_brand(self):
        self.assertTrue(company_name_present('Fixture Automation GmbH', 'Fixture Automation designs panels.'))
        self.assertFalse(company_name_present('Acme GmbH', 'Acme is one of many brands.'))

    def test_missing_crm_website_finds_and_verifies_public_site(self):
        research, search, reader, ai = self.fixture()
        row = record(); row['web'] = ''; row['custName'] = 'Fixture Company'
        reader.read.side_effect = lambda url, cancel=None: {
            'url': url, 'text': 'Fixture Company builds industrial control cabinets in Germany.',
            'links': [], 'emails': ['sales@fixture.example'], 'phones': []}
        search.search.return_value = [{'url': 'https://fixture.example/about', 'title': 'Fixture Company'}]
        result = research.analyze(row, campaign={'objective': 'first_contact', 'dimensions': ['website'], 'collect_contacts': True})
        discovery = result['due_diligence']['identity']['website_discovery']
        self.assertEqual(discovery['status'], 'discovered_verified')
        self.assertEqual(discovery['host'], 'fixture.example')
        self.assertEqual(result['due_diligence']['coverage']['website_pages'], 1)
        self.assertGreaterEqual(result['search_requests'], 3)

    def test_deltec_queries_use_english_country_and_corporate_mail_domain(self):
        row = record(); row.update(custName='Deltec Energy Solutions', mailAddress='contact@deltec.co.za')
        for country in ('南非', 'ZA', 'South Africa'):
            row['labels']['countryId'] = country
            self.assertEqual(website_queries(row), [
                '"Deltec Energy Solutions" South Africa official website',
                '"Deltec Energy Solutions" "deltec.co.za"'])
        for email in ('contact@gmail.com', '', 'contact@bad.example" injected'):
            row['mailAddress'] = email
            self.assertEqual(website_queries(row)[1], '"Deltec Energy Solutions" company products')

    def test_deltec_official_site_can_differ_from_crm_email_domain(self):
        row = record(); row.update(custName='Deltec Energy Solutions', mailAddress='contact@deltec.co.za')
        row['labels']['countryId'] = '南非'
        identity = website_identity(row, {'text': 'Deltec Energy Solutions supplies batteries in South Africa.'},
                                    'deltecenergysolutions.co.za')
        self.assertFalse(identity['mail_domain_match'])
        self.assertTrue(identity['verified'])

    def test_unreadable_first_three_sites_do_not_prevent_fallback_search(self):
        research, search, reader, ai = self.fixture()
        row = record(); row['web'] = ''; row['custName'] = 'Fixture Company'
        search.search.side_effect = [
            [{'url': f'https://unreadable{i}.example/'} for i in range(3)],
            [{'url': 'https://fixture.example/'}], [], []]
        def read(url, cancel=None):
            if 'unreadable' in url:
                raise ProviderError('Page unavailable')
            return {'url': url, 'text': 'Fixture Company builds industrial control cabinets in Germany.',
                    'links': [], 'emails': [], 'phones': []}
        reader.read.side_effect = read
        result = research.analyze(row, campaign={'objective': 'first_contact', 'dimensions': ['website'], 'collect_contacts': True})
        self.assertEqual(result['due_diligence']['identity']['website_discovery']['status'], 'discovered_verified')
        self.assertEqual(reader.read.call_count, 4)
        self.assertEqual(search.search.call_count, 4)

    def test_repeated_and_blocked_hits_do_not_hide_later_official_site(self):
        research, search, reader, ai = self.fixture()
        row = record(); row['web'] = ''; row['custName'] = 'Fixture Company'
        search.search.return_value = [
            {'url': 'https://linkedin.com/company/fixture'},
            {'url': 'https://unrelated.example/first'},
            {'url': 'https://unrelated.example/second'},
            {'url': 'https://fixture.example/'}]
        reader.read.side_effect = lambda url, cancel=None: {
            'url': url, 'text': ('Unrelated business' if 'unrelated' in url else
                               'Fixture Company builds industrial control cabinets in Germany.'),
            'links': [], 'emails': [], 'phones': []}
        result = research.analyze(row, campaign={'objective': 'first_contact', 'dimensions': ['website'], 'collect_contacts': True})
        self.assertEqual(result['due_diligence']['identity']['website_discovery']['host'], 'fixture.example')
        self.assertEqual(reader.read.call_count, 2)
        self.assertEqual(search.search.call_args_list[0].kwargs['count'], 6)

    def test_unverified_candidates_stay_bounded_across_both_queries(self):
        research, search, reader, ai = self.fixture()
        row = record(); row['web'] = ''
        search.search.side_effect = [
            [{'url': f'https://first{i}.example/'} for i in range(6)],
            [{'url': f'https://second{i}.example/'} for i in range(6)]]
        reader.read.side_effect = lambda url, cancel=None: {
            'url': url, 'text': 'Other Company in France.', 'links': [], 'emails': [], 'phones': []}
        result = research.analyze(row, campaign={'objective': 'first_contact', 'dimensions': ['website'], 'collect_contacts': True})
        self.assertEqual(reader.read.call_count, 6)
        self.assertEqual(search.search.call_count, 2)
        self.assertEqual(result['sources'], [])
        self.assertEqual(result['facts'], [])

    def test_ambiguous_discovered_site_is_not_used_as_company_fact(self):
        research, search, reader, ai = self.fixture()
        row = record(); row['web'] = ''; row['custName'] = 'Fixture Company'
        reader.read.side_effect = lambda url, cancel=None: {
            'url': url, 'text': 'Fixture Company operates in France.',
            'links': [], 'emails': [], 'phones': []}
        search.search.return_value = [{'url': 'https://fixture.example/', 'title': 'Fixture Company'}]
        result = research.analyze(row, campaign={'objective': 'first_contact', 'dimensions': ['website'], 'collect_contacts': True})
        self.assertEqual(result['due_diligence']['identity']['website_discovery']['status'], 'candidate_review')
        self.assertEqual(result['due_diligence']['coverage']['website_pages'], 0)
        self.assertEqual(result['facts'], [])
        # Soft condition: an ambiguous candidate never becomes a company fact and
        # never blocks the editor either. The draft opens conservatively, the
        # unverified facts stay out of the model payload, and a note tells the
        # salesperson to verify the website ownership before sending.
        ai.complete.return_value = ({k: 'Fixture '+k for k in ('subject', 'intro', 'closing')}, {})
        draft = research.draft(row, result)
        self.assertEqual(draft['website_basis'], 'unverified_conservative')
        self.assertTrue(any('核对' in note for note in draft['content_notes']))
        self.assertEqual(ai.complete.call_args.args[1]['facts'], [])

    def test_evidence_links_role_and_operating_clues_without_treating_snippets_as_facts(self):
        row = record()
        facts = [{'dimension': 'website', 'topic': 'contact_role', 'text': '官网公开技术角色',
                  'quote': 'Technical Manager', 'url': row['web']},
                 {'dimension': 'country', 'topic': 'company_signal', 'text': '无关公司动态',
                  'quote': 'Unrelated launch', 'url': 'https://news.example/'}]
        result = build_review(row, [], facts, [], [{'title': 'Unverified boss'}], [])
        self.assertEqual(result['contact_roles'][0]['evidence_id'], 'EV-001')
        self.assertEqual(result['company_signals'], [])
        self.assertEqual(result['evidence'][0]['verification'], 'quote_matched_only')

    def fixture(self):
        search, reader, ai = Mock(), Mock(), Mock()
        search.search.return_value = []
        reader.read.side_effect = lambda url, cancel=None: {
            'url': url, 'text': 'Fixture Company builds industrial control cabinets. Page '+url,
            'links': ['https://fixture.example/about', 'https://fixture.example/products', 'https://fixture.example/contact'],
            'emails': ['sales@fixture.example'], 'phones': []}
        ai.complete.return_value = ({'facts': [{'source_id': 0, 'text': '客户生产工业控制柜',
              'quote': 'builds industrial control cabinets.', 'topic': 'business'}],
              'strategy': {'type': '首次触达', 'template_id': 'din-rail-power', 'reason': 'Discuss cabinet needs'}}, {})
        return CustomerResearch(search, reader, ai), search, reader, ai

    def test_collects_real_inner_pages_and_keeps_one_analysis_model_call(self):
        research, search, reader, ai = self.fixture()
        result = research.analyze(record(), campaign={'objective': 'first_contact', 'dimensions': ['website'], 'collect_contacts': True})
        self.assertEqual(reader.read.call_count, 4)
        self.assertEqual(search.search.call_count, 2)
        self.assertEqual(ai.complete.call_count, 1)
        self.assertEqual(result['due_diligence']['coverage']['website_pages'], 4)
        self.assertEqual(len(result['contacts']), 1)

    def test_external_news_cannot_be_promoted_to_employee_or_company_event(self):
        research, search, reader, ai = self.fixture()
        search.search.return_value = [{'url': 'https://news.example/', 'title': 'news'}]
        ai.complete.return_value[0]['facts'].append({'source_id': 4, 'text': '未经核实的员工',
            'quote': 'builds industrial control cabinets.', 'topic': 'contact_role'})
        result = research.analyze(record())
        self.assertEqual(len(result['facts']), 1)
        self.assertEqual(result['due_diligence']['contact_roles'], [])

    def test_source_context_budget_caps_body_size(self):
        research, search, reader, ai = self.fixture()
        original = reader.read.side_effect
        reader.read.side_effect = lambda url, cancel=None: dict(original(url, cancel), text='x'*20000)
        result = research.analyze(record())
        self.assertLessEqual(sum(len(s['text']) for s in result['sources']), 60000)
        self.assertLessEqual(len(result['sources']), 10)

    def test_drafting_receives_review_cautions_and_keeps_template_product_policy(self):
        research, search, reader, ai = self.fixture()
        result = research.analyze(record())
        keys = ('subject','hero_title','hero_highlight','hero_description','intro','fit_reason','next_step','cta_label','closing')
        ai.complete.return_value = ({key: 'Fixture '+key for key in keys}, {})
        draft = research.draft(record(), result)
        context = ai.complete.call_args.args[1]['due_diligence_review']
        self.assertIn('identity_review_required', context)
        self.assertNotIn('sales@fixture.example', str(context))
        self.assertEqual(draft['product_policy'], 'template_default')
