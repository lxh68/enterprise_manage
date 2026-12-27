import json
import unittest

from modules.email.catalog import CatalogSnapshot
from modules.email.domain import EmailError
from modules.email.meanwell_projection import project_meanwell


class MeanwellProjectionTests(unittest.TestCase):
    def sources(self):
        models = [{'model': 'SERIES-24', 'products': ['SERIES'], 'categories': ['AC/DC']},
                  {'model': 'SERIES-48', 'products': ['SERIES'], 'categories': ['AC/DC']},
                  {'model': 'AMBIGUOUS-24', 'products': ['SERIES', 'SECOND'], 'categories': ['AC/DC']}]
        pages = {'products': [{'product': 'SERIES', 'imageUrls': ['https://www.meanwell.com.cn/series.png']},
                              {'product': 'SECOND', 'imageUrls': ['https://www.meanwell.com.cn/second.png']}]}
        quotes = {'products': [{'model': 'SERIES-24', 'price': 12.34, 'currency': 'USD', 'category': 'Enclosed',
                                'availability': 'In Stock', 'quoteDate': '2026-08-03',
                                'imageUrl': 'https://meanwell.business/exact.png', 'imageSource': 'exact_model_manifest'},
                               {'model': 'OLD-24', 'price': 8.5, 'currency': 'USD', 'category': 'Legacy'}]}
        return models, pages, quotes

    def project(self, sources=None):
        return project_meanwell(*(json.dumps(item).encode() for item in (sources or self.sources())),
                                official_date='2026-10-16', quote_date='2026-08-29')

    def test_exact_union_and_field_provenance_without_zero_prices_or_live_inventory(self):
        raw, report = self.project()
        rows = {row['model']: row for row in json.loads(raw)['products']}
        self.assertEqual(len(rows), 4)
        self.assertEqual(report['counts']['matched'], 1)
        self.assertEqual(report['counts']['priced'], 2)
        self.assertEqual(rows['SERIES-24']['price'], '12.34')
        self.assertEqual(rows['SERIES-24']['quoteDate'], '2026-08-03')
        self.assertEqual(rows['SERIES-24']['imageScope'], 'model')
        self.assertEqual(rows['SERIES-24']['category'], 'Enclosed')
        self.assertIsNone(rows['SERIES-48']['price'])
        self.assertEqual(rows['SERIES-48']['imageScope'], 'series')
        self.assertEqual(rows['SERIES-48']['category'], 'AC/DC')
        self.assertTrue(all(row['brand'] == 'MEANWELL' and row['availability'] == 'Quote on request' for row in rows.values()))
        self.assertEqual(CatalogSnapshot(raw).search(image_only=True)['total'], 2)

    def test_ambiguous_page_associations_require_review_and_do_not_pick_an_image(self):
        raw, report = self.project()
        row = next(row for row in json.loads(raw)['products'] if row['model'] == 'AMBIGUOUS-24')
        self.assertEqual(row['imageUrl'], '')
        self.assertEqual(report['reviews'][0]['model'], row['model'])

    def test_other_brands_duplicate_models_and_unapproved_image_urls_fail_closed(self):
        for change in ('brand', 'duplicate', 'image'):
            sources = self.sources()
            if change == 'brand': sources[2]['products'][0]['brand'] = 'OTHER'
            if change == 'duplicate': sources[0].append(sources[0][0])
            if change == 'image': sources[2]['products'][0]['imageUrl'] = 'http://127.0.0.1/private.png'
            with self.assertRaises(EmailError):
                self.project(sources)

    def test_projection_is_deterministic_and_does_not_modify_sources(self):
        sources = self.sources()
        before = json.dumps(sources)
        self.assertEqual(self.project(sources), self.project(sources))
        self.assertEqual(json.dumps(sources), before)
