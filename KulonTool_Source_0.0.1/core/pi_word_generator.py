# -*- coding: utf-8 -*-
"""Fill Word templates for PI and CI/PL.

The Word templates are converted from the existing Excel templates and keep the
same row/column layout.  Fill positions intentionally mirror the old Excel cell
coordinates so the output stays visually aligned with the current documents.
"""

import os
import re
from copy import deepcopy
from typing import Any, Dict, List

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, Twips

from utils.word_tables import paint_band, set_printable_grid_borders
from config import TEMPLATES_DIR
from utils.calculations import money_amount, money_total, stored_invoice_total
from core.country_codes import country_en_name
from core.excel_generator import (
    format_currency_value,
    get_buyer_address,
    sanitize_filename_component,
)


_RUNTIME_TEMPLATES_DIR = (
    str(os.environ.get("KULONTOOL_TEMPLATES_DIR") or "").strip()
    or TEMPLATES_DIR
)
PI_WORD_TEMPLATE = os.path.join(_RUNTIME_TEMPLATES_DIR, "PI Template.docx")
CIPL_WORD_TEMPLATE = os.path.join(_RUNTIME_TEMPLATES_DIR, "CI & PL Template.docx")
DEFAULT_CATEGORY = "Switching Power Supply"
DEFAULT_HS_CODE_LE_1000W = "8504401400"
PL_PRODUCT_FONT_NAME = "Arial"
PL_PRODUCT_FONT_SIZE = 9.0
PL_NUMBER_FONT_SIZE = 9.0
CIPL_INFO_FONT_NAME = 'Arial'
CIPL_INFO_FONT_SIZE = 9.0
# Template shading of the two coloured bands; borders in these colours are
# invisible on paper but still stop Word's grey table gridlines (w:tcBorders).
CIPL_HEADER_FILL = '1E376A'
CIPL_TOTAL_FILL = 'C7E4B3'


def _col_index(col: str) -> int:
    value = 0
    for char in str(col).upper():
        if "A" <= char <= "Z":
            value = value * 26 + ord(char) - ord("A") + 1
    return max(value - 1, 0)


def _set_cell(
    table,
    row_no: int,
    col: str,
    value: Any,
    align=None,
    font_size=None,
    compact=False,
    font_name=None,
    bold=None,
    fit_text=False,
    no_wrap=False,
):
    row_idx = row_no - 1
    col_idx = _col_index(col)
    cell = table.rows[row_idx].cells[col_idx]
    text = str(value or "")
    paragraphs = cell.paragraphs
    if not paragraphs:
        paragraph = cell.add_paragraph()
        paragraphs = [paragraph]

    writable_run = None
    for paragraph in paragraphs:
        if align is not None:
            paragraph.alignment = align
        if compact:
            paragraph.paragraph_format.space_before = Pt(0)
            paragraph.paragraph_format.space_after = Pt(0)
            paragraph.paragraph_format.line_spacing = 1
        for run in paragraph.runs:
            run_xml = run._r.xml
            if "<w:drawing" in run_xml or "<w:pict" in run_xml:
                continue
            run.text = ""
            if writable_run is None:
                writable_run = run

    target = paragraphs[0]
    if writable_run is not None:
        writable_run.text = text
    else:
        writable_run = target.add_run(text)
    if font_size is not None and writable_run is not None:
        writable_run.font.size = Pt(font_size)
    if font_name is not None and writable_run is not None:
        writable_run.font.name = font_name
        writable_run._element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), font_name)
    if bold is not None and writable_run is not None:
        writable_run.bold = bold
    if fit_text:
        tc_pr = cell._tc.get_or_add_tcPr()
        for existing in tc_pr.findall(qn("w:tcFitText")):
            tc_pr.remove(existing)
        tc_pr.append(OxmlElement("w:tcFitText"))
    if no_wrap:
        tc_pr = cell._tc.get_or_add_tcPr()
        if tc_pr.find(qn("w:noWrap")) is None:
            tc_pr.append(OxmlElement("w:noWrap"))
    return cell


