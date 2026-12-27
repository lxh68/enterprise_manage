from pathlib import Path

import pytest
from docx import Document

from core.excel_generator import get_buyer_address
from core.word_quotation_generator import generate_word_quotation


@pytest.mark.parametrize(('template', 'prints_address'),
                         [('Quote from Kulon(Simple).docx', False), ('Quote from Kulon.docx', True)])
def test_quote_keeps_original_address_without_localized_metadata(tmp_path, template, prints_address):
    address = '12 Example Street, Shah Alam, Selangor, Malaysia'
    buyer = {'address_detail': address, 'address_country': '马来西亚',
             'address_province_city': '雪兰莪'}
    selected = get_buyer_address(buyer, include_legacy_parts=False)
    assert selected == address
    assert buyer['address_country'] == '马来西亚'
    output = tmp_path / 'quote.docx'
    result = generate_word_quotation(
        str(Path(__file__).resolve().parents[1] / 'templates' / template), str(output),
        {'quote_no': 'Q-ADDRESS-TEST', 'quote_date': '2026-11-03',
         'purchaser': 'Synthetic Customer', 'address': selected,
         'products': [{'model': 'TEST', 'qty': 1, 'unit_price': 10}]})
    assert result['error'] is None
    document = Document(output)
    text = '\n'.join([p.text for p in document.paragraphs] +
                     [cell.text for table in document.tables for row in table.rows for cell in row.cells])
    if prints_address:
        assert address in text
    assert '马来西亚' not in text
    assert '雪兰莪' not in text


def test_explicit_address_and_original_chinese_address_are_preserved():
    assert get_buyer_address({'address': 'Canonical address', 'address_detail': 'Legacy',
                              'address_country': '马来西亚'}, include_legacy_parts=False) == 'Canonical address'
    assert get_buyer_address({'address_detail': '中国杭州市示例路'}, include_legacy_parts=False) == '中国杭州市示例路'
    assert get_buyer_address({'address_country': '马来西亚'}, include_legacy_parts=False) == ''


def test_legacy_address_merging_remains_available():
    assert get_buyer_address({'address_detail': 'Street', 'address_province_city': 'City',
                              'address_country': 'Country'}) == 'Street, City, Country'
