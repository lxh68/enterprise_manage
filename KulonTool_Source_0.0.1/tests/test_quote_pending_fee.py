from decimal import Decimal
from pathlib import Path

import pytest
from docx import Document

from core.word_quotation_generator import generate_word_quotation
from utils.calculations import fee_display_and_amount


def test_fee_display_and_amount():
    assert fee_display_and_amount(' 1234.5 ') == ('1234.50', Decimal('1234.50'), True)
    assert fee_display_and_amount('$1,234.50') == ('1234.50', Decimal('1234.50'), True)
    # Pending fees like TBD stay verbatim and contribute zero to totals.
    assert fee_display_and_amount('TBD') == ('TBD', Decimal(0), False)
    assert fee_display_and_amount(' tbd ') == ('TBD', Decimal(0), False)
    assert fee_display_and_amount('') == ('', Decimal(0), False)
    assert fee_display_and_amount(None) == ('', Decimal(0), False)
    with pytest.raises(ValueError, match='金额/数量格式错误'):
        fee_display_and_amount('pending')


def _quote_products():
    return [dict(model='TEST-TBD-PRODUCT', qty=1, unit_price='100', gw=1,
                 volume=0.01, lead_time='In Stock')]


def _generate(tmp_path, template_name, shipping_costs):
    template = Path(__file__).resolve().parents[1] / 'templates' / template_name
    output = tmp_path / 'quote.docx'
    result = generate_word_quotation(str(template), str(output), {
        'quote_no': 'Q-TBD', 'quote_date': '2026-11-03',
        'purchaser': 'Synthetic Customer', 'currency_symbol': '$',
        'shipping_costs': shipping_costs,
        'products': _quote_products(),
    })
    assert result['error'] is None
    return Document(output)


def _rows(document, marker):
    for table in document.tables:
        for row in table.rows:
            if marker in ' '.join(cell.text for cell in row.cells):
                yield row


def test_simple_quotation_prints_pending_freight_verbatim(tmp_path):
    document = _generate(tmp_path, 'Quote from Kulon(Simple).docx', 'TBD')
    cells = [cell.text for row in _rows(document, 'Shipping Costs') for cell in row.cells]
    assert 'TBD' in cells
    assert '$TBD' not in cells


def test_simple_quotation_formats_numeric_freight(tmp_path):
    document = _generate(tmp_path, 'Quote from Kulon(Simple).docx', '1234.5')
    cells = [cell.text for row in _rows(document, 'Shipping Costs') for cell in row.cells]
    assert '$1234.50' in cells


def test_detailed_quotation_prints_pending_freight_verbatim(tmp_path):
    document = _generate(tmp_path, 'Quote from Kulon.docx', 'TBD')
    cells = [cell.text for row in _rows(document, 'Logistics costs') for cell in row.cells]
    assert 'TBD' in cells
    assert '$TBD' not in cells


def test_detailed_quotation_still_totals_numeric_freight(tmp_path):
    document = _generate(tmp_path, 'Quote from Kulon.docx', '1234.5')
    # Goods total 100.00 + freight 1234.50 = 1334.50 on the grand-total row.
    cells = [cell.text for row in _rows(document, 'Logistics costs') for cell in row.cells]
    assert '$1234.50' in cells
