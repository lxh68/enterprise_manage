import unittest

from modules.private_development.groups import (BUSINESS_GROUP_CODES, canonical_group,
                                                derive_group, group_for)
from ui.private_owner_management import (apply_binding, apply_group, owner_options,
                                         owner_summary, resolve_group)


class PrivateOwnerManagementTests(unittest.TestCase):
    def test_owner_options_normalize_sort_and_deduplicate(self):
        catalog = {'fields': {'ownerCtId': [
            {'value': '2', 'label': '南美D1', 'count': 5},
            {'value': '1', 'label': '南美D0', 'count': 8},
            {'value': '1', 'label': '重复项', 'count': 9},
            {'value': '', 'label': '无效', 'count': 1},
        ]}}
        self.assertEqual(owner_options(catalog), [
            {'value': '1', 'label': '南美D0', 'count': 8},
            {'value': '2', 'label': '南美D1', 'count': 5},
        ])

    def test_apply_binding_replaces_one_account_without_mutating_source(self):
        source = {'bindings': {'other': ['9'], 'sad0': ['old']}, 'rules': {}}
        result = apply_binding(source, 'SAD0', ['7205754', '7205754'])
        self.assertEqual(result['bindings'], {'other': ['9'], 'sad0': ['7205754']})
        self.assertEqual(source['bindings']['sad0'], ['old'])

    def test_apply_binding_clears_account(self):
        result = apply_binding({'bindings': {'sad0': ['7205754']}}, 'sad0', [])
        self.assertNotIn('sad0', result['bindings'])

    def test_business_group_is_derived_from_region_and_level(self):
        self.assertEqual(derive_group('EAD1', '东澳区'), '东澳D1')
        self.assertEqual(derive_group('EUD1', '欧洲区'), '欧洲D1')
        self.assertEqual(derive_group('EDU0', '欧洲区'), '欧洲D0')
        self.assertEqual(derive_group('MAD0', '中非区'), '中非D0')
        self.assertEqual(derive_group('SAD0', '南美洲'), '南美D0')
        self.assertEqual(derive_group('ASD1', ''), '亚洲D1')
        self.assertEqual(derive_group('MOB0', ''), '')

    def test_saved_group_wins_over_derivation(self):
        document = {'groups': {'ead1': '东澳D0'}}
        self.assertEqual(group_for(document, 'EAD1', '东澳区'), '东澳D0')
        self.assertEqual(group_for({}, 'EAD1', '东澳区'), '东澳D1')
        self.assertEqual(group_for({'groups': {'ead1': '无效'}}, 'EAD1', '东澳区'), '东澳D1')

    def test_group_codes_cover_every_region(self):
        self.assertIn('东澳D1', BUSINESS_GROUP_CODES)
        self.assertEqual(len(BUSINESS_GROUP_CODES), 12)
        self.assertEqual(canonical_group(' 东澳D1 '), '东澳D1')
        self.assertEqual(canonical_group('东澳D2'), '')

    def test_apply_group_keeps_owner_bindings_untouched(self):
        document = apply_binding({'bindings': {}, 'groups': {}}, 'EAD1', ['7205573'])
        result = apply_group(document, 'EAD1', '东澳D1')
        self.assertEqual(result['groups'], {'ead1': '东澳D1'})
        self.assertEqual(result['bindings'], {'ead1': ['7205573']})
        self.assertEqual(apply_group(result, 'EAD1', '')['groups'], {})

    def test_group_input_rejects_unknown_codes(self):
        self.assertEqual(resolve_group('东澳D1'), '东澳D1')
        self.assertEqual(resolve_group('   '), '')
        with self.assertRaisesRegex(ValueError, '区域\\+D0/D1'):
            resolve_group('中非D9')
        with self.assertRaisesRegex(ValueError, '区域\\+D0/D1'):
            resolve_group('夏祥和')

    def test_owner_summary_shows_names_with_customer_counts(self):
        options = [{'value': '7205573', 'label': '夏祥和', 'count': 103},
                   {'value': '7205241', 'label': '罗祖荣', 'count': 300}]
        self.assertEqual(owner_summary(['7205241', '7205573'], options),
                         '罗祖荣（300 家）、夏祥和（103 家）')
        self.assertEqual(owner_summary([], options), '未绑定')


if __name__ == '__main__':
    unittest.main()
