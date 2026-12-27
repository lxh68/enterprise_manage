# -*- coding: utf-8 -*-
"""PI product rows: no hard 10-row cap, no infinite retry, Word table scales.

Regression for the bug where importing a quotation with 24 products popped
"模板最多支持 10 行商品" forever: ``add_product_row_widgets`` returned without
adding a row while the caller's ``while`` loop kept retrying it.
"""
import tempfile
from types import MethodType, SimpleNamespace

from docx import Document

from config import DEFAULT_CONFIG
from core.pi_word_generator import generate_pi_docx
from ui import pi_tab_component


def _fake_tab(limit=200, add_fail_at=None):
    """A PI tab with widget creation replaced by a bounded fake."""
    tab = SimpleNamespace(
        ctx=SimpleNamespace(extended_max_product_rows=limit),
        product_entries=[],
    )
    calls = {"n": 0}

    def fake_add(self, *, warn=True):
        calls["n"] += 1
        if add_fail_at is not None and len(self.product_entries) >= add_fail_at:
            return False
        self.product_entries.append(SimpleNamespace(name=None))
        return True

    tab.add_product_row_widgets = MethodType(fake_add, tab)
    tab._ensure_product_rows = MethodType(
        pi_tab_component.PITabComponent._ensure_product_rows, tab
    )
    return tab, calls


def test_default_cap_allows_a_24_line_quotation():
    # The old value was 10; the Word template has no fixed row count.
    assert DEFAULT_CONFIG["template_settings"]["extended_max_product_rows"] >= 24


def test_ensure_product_rows_expands_to_24_without_error():
    tab, calls = _fake_tab()
    assert tab._ensure_product_rows(24) is True
    assert len(tab.product_entries) == 24
    assert calls["n"] == 24


def test_ensure_product_rows_rejects_count_over_cap_without_looping():
    tab, calls = _fake_tab(limit=200)
    assert tab._ensure_product_rows(201) is False
    assert calls["n"] == 0


def test_ensure_product_rows_stops_immediately_when_add_fails():
    # This is the exact dead-loop guard: a failed add must not be retried.
    tab, calls = _fake_tab(limit=200, add_fail_at=3)
    assert tab._ensure_product_rows(10) is False
    assert len(tab.product_entries) == 3
    # 3 successful adds + 1 rejected add, then the loop exits. The important
    # part is that it is bounded: it does not retry the rejected add forever.
    assert calls["n"] == 4


def _invoice_data(product_count):
    products = [
        {
            "category": "Switching Power Supply",
            "model": f"LRS-{35 + i}-12",
            "qty": 100,
            "unit_price": 6.0,
            "line_amount": 600.0,
        }
        for i in range(product_count)
    ]
    return {
        "buyer": {
            "company_name": "BEXTROM",
            "address_detail": "Bogota, Colombia",
            "address_country": "哥伦比亚",
            "attn": "Angel Varon",
            "tel": "",
            "email": "",
        },
        "invoice": {
            "invoice_no": "KL-QJR-261203-Bextrom",
            "po_no": "",
            "offering_date": "03-Dec-26",
            "kulon_attn": "Helen",
        },
        "terms": {
            "quotation_valid": "20-Dec-26",
            "payment_terms": "TT in advance",
            "price_term": "EXW",
            "packing_qty_cartons": "592 PCS / 14 Cartons",
            "packing_gw_volume": "G.W.: 189.48 KGS Volume: 0.340 CBM",
            "lead_time": "In stock",
            "shipping_method": "By Express",
        },
        "products": products,
        "fees": {
            "bank_fee": 20.0,
            "freight_fee": 4.5,
            "co_bl_fee": 0.0,
            "total": 600.0 * product_count + 24.5,
            "total_label": "TOTAL",
            "currency_symbol": "$",
        },
        "currency_code": "USD",
        "bank": {
            "beneficiary": "HANGZHOU KULON ELECTRONICS CO.,LTD.",
            "account_no": "33020010201000030537",
            "bank_name": "ZHEJIANG TAILONG COMMERCIAL BANK CO.,LTD.",
            "swift_code": "ZJTLCNBH",
            "bank_address": "No. 188, Nanguan Avenue, Luqiao District",
        },
    }


def test_pi_docx_expands_table_for_24_products():
    """24 products must all appear, and the fee/bank blocks must not be lost."""
    data = _invoice_data(24)
    out_dir = tempfile.mkdtemp(prefix="kulon-pi-24-")
    path = generate_pi_docx(data, out_dir, data["invoice"]["invoice_no"])
    table = Document(path).tables[0]
    text = "\n".join(cell.text for row in table.rows for cell in row.cells)

    for product in data["products"]:
        assert product["model"] in text, f"missing product {product['model']}"
    assert "TOTAL" in text
    assert "TT in advance" in text
    assert "ZJTLCNBH" in text
    # Template starts with 2 product rows; 22 extra rows must have been cloned.
    assert len(table.rows) >= 45
