# -*- coding: utf-8 -*-
"""CI & PL Word: coloured bands print without borders, info values line up."""

import tempfile
import unittest

from docx import Document
from docx.oxml.ns import qn

from core.pi_word_generator import generate_cipl_docx

W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'


def _sample(products=1):
    rows = [
        {'category': 'Switching Power Supply', 'model': f'DZ-40-{100 + i}',
         'qty': 5, 'unit_price': 5.65, 'line_amount': 28.25}
        for i in range(products)
    ]
    packing = [
        {'category': 'Switching Power Supply', 'model': f'DZ-40-{100 + i}',
         'num_ctns': 1, 'qty': 5, 'gw': 2.0, 'nw': 0.95, 'volume': 0.02}
        for i in range(products)
    ]
    return {
        'buyer': {
            'company_name': 'VINA ALPHA EQUIPMENT',
            'address_detail': 'Số 9, ngõ 169/52 Đại Mỗ, Quận Nam Từ Liêm',
            'address_country': '越南',
            'attn': 'Hải Nguyễn',
            'tel': '0929640863',
            'email': 'hainguyen@alphavina.com',
        },
        'destination': '越南',
        'invoice': {'invoice_no': 'KL-XXH-261109-VAE', 'po_no': '',
                    'offering_date': '09-Nov-26', 'kulon_attn': 'Chloe'},
        'terms': {'price_term': 'EXW', 'payment_terms': 'TT in advance',
                  'shipping_method': 'By Express'},
        'products': rows,
        'products_pl': packing,
        'fees': {'bank_fee': 20.0, 'freight_fee': 4.5, 'co_bl_fee': 0.0,
                 'total': 52.75, 'currency_symbol': '$'},
        'currency_code': 'USD',
        'bank': {'beneficiary': 'HANGZHOU KULON ELECTRONICS CO.,LTD.',
                 'account_no': '33020010201000030537',
                 'bank_name': 'ZHEJIANG TAILONG COMMERCIAL BANK CO.,LTD.',
                 'swift_code': 'ZJTLCNBH',
                 'bank_address': 'No. 188, Nanguan Avenue, Luqiao District'},
    }


def _borders(cell):
    properties = cell._tc.find(qn('w:tcPr'))
    if properties is None:
        return {}
    edges = properties.find(qn('w:tcBorders'))
    if edges is None:
        return {}
    return {edge.tag.split('}')[1]: (edge.get(qn('w:val')), edge.get(qn('w:color')))
            for edge in edges}


def _raw_borders(tc):
    properties = tc.find(qn('w:tcPr'))
    if properties is None:
        return {}
    edges = properties.find(qn('w:tcBorders'))
    if edges is None:
        return {}
    return {edge.tag.split('}')[1]: (edge.get(qn('w:val')), edge.get(qn('w:color')))
            for edge in edges}


def _values(cell):
    return {side: value[0] for side, value in _borders(cell).items()}


def _colors(cell):
    return {side: value[1] for side, value in _borders(cell).items()}


def _value(value):
    return value


