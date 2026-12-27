"""Test contact selection and credit protection without any network calls."""
from unittest import TestCase
from unittest.mock import Mock, patch

from modules.marketing import apollo


class ApolloTests(TestCase):
    def setUp(self):
        self.lead = {'id': 'fixture', 'analysis': {'fit': 'matched'}, 'score': 75,
                     'website': 'https://www.example.test'}
        self.person = {'id': 'p1', 'name': 'Test Buyer', 'title': 'Purchasing Manager',
                       'status': 'available'}

    def test_company_lookup_persists_report_and_reopens_without_charge(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from modules.marketing.store import MarketingStore
        lead = {**self.lead, 'analysis': None, 'score': 40}
        with TemporaryDirectory() as directory:
            store = MarketingStore(Path(directory) / 'leads.db')
            store.add_lead('task', 'profile', 10, lead)
            response = Mock(status_code=200)
            response.json.return_value = {'organization': {'name': 'Example', 'estimated_num_employees': 80}}
            with patch.object(apollo.requests, 'get', return_value=response) as request:
                apollo.research_company(store, lead, 'mock-key')
                row = store.leads()[lead['id']]
                self.assertEqual(row['apollo_company']['fields'], {'企业名称': 'Example', '预计员工数': '80'})
                self.assertIsNone(row['analysis'])
                self.assertEqual(apollo.research_company(store, row, 'mock-key'), {'cached': True})
                request.assert_called_once()
                self.assertEqual(request.call_args.kwargs['params'], {'domain': 'example.test'})

    def test_company_miss_and_rejected_response(self):
        store = Mock()
        response = Mock(status_code=200)
        response.json.return_value = {'organization': None}
        with patch.object(apollo.requests, 'get', return_value=response):
            self.assertEqual(apollo.research_company(store, self.lead, 'mock-key'), {'matched': False})
            self.assertEqual(store.save_company_report.call_args.args[-1]['fields'], {})
            response.status_code = 403
            with self.assertRaises(apollo.Rejected):
                apollo.research_company(store, self.lead, 'mock-key')
            store.save_company_report.assert_called_once()

    def test_requires_analysis_and_minimum_match_score(self):
        self.assertEqual(apollo.check_action(self.lead, 75), 'example.test')
        for delta in ({'score': 74}, {'analysis': None}, {'website': ''}):
            with self.subTest(delta=delta), self.assertRaises(ValueError):
                apollo.check_action({**self.lead, **delta}, 75)

    def test_search_deduplicates_caps_and_ignores_wrong_company(self):
        rows = [{'id': 'wrong', 'has_email': True, 'organization': {'primary_domain': 'else.test'}},
                {'id': 'no-email', 'has_email': False}]
        rows += [{'id': 'p'+str(i), 'has_email': True, 'title': 'Buyer'} for i in range(10)]
        rows.insert(3, rows[2])
        store = Mock()
        with patch.object(apollo, 'people_limit', return_value=5), patch.object(
                apollo, 'post', return_value={'people': rows}) as post:
            self.assertEqual(apollo.save_search(store, self.lead, 'example.test', 'mock-key'), {'count': 5})
        self.assertEqual([r['id'] for r in self.lead['apollo']['contacts']],
                         ['p0', 'p1', 'p2', 'p3', 'p4'])
        self.assertEqual(post.call_args.args[0], apollo.SEARCH)
        self.assertEqual(post.call_args.args[2]['q_organization_domains_list[]'], ['example.test'])
        with self.assertRaises(ValueError):
            apollo.check_action(self.lead, 75)
        with self.assertRaises(ValueError):
            apollo.check_action(self.lead, 75, 'other')

    def test_email_lookup_is_explicit_same_domain_and_cached(self):
        for email, expected in [('work@example.test', 'matched'), ('work@other.test', 'no_email'),
                                ('email_not_unlocked@domain.com', 'no_email')]:
            with self.subTest(email=email):
                self.lead['apollo'] = {'domain': 'example.test', 'contacts': [dict(self.person)]}
                store = Mock()
                with patch.object(apollo, 'post', return_value={'person': {'id': 'p1', 'email': email}}) as post:
                    result = apollo.save_email(store, self.lead, 'example.test', 'p1', 'mock-key')
                self.assertEqual(result['status'], expected)
                params = post.call_args.args[2]
                self.assertEqual(post.call_args.args[0], apollo.MATCH)
                self.assertEqual(params['id'], 'p1')
                self.assertEqual(params['reveal_personal_emails'], 'false')
                self.assertEqual(params['reveal_phone_number'], 'false')
                with self.assertRaises(ValueError):
                    apollo.check_action(self.lead, 75, 'p1')

    def test_uncertain_email_attempt_cannot_be_repeated(self):
        self.lead['apollo'] = {'domain': 'example.test', 'contacts': [dict(self.person)]}
        store = Mock()
        with patch.object(apollo, 'post', side_effect=ValueError('unknown result')), self.assertRaises(ValueError):
            apollo.save_email(store, self.lead, 'example.test', 'p1', 'mock-key')
        self.assertEqual(self.lead['apollo']['contacts'][0]['status'], 'pending')
        store.save_lead.assert_called_once()
        with self.assertRaises(ValueError):
            apollo.check_action(self.lead, 75, 'p1')
