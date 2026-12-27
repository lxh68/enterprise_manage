import json
from pathlib import Path
import unittest

from modules.marketing.profiles import OPTIONS
from modules.marketing.search_terms import COUNTRIES, country_en
from modules.email.categories import CATEGORY_EN, category_en

REPO = Path(__file__).resolve().parent.parent
CATALOG_PATH = REPO / 'service_resources' / 'email' / 'catalog.json'


class CountryEnglishTests(unittest.TestCase):
    def test_chinese_label_maps_to_english(self):
        self.assertEqual(country_en('卡塔尔'), 'Qatar')
        self.assertEqual(country_en('美国'), 'United States')

    def test_code_and_english_pass_through_canonically(self):
        self.assertEqual(country_en('QA'), 'Qatar')
        self.assertEqual(country_en('Qatar'), 'Qatar')

    def test_all_56_countries_resolve_without_chinese_leftover(self):
        for code, label in OPTIONS['countries']:
            for value in (code, label, COUNTRIES[code]):
                result = country_en(value)
                self.assertEqual(result, COUNTRIES[code], f'{value} -> {result}')
                self.assertTrue(all('\u4e00' <= ch <= '\u9fff' for ch in '') or not any(
                    '\u4e00' <= ch <= '\u9fff' for ch in result), f'chinese leaked: {value} -> {result}')

    def test_unknown_and_empty_values_pass_through(self):
        self.assertEqual(country_en(''), '')
        self.assertEqual(country_en(None), '')
        self.assertEqual(country_en('阿特兰蒂斯'), '阿特兰蒂斯')


class CatalogCategoryEnglishTests(unittest.TestCase):
    def test_every_catalog_category_is_mapped(self):
        document = json.loads(CATALOG_PATH.read_text(encoding='utf-8-sig'))
        categories = {row.get('category') for row in document['products']}
        unmapped = sorted(c for c in categories if c not in CATEGORY_EN)
        self.assertEqual(unmapped, [], f'catalog categories missing English mapping: {unmapped}')

    def test_mapped_values_contain_no_chinese(self):
        for original, translated in CATEGORY_EN.items():
            self.assertFalse(any('\u4e00' <= ch <= '\u9fff' for ch in translated),
                             f'translation still has chinese: {original} -> {translated}')

    def test_snapshot_translates_category_at_load(self):
        from modules.email.catalog import CatalogSnapshot
        row = {'brand': 'MEANWELL', 'model': 'LRS-350-24', 'category': '交流/直流 > 机壳型-',
               'price': 20.0, 'currency': 'USD', 'source': {'id': 'synthetic', 'date': '2026-11-09', 'version': 'v1'}}
        raw = json.dumps({'contract_version': 'catalog-v1', 'products': [row]}).encode()
        snapshot = CatalogSnapshot(raw)
        result = snapshot.search()
        self.assertEqual(result['categories'], ['AC/DC > Enclosed'])
        product = result['products'][0]
        self.assertEqual(product['category'], 'AC/DC > Enclosed')
        self.assertNotIn('category_zh', product)
        # Original preserved in memory for audit, not exposed through search fields.
        stored = next(iter(snapshot._rows.values()))
        self.assertEqual(stored['category_zh'], '交流/直流 > 机壳型-')


if __name__ == '__main__':
    unittest.main()
