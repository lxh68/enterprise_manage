# -*- coding: utf-8 -*-
"""Shipping mark (唛头) generation rules."""

import os
import tempfile
import unittest

from docx import Document

from core.country_codes import country_cn, country_code
from core.shipping_mark import (
    BLOCKS_PER_PAGE,
    BLOCK_LINE_PLAN,
    EMPTY_PO_TEXT,
    MAX_CARTON_BLOCKS,
    PAGE_BODY_HEIGHT_PT,
    block_height_pt,
    carton_count,
    customer_abbr,
    generate_shipping_mark_docx,
    shipping_mark_values,
    shipping_mark_warning,
)


def _data(invoice_no='KL-ZZ-261109-PR', destination='India', cartons=4, po_no=''):
    return {
        'invoice': {'invoice_no': invoice_no, 'po_no': po_no},
        'destination': destination,
        'packing_totals': {'cartons': cartons},
    }


class CountryCodeTests(unittest.TestCase):
    def test_english_and_chinese_names(self):
        self.assertEqual(country_code('India'), ('IN', True))
        self.assertEqual(country_code('  sri lanka '), ('LK', True))
        self.assertEqual(country_code('United States'), ('US', True))
        self.assertEqual(country_code('斯里兰卡'), ('LK', True))

    def test_unknown_falls_back_to_first_two_letters(self):
        self.assertEqual(country_code('Neverland'), ('NE', False))
        self.assertEqual(country_code(''), ('', False))

    def test_chinese_display_name(self):
        self.assertEqual(country_cn('India'), '印度')
        self.assertEqual(country_cn('  sri lanka '), '斯里兰卡')
        self.assertEqual(country_cn('United States'), '美国')
        self.assertEqual(country_cn('United Arab Emirates'), '阿联酋')

    def test_chinese_display_keeps_original_when_unmatched(self):
        self.assertEqual(country_cn('印度'), '印度')
        self.assertEqual(country_cn('Neverland'), 'Neverland')
        self.assertEqual(country_cn(''), '')


class ShippingMarkValueTests(unittest.TestCase):
    def test_mark_uses_last_order_segment_and_iso(self):
        values = shipping_mark_values(_data(destination='Sri Lanka'))
        self.assertEqual(values['abbr'], 'PR')
        self.assertEqual(values['iso2'], 'LK')
        self.assertEqual(values['mark'], 'KULON-PR.LK')
        self.assertTrue(values['iso_resolved'])

    def test_customer_abbr_ignores_empty_segments(self):
        self.assertEqual(customer_abbr('KL-XRJ-260916-SS'), 'SS')
        self.assertEqual(customer_abbr('KL-ZZ-261109-pr'), 'PR')
        self.assertEqual(customer_abbr(''), '')

    def test_cartons_fall_back_to_packing_rows(self):
        data = {'packing_totals': {'unknown_fields': ['cartons'], 'cartons': 0},
                'products_pl': [{'num_ctns': 2}, {'num_ctns': 3}]}
        self.assertEqual(carton_count(data), 5)

    def test_zero_or_unknown_cartons_generate_one_block(self):
        self.assertEqual(carton_count({'packing_totals': {'cartons': 0}}), 1)
        self.assertEqual(carton_count({}), 1)

    def test_warning_only_for_unresolved_destination(self):
        self.assertEqual(shipping_mark_warning(shipping_mark_values(_data())), '')
        warning = shipping_mark_warning(shipping_mark_values(_data(destination='Neverland')))
        self.assertIn('不是标准英文国名', warning)
        self.assertIn('NE', warning)


class ShippingMarkDocumentTests(unittest.TestCase):
    def test_two_blocks_per_page_and_carton_total(self):
        with tempfile.TemporaryDirectory() as tmp:
            path, values = generate_shipping_mark_docx(_data(cartons=4), tmp, 'KL-ZZ-261109-PR')
            self.assertTrue(os.path.isfile(path))
            document = Document(path)
            text = [p.text for p in document.paragraphs]
            self.assertEqual(values['cartons'], 4)
            marks = [line for line in text if line.startswith('唛头: ')]
            self.assertEqual(len(marks), 4)
            self.assertTrue(all(mark == '唛头: KULON-PR.IN' for mark in marks))
            self.assertEqual([line for line in text if line.startswith('第 ')],
                             ['第 1 箱\u3000共 4 箱', '第 2 箱\u3000共 4 箱',
                              '第 3 箱\u3000共 4 箱', '第 4 箱\u3000共 4 箱'])
            # Blocks 1, 3, 5 ... start a page, so four cartons give two pages.
            starts = [paragraph.paragraph_format.page_break_before
                      for paragraph in document.paragraphs if paragraph.text.startswith('唛头')]
            self.assertEqual(starts, [None, None, True, None])

    def test_one_block_fills_half_a_page(self):
        # Two blocks must fill the printable height without spilling over.
        self.assertEqual(BLOCKS_PER_PAGE, 2)
        self.assertEqual(block_height_pt(), 366.0)
        self.assertLessEqual(block_height_pt() * BLOCKS_PER_PAGE, PAGE_BODY_HEIGHT_PT)
        self.assertGreater(block_height_pt() * BLOCKS_PER_PAGE, PAGE_BODY_HEIGHT_PT - 12)

    def test_lines_are_drawn_larger_and_spaced_out(self):
        with tempfile.TemporaryDirectory() as tmp:
            path, _ = generate_shipping_mark_docx(_data(cartons=1), tmp, 'KL-ZZ-261109-PR')
            document = Document(path)
            lines = [paragraph for paragraph in document.paragraphs if paragraph.text]
            self.assertEqual([run.font.size.pt for paragraph in lines for run in paragraph.runs],
                             [size for _, size, _, _ in BLOCK_LINE_PLAN if size])
            # Exact line heights keep the block height identical for every carton.
            self.assertEqual([paragraph.paragraph_format.line_spacing.pt for paragraph in document.paragraphs],
                             [line for _, _, line, _ in BLOCK_LINE_PLAN])
            self.assertEqual([paragraph.paragraph_format.space_before.pt for paragraph in document.paragraphs],
                             [gap for _, _, _, gap in BLOCK_LINE_PLAN])

    def test_carton_cap_limits_blocks(self):
        self.assertEqual(min(carton_count({'packing_totals': {'cartons': 9999}}), MAX_CARTON_BLOCKS),
                         MAX_CARTON_BLOCKS)

    def test_po_number_is_written_when_present(self):
        with tempfile.TemporaryDirectory() as tmp:
            path, _ = generate_shipping_mark_docx(_data(cartons=1, po_no='PO-8891'), tmp)
            text = [p.text for p in Document(path).paragraphs]
            self.assertIn('PO NO.：PO-8891', text)

    def test_empty_po_number_written_as_non(self):
        with tempfile.TemporaryDirectory() as tmp:
            path, _ = generate_shipping_mark_docx(_data(cartons=1, po_no='   '), tmp)
            text = [p.text for p in Document(path).paragraphs]
            self.assertIn(f'PO NO.：{EMPTY_PO_TEXT}', text)

    def test_destination_printed_in_chinese(self):
        with tempfile.TemporaryDirectory() as tmp:
            path, values = generate_shipping_mark_docx(_data(cartons=1, destination='India'), tmp)
            text = [p.text for p in Document(path).paragraphs]
            self.assertEqual(values['destination_cn'], '印度')
            self.assertIn('目的地：印度', text)
            self.assertIn('唛头: KULON-PR.IN', text)


if __name__ == '__main__':
    unittest.main()
