"""Only launched in an isolated temporary service environment."""
import os
from pathlib import Path
import tempfile
import unittest
from docx import Document
from docx.oxml.ns import qn

assert os.environ.get('KULONTOOL_CONTROLLED_ROLE') == 'service'
assert os.environ.get('KULONTOOL_DATA_DIR') and os.environ.get('KULONTOOL_BUSINESS_ROOT')
from core.pi_word_generator import generate_cipl_docx, generate_pi_docx, CIPL_WORD_TEMPLATE, PI_WORD_TEMPLATE
from core.word_quotation_generator import generate_word_quotation
from config import TEMPLATE_QUOTE_WORD_DETAILED, TEMPLATE_QUOTE_WORD_SIMPLE


def sample():
    return {'buyer': {'company_name': 'Synthetic Electronics Ltd', 'attn': 'Test Contact',
                     'address': 'PO Box 123 Synthetic Industrial Park 12 Market Road Cape Town South Africa',
                     'tel': '+00 123456789', 'email': 'test@example.invalid'},
            'invoice': {'invoice_no': 'SYNTHETIC-CI-20261028', 'po_no': 'TEST-PO-12',
                        'offering_date': '28-Oct-26', 'kulon_attn': 'Test Operator'},
            'terms': {'price_term': 'EXW Hangzhou', 'payment_terms': 'TT in advance'},
            'currency_code': 'EUR', 'fees': {'currency_symbol': '€'},
            'products': [{'model': 'TEST-24', 'qty': 10, 'unit_price': 2.5, 'line_amount': 25}],
            'products_pl': [{'model': 'TEST-24', 'qty': 10, 'num_ctns': 1, 'gw': 2, 'nw': 1, 'volume': .01}]}


