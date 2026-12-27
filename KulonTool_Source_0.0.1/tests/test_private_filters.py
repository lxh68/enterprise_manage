"""Business filtering is explainable, persistent and cannot widen owner scope."""
from datetime import datetime, timezone
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest

from modules.private_development.filters import validate_filters, evaluate_filters, describe, facets
from modules.private_development.policy import normalize
from modules.private_development.store import ResearchStore


class PrivateFilterTests(unittest.TestCase):
    def row(self, **values):
        row = normalize(dict(custName='Fixture', ownerCtId='owner-one', key_id='one', custLevel='A',
                             countryId='DE', industry='automation', productRange='LED driver, DIN rail supply',
                             lastTrackDate='2026-06-01', **values))
        row['eligibility'] = {'status': 'eligible', 'reason': '已配置状态通过初筛'}
        return row

    def test_fields_use_and_and_values_use_or_with_explicit_reasons(self):
        filters = validate_filters()
        filters['fields'] = {'countryId': ['DE','NL'], 'custLevel': ['B']}
        result = evaluate_filters(self.row(), filters)
        self.assertFalse(result['matched'])
        self.assertTrue(any(r.startswith('符合：国家') for r in result['reasons']))
        self.assertTrue(any(r.startswith('不符合：客户等级') for r in result['reasons']))
        filters['fields']['custLevel'] = ['A','B']
        self.assertTrue(evaluate_filters(self.row(), filters)['matched'])

    def test_owner_field_and_unrecognized_operator_cannot_be_added(self):
        filters = validate_filters(); filters['fields']['ownerCtId'] = ['other']
        with self.assertRaises(ValueError):
            validate_filters(filters)
        filters = validate_filters(); filters['inactive_days'] = -1
        with self.assertRaises(ValueError):
            validate_filters(filters)

    def test_contact_and_keyword_filters_do_not_require_ai(self):
        filters = validate_filters()
        filters.update(product_keywords=['HLG', 'din rail'], contact='missing')
        self.assertTrue(evaluate_filters(self.row(), filters)['matched'])
        self.assertFalse(evaluate_filters(self.row(mailAddress='sales@example.invalid'), filters)['matched'])

    def test_missing_last_contact_is_explicit_not_silently_treated_as_old(self):
        filters = validate_filters(); filters['inactive_days'] = 30
        row = self.row(); row['lastTrackDate'] = ''
        self.assertFalse(evaluate_filters(row, filters)['matched'])
        filters['include_unknown_last_contact'] = True
        self.assertTrue(evaluate_filters(row, filters)['matched'])
        self.assertTrue(evaluate_filters(self.row(), filters, now=datetime(2026,10,30,tzinfo=timezone.utc))['matched'])

    def test_candidates_keep_review_separate_and_do_not_exclude_all_completed_customers(self):
        row = self.row(); row['custState'] = 'completed'
        self.assertTrue(evaluate_filters(row, validate_filters(), 'candidates')['matched'])
        row['eligibility'] = {'status': 'review', 'reason': '需要核实'}
        self.assertTrue(evaluate_filters(row, validate_filters(), 'candidates')['matched'])
        row['eligibility'] = {'status': 'active', 'reason': '正在洽谈'}
        self.assertFalse(evaluate_filters(row, validate_filters(), 'candidates')['matched'])

    def test_saved_filters_are_account_scoped_and_get_returns_full_condition(self):
        with tempfile.TemporaryDirectory() as directory:
            one, two = ResearchStore(Path(directory), 'one'), ResearchStore(Path(directory), 'two')
            filters = validate_filters(); filters['fields'] = {'countryId': ['DE']}
            one.filter_preferences(filters)
            self.assertEqual(one.filter_preferences()['fields'], {'countryId': ['DE']})
            self.assertEqual(two.filter_preferences()['fields'], {})

    def test_description_preserves_names_and_fixed_ownership_condition(self):
        row = self.row(); row['labels']['countryId'] = '德国'
        filters = validate_filters(); filters['fields'] = {'countryId': ['DE']}
        conditions = describe(filters, facets([row]), 'candidates')
        self.assertIn('国家／地区：德国', conditions)
        self.assertTrue(any('所属人' in c and '不能扩大' in c for c in conditions))

    def test_profile_country_region_and_industry_use_shared_codes(self):
        row = self.row()
        row['labels'].update(countryId='德国', industry='工业自动化')
        filters = validate_filters()
        filters['fields'] = {'countries': ['DE'], 'regions': ['europe'], 'industries': ['industrial_automation']}
        result = evaluate_filters(row, validate_filters(filters))
        self.assertTrue(result['matched']); self.assertFalse(result['pending'])
        filters['fields']['countries'] = ['NL']
        self.assertFalse(evaluate_filters(row, filters)['matched'])

    def test_missing_profile_data_is_review_not_false_match_or_rejection(self):
        filters = validate_filters()
        filters['fields'] = {'company_types': ['producer'], 'applications': ['robots'],
                             'contact_roles': ['buyer'], 'product_lines': ['switching_power_supply']}
        result = evaluate_filters(self.row(contName='Buyer'), filters)
        self.assertTrue(result['matched']); self.assertTrue(result['pending'])
        self.assertEqual(len([v for v in result['reasons'] if v.startswith('待核实：')]), 4)

    def test_profile_size_type_and_invalid_choices(self):
        filters = validate_filters()
        filters['fields'] = {'company_size': ['51-200'], 'company_types': ['producer']}
        row = self.row(staffSize='51 - 200 人')
        row['labels']['custSort'] = '生产商'
        self.assertTrue(evaluate_filters(row, validate_filters(filters))['matched'])
        row['labels']['custSort'] = '贸易商'
        self.assertFalse(evaluate_filters(row, filters)['matched'])
        row['labels']['custSort'] = 'Manufacturer'
        self.assertTrue(evaluate_filters(row, filters)['pending'])
        filters['fields']['company_size'] = ['51-200', '1-10']
        with self.assertRaises(ValueError): validate_filters(filters)
        filters['fields'] = {'required_signals': ['foo']}
        with self.assertRaises(ValueError): validate_filters(filters)


if __name__ == '__main__':
    unittest.main()