def _compact_text(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _split_address_lines(buyer: Dict[str, Any], max_lines: int = 3) -> List[str]:
    text = _compact_text(get_buyer_address(buyer))
    if not text:
        return [""] * max_lines

    words = text.split()
    target = max(28, (len(text) + max_lines - 1) // max_lines)
    lines = []
    current = []
    current_len = 0
    for word in words:
        extra = len(word) + (1 if current else 0)
        if current and current_len + extra > target and len(lines) < max_lines - 1:
            lines.append(" ".join(current))
            current = [word]
            current_len = len(word)
        else:
            current.append(word)
            current_len += extra
    lines.append(" ".join(current))
    return (lines + [""] * max_lines)[:max_lines]


def _compact_font_size(text: str, normal: float = 10.0) -> float:
    length = len(str(text or ""))
    if length > 72:
        return 7.0
    if length > 52:
        return 8.0
    if length > 36:
        return 9.0
    return normal


def _cipl_address_lines(buyer: Dict[str, Any], destination: Any) -> List[str]:
    lines = _split_address_lines(buyer, max_lines=2)
    if not any(lines):
        lines[0] = _compact_text(destination)
    return lines


def _set_cipl_address(table, row_numbers: tuple[int, int], col: str, lines: List[str]):
    """Write both address lines without overwriting vertically merged cells."""
    first_row, second_row = row_numbers
    first_cell = table.rows[first_row - 1].cells[_col_index(col)]
    second_cell = table.rows[second_row - 1].cells[_col_index(col)]
    if first_cell._tc is second_cell._tc:
        value = "\n".join(line for line in lines if line)
        _set_cell(
            table,
            first_row,
            col,
            value,
            WD_ALIGN_PARAGRAPH.LEFT,
            _compact_font_size(value, normal=8.0),
            True,
        )
        return
    for row_no, address_line in zip(row_numbers, lines):
        _set_cell(
            table,
            row_no,
            col,
            address_line,
            WD_ALIGN_PARAGRAPH.LEFT,
            _compact_font_size(address_line, normal=8.0),
            True,
        )


def _grid_starts(row):
    """Grid column index where each cell of the row starts."""
    starts = []
    column = 0
    for tc in row._tr.findall(qn('w:tc')):
        starts.append(column)
        span = 1
        properties = tc.find(qn('w:tcPr'))
        if properties is not None:
            merged = properties.find(qn('w:gridSpan'))
            if merged is not None:
                try:
                    span = int(merged.get(qn('w:val')) or 1)
                except (TypeError, ValueError):
                    span = 1
        column += span
    return starts


def _align_information_values(table, rows=(9, 10, 11), reference_row=7):
    """Align both cell boundaries and text with the Destination value.

    Move only the boundary between the label and its value. The combined
    span stays unchanged, preserving the right-hand invoice information.
    Apply after filling values because the template uses the old grid indices.
    """
    grid = table._tbl.find(qn('w:tblGrid'))
    if grid is None or reference_row >= len(table.rows):
        return
    widths = [int(column.get(qn('w:w')) or 0)
              for column in grid.findall(qn('w:gridCol'))]
    reference_starts = _grid_starts(table.rows[reference_row])
    if len(reference_starts) < 2:
        return
    reference_column = reference_starts[1]
    for row_index in rows:
        if row_index >= len(table.rows):
            continue
        row = table.rows[row_index]
        cells = row._tr.findall(qn('w:tc'))
        starts = _grid_starts(row)
        if len(cells) < 2:
            continue
        value_end = starts[1] + cells[1].grid_span
        if not starts[0] < reference_column < value_end:
            continue
        cells[0].grid_span = reference_column - starts[0]
        cells[1].grid_span = value_end - reference_column
        cells[0].width = Twips(sum(widths[starts[0]:reference_column]))
        cells[1].width = Twips(sum(widths[reference_column:value_end]))
        for paragraph in row.cells[reference_column].paragraphs:
            paragraph.paragraph_format.left_indent = Twips(0)


def _format_cipl_information(table):
    """Keep both sides of the CI/PL information block readable at the same size."""
    seen = set()
    for row in table.rows[6:12]:
        for height in row._tr.get_or_add_trPr().findall(qn('w:trHeight')):
            height.set(qn('w:hRule'), 'atLeast')
        for cell in row.cells:
            if cell._tc in seen:
                continue
            seen.add(cell._tc)
            properties = cell._tc.get_or_add_tcPr()
            for tag in ('w:tcFitText', 'w:noWrap'):
                for element in properties.findall(qn(tag)):
                    properties.remove(element)
            if cell._tc is row.cells[0]._tc:
                # The narrow PL label cell otherwise wraps the colon in "Destination:".
                margins = properties.find(qn('w:tcMar'))
                if margins is None:
                    margins = OxmlElement('w:tcMar')
                    properties.append(margins)
                for side in ('left', 'right'):
                    element = margins.find(qn('w:' + side))
                    if element is None:
                        element = OxmlElement('w:' + side)
                        margins.append(element)
                    element.set(qn('w:w'), '40')
                    element.set(qn('w:type'), 'dxa')
                properties.append(OxmlElement('w:noWrap'))
            for paragraph in cell.paragraphs:
                paragraph.paragraph_format.space_before = Pt(0)
                paragraph.paragraph_format.space_after = Pt(0)
                paragraph.paragraph_format.line_spacing = 1
                for run in paragraph.runs:
                    if run._r.xpath('.//w:drawing | .//w:pict'):
                        continue
                    run.font.name = CIPL_INFO_FONT_NAME
                    run.font.size = Pt(CIPL_INFO_FONT_SIZE)
                    rpr = run._r.get_or_add_rPr()
                    rpr.rFonts.set(qn('w:eastAsia'), CIPL_INFO_FONT_NAME)
                    size_cs = rpr.find(qn('w:szCs'))
                    if size_cs is None:
                        size_cs = OxmlElement('w:szCs')
                        rpr.append(size_cs)
                    size_cs.set(qn('w:val'), str(int(CIPL_INFO_FONT_SIZE * 2)))
                    for tag in ('w:fitText', 'w:w'):
                        for element in rpr.findall(qn(tag)):
                            rpr.remove(element)
    _align_information_values(table)


def _clone_row(table, row_idx: int, insert_idx: int):
    cloned = deepcopy(table.rows[row_idx]._tr)
    table._tbl.insert(insert_idx, cloned)


def _remove_row(table, row_no: int):
    row = table.rows[row_no - 1]._tr
    row.getparent().remove(row)


def _ensure_row_capacity(table, block_start_row: int, block_size: int, item_count: int) -> int:
    extra = max(0, item_count - block_size)
    if extra:
        template_idx = block_start_row - 1 + block_size - 1
        insert_idx = template_idx + 1
        for _ in range(extra):
            _clone_row(table, template_idx, insert_idx)
            insert_idx += 1
    return extra


def _as_float(value: Any) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _fmt_qty(value: Any) -> str:
    number = _as_float(value)
    if number.is_integer():
        return str(int(number))
    return f"{number:g}"


def _fmt_decimal(value: Any, digits: int = 2) -> str:
    return f"{_as_float(value):.{digits}f}"


def _currency_symbol(data: Dict[str, Any]) -> str:
    fees = data.get("fees") or {}
    symbol = str(fees.get("currency_symbol") or "$").strip()
    code = str(
        data.get("currency_code")
        or (data.get("bank") or {}).get("currency_code")
        or ""
    ).upper()
    if code in {"RMB", "CNY"}:
        return "￥"
    return symbol


def _ci_currency_symbol(data: Dict[str, Any]) -> str:
    return _currency_symbol(data)


def _pl_destination_country(data: Dict[str, Any]) -> str:
    buyer = data.get("buyer") or {}
    return (country_en_name(_compact_text(buyer.get("address_country")))
            or _compact_text(data.get("destination")))


def _currency_code(data: Dict[str, Any]) -> str:
    bank = data.get("bank") or {}
    return data.get("currency_code") or bank.get("currency_code") or ""


def _bank_details_text(data: Dict[str, Any]) -> str:
    bank = data.get("bank") or {}
    keys = ("beneficiary", "account_no", "bank_name", "bank_address", "swift_code")
    if not any(bank.get(key) for key in keys):
        return ""
    existing = str(data.get("bank_details") or "").strip()
    if existing:
        return existing
    return (
        f"Beneficiary: {bank.get('beneficiary', '')}\n"
        f"Account No: {bank.get('account_no', '')}\n"
        f"Bank Name: {bank.get('bank_name', '')}\n"
        f"Bank Address: {bank.get('bank_address', '')}\n"
        f"Swift Code: {bank.get('swift_code', '')}"
    )


def _bank_value(data: Dict[str, Any], key: str) -> str:
    bank = data.get("bank") or {}
    value = bank.get(key)
    if value in (None, "") and key == "beneficiary_address":
        value = data.get("beneficiary_address")
    if key in {"bank_address", "beneficiary_address"}:
        return re.sub(r"[ \t]+", " ", str(value or "").replace("\r", "")).strip()
    return _compact_text(value)


def _bank_address_lines(data: Dict[str, Any]) -> List[str]:
    address = _bank_value(data, "bank_address")
    if not address:
        return ["", ""]
    parts = [part.strip() for part in re.split(r"\r?\n+", address) if part.strip()]
    if len(parts) <= 1:
        return [address, ""]
    return [parts[0], " ".join(parts[1:])]


def _products_from_invoice_data(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    products = []
    for product in data.get("products", []) or []:
        products.append(
            {
                "category": product.get("category") or DEFAULT_CATEGORY,
                "model": product.get("model") or product.get("name") or "",
                "qty": product.get("qty", ""),
                "unit_price": product.get("unit_price", ""),
                "line_amount": product.get("line_amount", product.get("total_price", "")),
            }
        )
    return products


def _fill_pi_product_rows(table, products: List[Dict[str, Any]], data: Dict[str, Any]) -> int:
    block_start = 20
    block_size = 2
    extra = _ensure_row_capacity(table, block_start, block_size, len(products))
    currency_symbol = _currency_symbol(data)
    total_rows = max(block_size, len(products))

    for idx in range(total_rows):
        row_no = block_start + idx
        product = products[idx] if idx < len(products) else {}
        _set_cell(table, row_no, "A", product.get("category", ""), WD_ALIGN_PARAGRAPH.CENTER)
        _set_cell(table, row_no, "E", product.get("model", ""), WD_ALIGN_PARAGRAPH.CENTER)
        _set_cell(table, row_no, "H", _fmt_qty(product.get("qty", "")) if product else "", WD_ALIGN_PARAGRAPH.CENTER)
        _set_cell(
            table,
            row_no,
            "J",
            format_currency_value(product.get("unit_price", ""), currency_symbol) if product else "",
        )
        _set_cell(
            table,
            row_no,
            "N",
            format_currency_value(product.get("line_amount", ""), currency_symbol) if product else "",
        )
    return extra


def _remove_pi_item_borders(table, last_row):
    """Keep PI artwork, but suppress printable item/fee/total borders in PDF."""
    seen = set()
    for row in table.rows[16:last_row]:
        for cell in row.cells:
            if cell._tc in seen:
                continue
            seen.add(cell._tc)
            properties = cell._tc.get_or_add_tcPr()
            borders = properties.find(qn('w:tcBorders'))
            if borders is None:
                borders = OxmlElement('w:tcBorders')
                properties.append(borders)
            for edge in list(borders):
                borders.remove(edge)
            for side in ('top', 'left', 'bottom', 'right', 'insideH', 'insideV'):
                edge = OxmlElement('w:' + side)
                edge.set(qn('w:val'), 'nil')
                borders.append(edge)


def _format_pl_cell(cell, font_size):
    """Keep PL detail text readable instead of inheriting template shrink-to-fit."""
    for height in cell._tc.getparent().get_or_add_trPr().findall(qn('w:trHeight')):
        height.set(qn('w:hRule'), 'atLeast')
    properties = cell._tc.get_or_add_tcPr()
    for tag in ('w:tcFitText', 'w:noWrap'):
        for element in properties.findall(qn(tag)):
            properties.remove(element)
    margins = properties.find(qn('w:tcMar'))
    if margins is None:
        margins = OxmlElement('w:tcMar')
        properties.append(margins)
    for side in ('left', 'right'):
        margin = margins.find(qn('w:' + side))
        if margin is None:
            margin = OxmlElement('w:' + side)
            margins.append(margin)
        margin.set(qn('w:w'), '20')
        margin.set(qn('w:type'), 'dxa')
    for paragraph in cell.paragraphs:
        for run in paragraph.runs:
            if run._r.xpath('.//w:drawing | .//w:pict'):
                continue
            run.font.size = Pt(font_size)
            run.font.name = PL_PRODUCT_FONT_NAME
            rpr = run._r.get_or_add_rPr()
            rpr.rFonts.set(qn('w:eastAsia'), PL_PRODUCT_FONT_NAME)
            size_cs = rpr.find(qn('w:szCs'))
            if size_cs is None:
                size_cs = OxmlElement('w:szCs')
                rpr.append(size_cs)
            size_cs.set(qn('w:val'), str(int(font_size * 2)))
            for tag in ('w:fitText', 'w:w'):
                for element in rpr.findall(qn(tag)):
                    rpr.remove(element)


def _format_pl_number(cell):
    """Compatibility wrapper for existing numeric-cell callers and tests."""
    _format_pl_cell(cell, PL_NUMBER_FONT_SIZE)


def generate_pi_docx(data: Dict[str, Any], output_dir: str, invoice_no: str = "") -> str:
    if not os.path.exists(PI_WORD_TEMPLATE):
        raise FileNotFoundError(f"Word 模板不存在: {PI_WORD_TEMPLATE}")

    doc = Document(PI_WORD_TEMPLATE)
    table = doc.tables[0]
    buyer = data.get("buyer") or {}
    invoice = data.get("invoice") or {}
    fees = data.get("fees") or {}
    terms = data.get("terms") or {}
    products = _products_from_invoice_data(data)

    company_name = _compact_text(buyer.get("company_name", ""))
    _set_cell(
        table,
        8,
        "B",
        company_name,
        WD_ALIGN_PARAGRAPH.LEFT,
        _compact_font_size(company_name),
    )
    address_lines = _split_address_lines(buyer)
    for row_no, address_line in zip((9, 10, 11), address_lines):
        _set_cell(
            table,
            row_no,
            "B",
            address_line,
            WD_ALIGN_PARAGRAPH.LEFT,
            _compact_font_size(address_line, normal=9.0),
        )
    _set_cell(table, 13, "B", buyer.get("attn", ""), WD_ALIGN_PARAGRAPH.LEFT)
    _set_cell(table, 14, "B", buyer.get("tel", ""), WD_ALIGN_PARAGRAPH.LEFT)
    _set_cell(table, 15, "B", buyer.get("email", ""), WD_ALIGN_PARAGRAPH.LEFT)

    _set_cell(table, 8, "M", invoice.get("invoice_no", invoice_no))
    _set_cell(table, 9, "M", invoice.get("po_no", ""))
    _set_cell(table, 10, "M", invoice.get("offering_date", ""))
    _set_cell(table, 11, "M", invoice.get("kulon_attn", ""))
    _set_cell(table, 18, "J", _currency_code(data), WD_ALIGN_PARAGRAPH.CENTER)
    _set_cell(table, 18, "N", _currency_code(data), WD_ALIGN_PARAGRAPH.CENTER)

    offset = _fill_pi_product_rows(table, products, data)
    row_shift = lambda row: row + offset
    currency_symbol = _currency_symbol(data)

    _set_cell(table, row_shift(23), "N", format_currency_value(fees.get("bank_fee", 0), currency_symbol))
    _set_cell(table, row_shift(24), "N", format_currency_value(fees.get("freight_fee", fees.get("freight", 0)), currency_symbol))
    _set_cell(table, row_shift(25), "N", format_currency_value(fees.get("co_bl_fee", 0), currency_symbol))
    _set_cell(table, row_shift(26), "A", fees.get("total_label", ""))
    _set_cell(
        table,
        row_shift(26),
        "N",
        format_currency_value(stored_invoice_total(fees), currency_symbol),
    )
    _set_cell(table, row_shift(28), "C", terms.get("quotation_valid", ""))
    _set_cell(table, row_shift(29), "C", terms.get("payment_terms", ""))
    _set_cell(table, row_shift(30), "C", terms.get("price_term", ""))
    _set_cell(table, row_shift(31), "C", terms.get("packing_qty_cartons", ""))
    _set_cell(table, row_shift(32), "C", terms.get("packing_gw_volume", ""))
    _set_cell(table, row_shift(28), "K", terms.get("lead_time", ""), WD_ALIGN_PARAGRAPH.CENTER)
    _set_cell(table, row_shift(29), "K", terms.get("shipping_method", ""), WD_ALIGN_PARAGRAPH.CENTER)

    # The current template gives each bank field its own row so long addresses
    # do not overwrite the next field.
    bank_rows = {
        "beneficiary": 35,
        "account_no": 36,
        "bank_name": 37,
        "swift_code": 40,
        "beneficiary_address": 41,
    }
    for key, base_row in bank_rows.items():
        value = _bank_value(data, key)
        if not value:
            continue
        _set_cell(
            table,
            row_shift(base_row),
            "C",
            value,
            font_size=8.0,
            compact=True,
            bold=key in {"beneficiary", "account_no", "bank_name"},
        )
    bank_address_lines = _bank_address_lines(data)
    if any(bank_address_lines):
        for idx, address_line in enumerate(bank_address_lines):
            _set_cell(
                table,
                row_shift(38 + idx),
                "C",
                address_line,
                font_size=8.0,
                compact=True,
                bold=True,
            )

    _remove_pi_item_borders(table, row_shift(26))

    safe_no = sanitize_filename_component(invoice_no or invoice.get("invoice_no", "") or "Untitled")
    output_path = os.path.join(output_dir, f"{safe_no}.docx")
    doc.save(output_path)
    return output_path


def _fill_ci_product_rows(table, products: List[Dict[str, Any]], data: Dict[str, Any]) -> int:
    block_start = 16
    block_size = 5
    extra = _ensure_row_capacity(table, block_start, block_size, len(products))
    currency_symbol = _ci_currency_symbol(data)
    total_rows = max(block_size, len(products))

    for idx in range(total_rows):
        row_no = block_start + idx
        product = products[idx] if idx < len(products) else {}
        _set_cell(table, row_no, "A", idx + 1 if product else "")
        _set_cell(table, row_no, "B", product.get("category", ""), WD_ALIGN_PARAGRAPH.CENTER, 9.0)
        _set_cell(table, row_no, "G", product.get("model", ""), WD_ALIGN_PARAGRAPH.CENTER, 9.0)
        _set_cell(table, row_no, "J", _fmt_qty(product.get("qty", "")) if product else "", WD_ALIGN_PARAGRAPH.CENTER)
        _set_cell(
            table,
            row_no,
            "L",
            format_currency_value(product.get("unit_price", ""), currency_symbol) if product else "",
        )
        _set_cell(
            table,
            row_no,
            "M",
            format_currency_value(product.get("line_amount", ""), currency_symbol) if product else "",
        )
    return extra


def _fill_pl_product_rows(table, products: List[Dict[str, Any]]) -> int:
    block_start = 19
    block_size = 6
    extra = _ensure_row_capacity(table, block_start, block_size, len(products))
    total_rows = max(block_size, len(products))

    for idx in range(total_rows):
        row_no = block_start + idx
        product = products[idx] if idx < len(products) else {}
        num_ctns = _as_float(product.get("num_ctns", 0))
        carton_word = "Carton" if num_ctns == 1 else "Cartons"
        values = (
            ("A", f"No.{idx + 1}" if product else ""),
            ("B", (product.get("category") or DEFAULT_CATEGORY) if product else ""),
            ("G", product.get("model", "")),
            ("K", _fmt_qty(num_ctns) if product else ""),
            ("L", carton_word if product else ""),
            ("N", _fmt_qty(product.get("qty", "")) if product else ""),
            ("P", "Pcs" if product else ""),
            ("Q", _fmt_decimal(product.get("gw", 0)) if product else ""),
            ("S", "KGS" if product else ""),
            ("U", _fmt_decimal(product.get("nw", 0)) if product else ""),
            ("W", "KGS" if product else ""),
            ("Y", _fmt_decimal(product.get("volume", 0), 3) if product else ""),
            ("AA", "CBM" if product else ""),
        )
        for col, value in values:
            if product.get('packing_summary_only'):
                field = {'K':'cartons','L':'cartons','Q':'gw','S':'gw','U':'nw','W':'nw','Y':'volume','AA':'volume'}.get(col)
                if field and field not in product.get('packing_known_fields', []):
                    value = ""
            numeric_column = col in {"K", "N", "Q", "U", "Y"}
            font_size = PL_NUMBER_FONT_SIZE if numeric_column else PL_PRODUCT_FONT_SIZE
            cell = _set_cell(
                table,
                row_no,
                col,
                value,
                WD_ALIGN_PARAGRAPH.CENTER,
                font_size,
                compact=True,
                font_name=PL_PRODUCT_FONT_NAME,
                bold=False,
            )
            _format_pl_cell(cell, font_size)
    return extra


def _model_power_watts(product: Dict[str, Any]) -> float | None:
    for key in ("power_w", "rated_power", "wattage", "power"):
        raw = product.get(key)
        if raw not in (None, ""):
            match = re.search(r"\d+(?:\.\d+)?", str(raw))
            if match:
                return float(match.group())

    model = str(product.get("model", "") or "").upper().replace(" ", "")
    if not model:
        return None

    explicit_watts = re.search(r"(?<![A-Z0-9])(\d+(?:\.\d+)?)W(?:\b|[-_/])", model)
    if explicit_watts:
        return float(explicit_watts.group(1))

    decimal_kw = re.search(r"(?<![A-Z0-9])(\d+(?:\.\d+)?)K(?:W)?(?:\b|[-_/])", model)
    if decimal_kw:
        return float(decimal_kw.group(1)) * 1000

    compact_kw = re.search(r"(?<![A-Z0-9])(\d+)K(\d+)(?:W)?(?:\b|[-_/])", model)
    if compact_kw:
        whole, fraction = compact_kw.groups()
        return (float(whole) + float(f"0.{fraction}")) * 1000

    family_compact_kw = re.match(r"^[A-Z]+-?(\d+)K(\d+)", model)
    if family_compact_kw:
        whole, fraction = family_compact_kw.groups()
        return (float(whole) + float(f"0.{fraction}")) * 1000

    # Most MEAN WELL/MORNSUN model names put rated power in the first numeric
    # token after the alphabetic family name (for example LRS-150-35).
    model_power = re.match(r"^[A-Z]+-?(\d+(?:\.\d+)?)", model)
    if model_power:
        return float(model_power.group(1))
    return None


def _pl_power_tiers(products: List[Dict[str, Any]]) -> List[str]:
    tiers = set()
    for product in products:
        power = _model_power_watts(product)
        # Unknown legacy models retain the previous <=1000W HS-code behavior.
        tier = "gt" if power is not None and power > 1000 else "le"
        tiers.add(tier)
    return [tier for tier in ("le", "gt") if tier in tiers] or ["le"]


def _fill_pl_hs_codes(table, row_no: int, products: List[Dict[str, Any]], settings: Dict[str, Any]):
    tiers = _pl_power_tiers(products)
    if len(tiers) > 1:
        # The template has two blank spacer rows below the HS section. Reclaim
        # one of them so a second populated HS row does not create a third page.
        _remove_row(table, row_no + 3)
    low_code = str(settings.get("hs_code_lt_1000w") or DEFAULT_HS_CODE_LE_1000W).strip()
    high_code = str(settings.get("hs_code_ge_1000w") or "").strip()
    for idx, tier in enumerate(tiers):
        _set_cell(
            table,
            row_no + idx,
            "A",
            DEFAULT_CATEGORY,
            WD_ALIGN_PARAGRAPH.CENTER,
            8.0,
            True,
            font_name="Arial",
            bold=False,
        )
        _set_cell(
            table,
            row_no + idx,
            "F",
            "HS Code:",
            WD_ALIGN_PARAGRAPH.CENTER,
            8.0,
            True,
            font_name="Arial",
            bold=False,
        )
        _set_cell(
            table,
            row_no + idx,
            "H",
            low_code if tier == "le" else high_code,
            WD_ALIGN_PARAGRAPH.CENTER,
            8.0,
            True,
            font_name="Arial",
            bold=False,
        )


def _pl_totals(products: List[Dict[str, Any]]) -> Dict[str, float]:
    total_cartons = 0.0
    total_carton_fraction = 0.0
    total_qty = 0.0
    total_gw = 0.0
    total_nw = 0.0
    total_volume = 0.0
    for product in products:
        num_ctns = _as_float(product.get("num_ctns", 0))
        total_cartons += num_ctns
        total_carton_fraction += _as_float(product.get("carton_fraction", num_ctns))
        total_qty += _as_float(product.get("qty", 0))
        total_gw += _as_float(product.get("gw", 0))
        total_nw += _as_float(product.get("nw", 0))
        total_volume += _as_float(product.get("volume", 0))
    cartons_value = int(total_cartons)
    if total_carton_fraction > 0:
        import math
        cartons_value = math.ceil(total_carton_fraction)
    return {
        "cartons": cartons_value,
        "qty": total_qty,
        "gw": total_gw,
        "nw": total_nw,
        "volume": total_volume,
    }


def _estimated_dimension_text(total_volume: Any, total_cartons: Any) -> str:
    volume = _as_float(total_volume)
    cartons = _as_float(total_cartons)
    if volume <= 0 or cartons <= 0:
        return ""

    average_carton_cm3 = (volume / cartons) * 1_000_000
    min_length, min_width, min_height = 30.0, 25.0, 15.0
    max_length, max_width, max_height = 45.0, 35.0, 30.0
    min_carton_cm3 = min_length * min_width * min_height
    max_carton_cm3 = max_length * max_width * max_height
    bounded_carton_cm3 = max(min_carton_cm3, min(max_carton_cm3, average_carton_cm3))

    reference_length, reference_width, reference_height = 40.0, 30.0, 24.0
    reference_cm3 = reference_length * reference_width * reference_height
    scale = (bounded_carton_cm3 / reference_cm3) ** (1 / 3)
    length = max(min_length, min(max_length, reference_length * scale))
    width = max(min_width, min(max_width, reference_width * scale))
    height = bounded_carton_cm3 / (length * width)
    height = max(min_height, min(max_height, height))
    return f"{length:.0f} * {width:.0f} * {height:.0f} CM"



def generate_cipl_docx(
    data: Dict[str, Any],
    output_dir: str,
    invoice_no: str = "",
    cipl_settings: Dict[str, Any] | None = None,
) -> str:
    if not os.path.exists(CIPL_WORD_TEMPLATE):
        raise FileNotFoundError(f"Word 模板不存在: {CIPL_WORD_TEMPLATE}")

    doc = Document(CIPL_WORD_TEMPLATE)
    ci_table = doc.tables[0]
    pl_table = doc.tables[1]
    buyer = data.get("buyer") or {}
    invoice = data.get("invoice") or {}
    terms = data.get("terms") or {}
    products = _products_from_invoice_data(data)
    pl_products = data.get("products_pl", []) or []

    _set_cell(ci_table, 7, "D", buyer.get("company_name", ""), WD_ALIGN_PARAGRAPH.LEFT)
    address_lines = _cipl_address_lines(buyer, data.get("destination", ""))
    _set_cipl_address(ci_table, (8, 9), "D", address_lines)
    _set_cell(ci_table, 10, "C", buyer.get("attn", ""), WD_ALIGN_PARAGRAPH.LEFT)
    _set_cell(ci_table, 11, "C", buyer.get("tel", ""), WD_ALIGN_PARAGRAPH.LEFT)
    _set_cell(ci_table, 12, "C", buyer.get("email", ""), WD_ALIGN_PARAGRAPH.LEFT)
    for row_no, value in (
        (7, invoice.get("invoice_no", invoice_no)),
        (8, invoice.get("po_no", "")),
        (9, terms.get("price_term", "")),
        (10, terms.get("payment_terms", "")),
        (11, invoice.get("offering_date", "")),
        (12, invoice.get("kulon_attn", "")),
    ):
        _set_cell(
            ci_table,
            row_no,
            "M",
            value,
            font_size=7.0,
            compact=True,
            fit_text=True,
            no_wrap=True,
        )
    currency_label = f"({_currency_code(data).upper() or 'USD'})"
    _set_cell(ci_table, 15, "L", currency_label, WD_ALIGN_PARAGRAPH.CENTER)
    _set_cell(ci_table, 15, "M", currency_label, WD_ALIGN_PARAGRAPH.CENTER)

    ci_offset = _fill_ci_product_rows(ci_table, products, data)
    total_qty = sum(_as_float(p.get("qty", 0)) for p in products)
    product_total = money_total([p.get('line_amount', 0) for p in products], strict=True)
    fees = data.get("fees") or {}
    bank_fee = money_amount(fees.get('bank_fee', 0), strict=True)
    freight_fee = money_amount(fees.get('freight_fee', fees.get('freight', 0)), strict=True)
    co_bl_fee = money_amount(fees.get('co_bl_fee', 0), strict=True)
    stored_total = stored_invoice_total(fees)
    total_amount = money_amount(stored_total, strict=True) if stored_total not in (None, '') else money_total([product_total, bank_fee, freight_fee, co_bl_fee], strict=True)
    currency_symbol = _ci_currency_symbol(data)
    _set_cell(ci_table, 21 + ci_offset, "M", format_currency_value(bank_fee, currency_symbol))
    _set_cell(ci_table, 22 + ci_offset, "M", format_currency_value(freight_fee, currency_symbol))
    _set_cell(ci_table, 23 + ci_offset, "M", format_currency_value(co_bl_fee, currency_symbol))
    _set_cell(ci_table, 24 + ci_offset, "J", _fmt_qty(total_qty), WD_ALIGN_PARAGRAPH.CENTER)
    _set_cell(
        ci_table,
        24 + ci_offset,
        "M",
        format_currency_value(total_amount, currency_symbol),
    )
    # The Word template already carries the company's bank block (with its own
    # font sizes). A PI saved without a selected bank used to blank every field
    # here, so the customer lost the payment details. Only overwrite a field when
    # the record actually has a value; otherwise the template text stays as is.
    beneficiary_address = _bank_value(data, "beneficiary_address")
    if beneficiary_address:
        _set_cell(
            ci_table,
            33 + ci_offset,
            "E",
            beneficiary_address,
            font_size=6.0,
            compact=True,
        )
    # Bank block rows shift down with every inserted item row.
    bank_rows = {
        "beneficiary": 27 + ci_offset,
        "account_no": 28 + ci_offset,
        "bank_name": 29 + ci_offset,
        "swift_code": 30 + ci_offset,
    }
    for key, row_no in bank_rows.items():
        value = _bank_value(data, key)
        if not value:
            continue
        _set_cell(
            ci_table,
            row_no,
            "E",
            value,
            font_size=8.0,
            compact=True,
            bold=True,
        )
    for row_no, address_line in zip((31 + ci_offset, 32 + ci_offset), _bank_address_lines(data)):
        if not address_line:
            continue
        _set_cell(
            ci_table,
            row_no,
            "E",
            address_line,
            font_size=7.0,
            compact=True,
            bold=True,
        )

    _set_cell(pl_table, 7, "E", buyer.get("company_name", ""), WD_ALIGN_PARAGRAPH.LEFT)
    _set_cipl_address(pl_table, (8, 9), "E", address_lines)
    _set_cell(pl_table, 10, "C", buyer.get("attn", ""), WD_ALIGN_PARAGRAPH.LEFT)
    _set_cell(pl_table, 11, "C", buyer.get("tel", ""), WD_ALIGN_PARAGRAPH.LEFT)
    _set_cell(pl_table, 12, "C", buyer.get("email", ""), WD_ALIGN_PARAGRAPH.LEFT)
    for row_no, value in (
        (7, invoice.get("invoice_no", invoice_no)),
        (8, invoice.get("po_no", "")),
        (9, terms.get("price_term", "")),
        (10, terms.get("payment_terms", "")),
        (11, invoice.get("offering_date", "")),
        (12, invoice.get("kulon_attn", "")),
    ):
        _set_cell(
            pl_table,
            row_no,
            "T",
            value,
            font_size=7.0,
            compact=True,
            fit_text=True,
            no_wrap=True,
        )
    _set_cell(pl_table, 14, "D", "Hangzhou , China")
    _set_cell(pl_table, 14, "O", _pl_destination_country(data), WD_ALIGN_PARAGRAPH.LEFT)

    pl_offset = _fill_pl_product_rows(pl_table, pl_products)
    totals = data.get('packing_totals') or _pl_totals(pl_products)
    unknown_packing = set(totals.get('unknown_fields') or [])
    carton_word = "Carton" if totals["cartons"] == 1 else "Cartons"
    total_row = 25 + pl_offset
    _format_pl_cell(pl_table.rows[total_row - 1].cells[0], PL_PRODUCT_FONT_SIZE)
    total_values = (
        ("K", _fmt_qty(totals["cartons"]) if 'cartons' not in unknown_packing else ""),
        ("L", carton_word if 'cartons' not in unknown_packing else ""),
        ("N", _fmt_qty(totals["qty"])),
        ("P", "Pcs"),
        ("Q", _fmt_decimal(totals["gw"]) if 'gw' not in unknown_packing else ""),
        ("S", "KGS" if 'gw' not in unknown_packing else ""),
        ("U", _fmt_decimal(totals["nw"]) if 'nw' not in unknown_packing else ""),
        ("W", "KGS" if 'nw' not in unknown_packing else ""),
        ("Y", _fmt_decimal(totals["volume"], 3) if 'volume' not in unknown_packing else ""),
        ("AA", "CBM" if 'volume' not in unknown_packing else ""),
    )
    for col, value in total_values:
        numeric_column = col in {"K", "N", "Q", "U", "Y"}
        cell = _set_cell(
            pl_table,
            total_row,
            col,
            value,
            WD_ALIGN_PARAGRAPH.CENTER,
            PL_NUMBER_FONT_SIZE if numeric_column else PL_PRODUCT_FONT_SIZE,
            compact=True,
            font_name=PL_PRODUCT_FONT_NAME,
        )
        _format_pl_cell(cell, PL_NUMBER_FONT_SIZE if numeric_column else PL_PRODUCT_FONT_SIZE)
    _set_cell(pl_table, 27 + pl_offset, "C", data.get("shipping_method", terms.get("shipping_method", "")))
    _set_cell(
        pl_table,
        27 + pl_offset,
        "I",
        _estimated_dimension_text(totals["volume"], totals["cartons"]) if not unknown_packing.intersection({'volume','cartons'}) else "",
    )
    _set_cell(
        pl_table,
        34 + pl_offset,
        "K",
        f"{_fmt_qty(totals['qty'])} PCS / "
        + (f"{_fmt_qty(totals['cartons'])} {carton_word}" if 'cartons' not in unknown_packing else "Cartons pending") + " / "
        + (f"{_fmt_decimal(totals['gw'])} KGS" if 'gw' not in unknown_packing else "G.W. pending") + " / "
        + (f"{_fmt_decimal(totals['volume'], 3)} CBM" if 'volume' not in unknown_packing else "Volume pending"),
    )
    _fill_pl_hs_codes(
        pl_table,
        30 + pl_offset,
        pl_products,
        cipl_settings or {},
    )

    _format_cipl_information(ci_table)
    _format_cipl_information(pl_table)
    # 彩色表带（深蓝表头、浅绿合计）不打印框线。单元格完全没有边框时 Word 会画
    # 灰色网格虚线，业务员看到的就是"表头里有虚线"。所以表带四边画成与底色相同
    # 的细线：纸上不可见，同时消掉网格虚线；需要打印的那条边再单独改成黑色。
    ci_total_row = 24 + ci_offset
    set_printable_grid_borders(ci_table, 16, ci_total_row - 1)
    # CI 深蓝表头（两行）：行内同为底色，只有最后一行底边（挨着商品行）黑线
    paint_band(ci_table, (14,), CIPL_HEADER_FILL)
    paint_band(ci_table, (15,), CIPL_HEADER_FILL, bottom_black=True)
    # CI 绿色合计行：上边（挨着 CO & B/L Fee）黑线，与商品边框同色
    paint_band(ci_table, (ci_total_row,), CIPL_TOTAL_FILL, top_black=True)

    pl_total_row = total_row
    set_printable_grid_borders(pl_table, 19, pl_total_row - 1)
    # PL 深蓝表头：底边（商品信息上框）黑线
    paint_band(pl_table, (18,), CIPL_HEADER_FILL, bottom_black=True)
    # PL 绿色合计行：上边（最后一个产品底框）黑线；下边界沿用模板细线
    paint_band(
        pl_table,
        (pl_total_row,),
        CIPL_TOTAL_FILL,
        top_black=True,
        sides=('top', 'left', 'right'),
    )
    # 页面底部 TOTAL 绿色条：上框无色，整条不出现任何框线
    paint_band(pl_table, (34 + pl_offset,), CIPL_TOTAL_FILL)

    safe_no = sanitize_filename_component(invoice_no or invoice.get("invoice_no", "") or "Unknown")
    output_path = os.path.join(output_dir, f"CI & PL For {safe_no}.docx")
    doc.save(output_path)
    return output_path