class CiplLayoutTests(unittest.TestCase):
    def _generate(self, products=1):
        tmp = tempfile.mkdtemp()
        path = generate_cipl_docx(_sample(products), tmp, 'KL-XXH-261109-VAE')
        return Document(path)

    def test_coloured_bands_hide_gridlines_with_fill_coloured_borders(self):
        """A nil border lets Word draw grey gridlines; a fill-coloured line does not."""
        document = self._generate()
        ci, pl = document.tables[0], document.tables[1]
        for table, header_rows, total_row in ((ci, (14, 15), 24), (pl, (18,), 25)):
            for row_no in list(header_rows) + [total_row]:
                for cell in table.rows[row_no - 1].cells:
                    edges = _borders(cell)
                    for side in ('top', 'left', 'bottom', 'right'):
                        self.assertEqual(edges.get(side, ('none', None))[0], 'single',
                                         f'row {row_no} {side} would show a gridline')
                    self.assertEqual(_colors(cell).get('left'), '1E376A' if row_no in header_rows else 'C7E4B3')

    def test_header_band_bottom_edge_is_black(self):
        document = self._generate()
        # Raw w:tc elements: the first header cell is vertically merged, so
        # table.rows[...].cells[0] resolves to the merge origin one row above.
        for table, last_header_row in ((document.tables[0], 15), (document.tables[1], 18)):
            row = table.rows[last_header_row - 1]
            for tc in row._tr.findall(qn('w:tc')):
                self.assertEqual(_raw_borders(tc).get('bottom'), ('single', '000000'))
        # The two CI header rows must not be separated by a printed line.
        for tc in document.tables[0].rows[13]._tr.findall(qn('w:tc')):
            self.assertEqual(_raw_borders(tc).get('bottom'), ('single', '1E376A'))

    def test_total_band_top_edge_is_black(self):
        document = self._generate()
        for table, total_row in ((document.tables[0], 24), (document.tables[1], 25)):
            cell = table.rows[total_row - 1].cells[0]
            self.assertEqual(_values(cell).get('top'), 'single')
            self.assertEqual(_colors(cell).get('top'), '000000')

    def test_pl_bottom_total_bar_top_edge_is_invisible(self):
        document = self._generate()
        pl = document.tables[1]
        cell = pl.rows[33].cells[0]
        # Painted in the band colour: nothing prints and no gridline shows.
        self.assertEqual(_colors(cell).get('top'), 'C7E4B3')

    def test_item_rows_keep_black_grid(self):
        document = self._generate()
        ci, pl = document.tables[0], document.tables[1]
        for table, row_no in ((ci, 16), (pl, 19)):
            edges = _borders(table.rows[row_no - 1].cells[0])
            for side in ('top', 'left', 'bottom', 'right'):
                self.assertEqual(edges.get(side), ('single', '000000'))

    def test_blue_band_row_is_filled(self):
        document = self._generate()
        cell = document.tables[0].rows[13].cells[0]
        shading = cell._tc.find(qn('w:tcPr')).find(qn('w:shd'))
        self.assertEqual(shading.get(qn('w:fill')), '1E376A')

    def test_attn_tel_email_values_align_with_destination(self):
        document = self._generate()
        ci, pl = document.tables[0], document.tables[1]
        for table in (ci, pl):
            reference = table.rows[7]._tr.tc_lst
            for row_index in (9, 10, 11):
                cells = table.rows[row_index]._tr.tc_lst
                self.assertEqual(cells[0].grid_span, reference[0].grid_span)
                self.assertEqual(cells[0].width, reference[0].width)
                self.assertEqual(cells[1].grid_span, reference[1].grid_span)
                self.assertEqual(cells[1].width, reference[1].width)
                value = table.rows[row_index].cells[cells[0].grid_span]
                self.assertEqual(value.paragraphs[0].paragraph_format.left_indent.twips, 0)

    def test_destination_prints_english_country(self):
        document = self._generate()
        pl_text = ''
        for row in document.tables[1].rows[6:9]:
            pl_text += ' '.join(cell.text for cell in row.cells)
        self.assertIn('Vietnam', pl_text)
        self.assertNotIn('越南', pl_text)

    def test_bank_block_follows_inserted_item_rows(self):
        document = self._generate(products=8)
        table = document.tables[0]
        texts = {' '.join(cell.text for cell in row.cells) for row in table.rows}
        joined = '\n'.join(texts)
        self.assertIn('HANGZHOU KULON ELECTRONICS CO.,LTD.', joined)
        # The bank block must sit below the Total row, not inside it.
        total_index = next(index for index, row in enumerate(table.rows)
                           if row.cells[0].text.strip() == 'Total:')
        beneficiary_index = next(index for index, row in enumerate(table.rows)
                                 if 'HANGZHOU KULON ELECTRONICS CO.,LTD.' in row.cells[-1].text)
        self.assertGreater(beneficiary_index, total_index)


if __name__ == '__main__':
    unittest.main()

    def test_missing_bank_record_keeps_the_template_bank_block(self):
        """A PI saved without a selected bank must not blank the payment details."""
        tmp = tempfile.mkdtemp()
        data = _sample(1)
        data['bank'] = {}
        document = Document(generate_cipl_docx(data, tmp, 'KL-XXH-261109-VAE'))
        table = document.tables[0]
        values = {label.strip(): value.strip() for label, value in
                  ((row.cells[0].text, row.cells[1].text) for row in table.rows[25:32])}
        self.assertEqual(values['Beneficiary:'], 'HANGZHOU KULON ELECTRONICS CO.,LTD.')
        self.assertEqual(values['Account No:'], '33020010201000030537')
        self.assertIn('ZHEJIANG TAILONG', values['Bank Name:'])
        self.assertEqual(values['Swift Code:'], 'ZJTLCNBH')
        self.assertIn('Nanguan Avenue', values['Bank Address:'])