class CiplFontTests(unittest.TestCase):
    def test_pi_item_fee_and_total_cells_have_no_printable_borders(self):
        for count in (1, 2, 8):
            data = sample()
            data['products'] = [dict(data['products'][0], model=f'TEST-{n}') for n in range(count)]
            with self.subTest(count=count), tempfile.TemporaryDirectory() as tmp:
                doc = Document(generate_pi_docx(data, tmp))
                table = doc.tables[0]
                template = Document(PI_WORD_TEMPLATE).tables[0]
                self.assertEqual(table.rows[0]._tr.xml, template.rows[0]._tr.xml)
                for row in table.rows[16:26+max(0, count-2)]:
                    for cell in row.cells:
                        borders = cell._tc.tcPr.find(qn('w:tcBorders'))
                        self.assertIsNotNone(borders)
                        for side in ('top','left','bottom','right','insideH','insideV'):
                            self.assertEqual(borders.find(qn('w:'+side)).get(qn('w:val')), 'nil')
                self.assertIn('Bank Fee', table._tbl.xml)
                self.assertIn('TEST-0', table._tbl.xml)
                self.assertEqual(dict(table.rows[16].cells[0]._tc.tcPr.find(qn('w:shd')).attrib),
                                 dict(template.rows[16].cells[0]._tc.tcPr.find(qn('w:shd')).attrib))

    def test_pl_detail_and_total_numbers_are_readable_without_shrink_to_fit(self):
        for count in (2, 8):
            data = sample()
            data['products_pl'] = [dict(data['products_pl'][0], model=f'TEST-{n}', qty=130,
                                       gw=16.12, nw=15.60, volume=.03) for n in range(count)]
            with self.subTest(count=count), tempfile.TemporaryDirectory() as tmp:
                table = Document(generate_cipl_docx(data, tmp)).tables[1]
                for index in [*range(18, 18+count), 24+max(0, count-6)]:
                    for column in (10, 13, 16, 20, 24):
                        cell = table.rows[index].cells[column]
                        self.assertIsNone(cell._tc.tcPr.find(qn('w:tcFitText')))
                        for p in cell.paragraphs:
                            for run in p.runs:
                                if run.text:
                                    self.assertEqual(run.font.size.pt, 9)
                                    self.assertEqual(run.font.name, 'Arial')
                                    self.assertFalse(run._r.xpath('./w:rPr/w:fitText | ./w:rPr/w:w'))
                self.assertEqual(table.rows[18].cells[16].text, '16.12')
                self.assertEqual(table.rows[18].cells[24].text, '0.030')

    def test_pl_detail_and_total_text_use_the_same_readable_font(self):
        data = sample()
        data['products_pl'] = [dict(data['products_pl'][0], category='Switching Power Supply',
                                    model='RSD-60H-24', qty=100, num_ctns=3,
                                    gw=32.66, nw=32, volume=.05)]
        with tempfile.TemporaryDirectory() as tmp:
            table = Document(generate_cipl_docx(data, tmp)).tables[1]
            for row_index in (18, 24):
                for column in (0, 1, 6, 10, 11, 13, 15, 16, 18, 20, 22, 24, 26):
                    cell = table.rows[row_index].cells[column]
                    self.assertIsNone(cell._tc.tcPr.find(qn('w:tcFitText')))
                    for paragraph in cell.paragraphs:
                        for run in paragraph.runs:
                            if run.text:
                                self.assertEqual(run.font.size.pt, 9)
                                self.assertEqual(run.font.name, 'Arial')
                                self.assertFalse(run._r.xpath('./w:rPr/w:fitText | ./w:rPr/w:w'))

    def test_both_customer_blocks_have_one_font_size_and_can_wrap(self):
        with tempfile.TemporaryDirectory() as tmp:
            doc = Document(generate_cipl_docx(sample(), tmp))
            template = Document(CIPL_WORD_TEMPLATE)
            for index, table in enumerate(doc.tables[:2]):
                for row in table.rows[6:12]:
                    for cell in row.cells:
                        if cell._tc is not row.cells[0]._tc:
                            self.assertIsNone(cell._tc.get_or_add_tcPr().find(qn('w:noWrap')))
                        self.assertIsNone(cell._tc.get_or_add_tcPr().find(qn('w:tcFitText')))
                        for paragraph in cell.paragraphs:
                            for run in paragraph.runs:
                                if run.text.strip():
                                    self.assertEqual(run.font.size.pt, 9)
                                    self.assertEqual(run.font.name, 'Arial')
                # Title and existing page design are outside the normalization range.
                self.assertEqual(table.rows[0]._tr.xml, template.tables[index].rows[0]._tr.xml)
                text = '\n'.join(cell.text for row in table.rows[6:12] for cell in row.cells)
                for value in ('Synthetic Electronics', 'Test Contact', 'SYNTHETIC-CI-20261028', 'TT in advance'):
                    self.assertIn(value, text)

    def test_long_values_are_preserved_without_font_shrinking(self):
        data = sample()
        data['buyer']['company_name'] = 'Long Synthetic Company ' * 5
        data['invoice']['po_no'] = 'LONG-PO-' * 12
        with tempfile.TemporaryDirectory() as tmp:
            doc = Document(generate_cipl_docx(data, tmp))
            for table, column in ((doc.tables[0], 3), (doc.tables[1], 4)):
                cell = table.rows[6].cells[column]
                self.assertEqual(cell.text, data['buyer']['company_name'])
                self.assertTrue(all(run.font.size.pt == 9 for p in cell.paragraphs for run in p.runs if run.text))

    def test_both_quote_templates_export_non_usd_amounts(self):
        for template in (TEMPLATE_QUOTE_WORD_SIMPLE, TEMPLATE_QUOTE_WORD_DETAILED):
            with tempfile.TemporaryDirectory() as tmp:
                target = str(Path(tmp)/'euro-quote.docx')
                result = generate_word_quotation(template, target, {
                    'quote_no': 'SYNTHETIC-EUR', 'currency_code': 'EUR', 'currency_symbol': '€',
                    'products': [{'model': 'TEST-24', 'qty': 10, 'unit_price': 2.5, 'amount': 25}]})
                self.assertIsNone(result['error'])
                self.assertEqual(result['totals']['amount'], 25)
                text = Document(target)._element.xml
                self.assertIn('€', text)


if __name__ == '__main__':
    unittest.main()
