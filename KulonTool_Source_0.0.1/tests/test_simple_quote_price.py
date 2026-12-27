from pathlib import Path

import pytest
from docx import Document

from core.word_quotation_generator import generate_word_quotation


@pytest.mark.parametrize('symbol', ['￥', '$', '€'])
def test_simple_quotation_exports_unit_prices_with_two_decimals(tmp_path, symbol):
    template = Path(__file__).resolve().parents[1] / 'templates/Quote from Kulon(Simple).docx'
    prices = [('90.29', '90.29'), ('111.28', '111.28'), ('7', '7.00'), ('2.675', '2.68')]
    products = [dict(model=f'TEST-PRICE-{index}', qty=1, unit_price=value,
                     gw=1, volume=0.01, lead_time='In Stock')
                for index, (value, _expected) in enumerate(prices)]
    output = tmp_path / 'simple-quote.docx'
    result = generate_word_quotation(str(template), str(output), {
        'quote_no': 'Q-TEST', 'quote_date': '2026-11-03',
        'purchaser': 'Synthetic Customer', 'currency_symbol': symbol,
        'products': products,
    })
    assert result['error'] is None
    document = Document(output)
    for index, (_value, expected) in enumerate(prices):
        row = next(row for table in document.tables for row in table.rows
                   if any(cell.text == f'TEST-PRICE-{index}' for cell in row.cells))
        # Both unit price and line amount must have the same two-decimal display.
        assert sum(cell.text == symbol + expected for cell in row.cells) == 2
