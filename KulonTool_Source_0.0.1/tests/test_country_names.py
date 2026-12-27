# -*- coding: utf-8 -*-
"""Chinese country names from 孚盟 must print as English on documents."""

import unittest

from core.country_codes import (
    address_en,
    country_cn,
    country_code,
    country_en_name,
)
from core.excel_generator import get_buyer_address


class CountryNameTests(unittest.TestCase):
    def test_chinese_label_to_english(self):
        self.assertEqual(country_en_name('印度'), 'India')
        self.assertEqual(country_en_name('越南'), 'Vietnam')
        self.assertEqual(country_en_name('阿拉伯联合酋长国（阿联酋）'), 'United Arab Emirates')
        self.assertEqual(country_en_name('阿拉伯联合酋长国'), 'United Arab Emirates')
        self.assertEqual(country_en_name('美国'), 'United States')
        self.assertEqual(country_en_name('英格兰'), 'United Kingdom')

    def test_english_label_passes_through(self):
        self.assertEqual(country_en_name('India'), 'India')
        self.assertEqual(country_en_name(''), '')

    def test_unknown_label_is_kept(self):
        self.assertEqual(country_en_name('火星'), '火星')
        self.assertEqual(country_en_name('Neverland'), 'Neverland')

    def test_shipping_mark_display_still_chinese(self):
        self.assertEqual(country_cn('India'), '印度')
        self.assertEqual(country_cn('United Arab Emirates'), '阿联酋')

    def test_iso_code_lookup_supports_alpha2(self):
        self.assertEqual(country_code('AE'), ('AE', True))
        self.assertEqual(country_code('越南'), ('VN', True))

    def test_new_target_markets_have_english_labels(self):
        # The six target regions added these markets; email copy must stay English.
        self.assertEqual(country_en_name('多米尼加共和国'), 'Dominican Republic')
        self.assertEqual(country_en_name('新喀里多尼亚'), 'New Caledonia')
        self.assertEqual(country_en_name('新卡里多尼亚'), 'New Caledonia')
        self.assertEqual(country_en_name('法属波利尼西亚'), 'French Polynesia')
        self.assertEqual(country_en_name('哈萨克斯坦'), 'Kazakhstan')
        self.assertEqual(country_en_name('乌兹别克斯坦'), 'Uzbekistan')
        self.assertEqual(country_en_name('中国香港'), 'Hong Kong, China')


    def test_every_target_market_has_an_english_label(self):
        """The 2026-11 checklist added ~90 markets; none may leak Chinese into emails."""
        from modules.marketing.profiles import OPTIONS
        from modules.marketing.search_terms import country_en

        for code, label in OPTIONS['countries']:
            self.assertNotEqual(country_en(label), label, (code, label))
            self.assertNotEqual(country_en(code), label, (code, label))
        self.assertEqual(country_en('巴勒斯坦'), 'Palestine')
        self.assertEqual(country_en('南苏丹'), 'South Sudan')
        self.assertEqual(country_en('直布罗陀'), 'Gibraltar')
        self.assertEqual(country_en('科索沃'), 'Kosovo')
        self.assertEqual(country_en('留尼汪'), 'Reunion (France)')
        self.assertEqual(country_en('刚果（金）'), 'Democratic Republic of the Congo')
        self.assertEqual(country_en('刚果（布）'), 'Republic of the Congo')


class AddressTranslationTests(unittest.TestCase):
    def test_country_inside_address(self):
        self.assertEqual(address_en('Abu Dhabi, 阿拉伯联合酋长国（阿联酋）'),
                         'Abu Dhabi, United Arab Emirates')
        self.assertEqual(address_en('越南'), 'Vietnam')

    def test_duplicate_country_is_removed(self):
        self.assertEqual(address_en('Shah Alam, Selangor, Malaysia., 马来西亚'),
                         'Shah Alam, Selangor, Malaysia.')

    def test_local_script_and_line_breaks_are_kept(self):
        source = 'Phường Dương Nội, Quận Hà Đông, Thành phố Hà Nội, 越南'
        self.assertEqual(address_en(source),
                         'Phường Dương Nội, Quận Hà Đông, Thành phố Hà Nội, Vietnam')
        spaced = '5400 Thimens Blvd., St-Laurent\nQuébec, Canada\nH4R 2K9'
        self.assertEqual(address_en(spaced), spaced)

    def test_country_code_prefix_is_dropped(self):
        self.assertEqual(address_en('AE, 阿拉伯联合酋长国（阿联酋）'), 'United Arab Emirates')


class BuyerAddressTests(unittest.TestCase):
    def test_pi_address_uses_english_country(self):
        buyer = {'address_detail': 'Abu Dhabi',
                 'address_country': '阿拉伯联合酋长国（阿联酋）'}
        self.assertEqual(get_buyer_address(buyer), 'Abu Dhabi, United Arab Emirates')

    def test_quotation_address_stays_as_written(self):
        buyer = {'address_detail': 'Abu Dhabi',
                 'address_country': '阿拉伯联合酋长国（阿联酋）'}
        self.assertEqual(get_buyer_address(buyer, include_legacy_parts=False), 'Abu Dhabi')

    def test_already_english_address_is_untouched(self):
        buyer = {'address_detail': 'Mussafah, Abu Dhabi, United Arab Emirates 29609'}
        self.assertEqual(get_buyer_address(buyer),
                         'Mussafah, Abu Dhabi, United Arab Emirates 29609')


if __name__ == '__main__':
    unittest.main()

    def test_full_political_name_still_resolves(self):
        self.assertEqual(country_code('安哥拉共和国'), ('AO', True))
        self.assertEqual(country_en_name('安哥拉共和国'), 'Angola')

    def test_email_market_uses_the_same_table(self):
        from modules.marketing.search_terms import country_en, translate_country
        self.assertEqual(country_en('卡塔尔'), 'Qatar')
        self.assertEqual(country_en('安哥拉'), 'Angola')
        self.assertEqual(country_en('QA'), 'Qatar')
        self.assertEqual(translate_country('A shortlist for 安哥拉 projects.', '安哥拉'),
                         'A shortlist for Angola projects.')
        # English copy stays untouched.
        self.assertEqual(translate_country('A shortlist for Angola projects.', '安哥拉'),
                         'A shortlist for Angola projects.')

    def test_email_handoff_translates_a_stored_chinese_market(self):
        from ui.email_tab_component import EmailTabComponent
        self.assertEqual(EmailTabComponent.english_market({'market': '卡塔尔'})['market'], 'Qatar')
        self.assertEqual(EmailTabComponent.english_market({'market': '安哥拉'})['market'], 'Angola')
        # An already-English draft is left exactly as it is.
        draft = {'market': 'Qatar', 'company': 'Fixture'}
        self.assertEqual(EmailTabComponent.english_market(draft), draft)
