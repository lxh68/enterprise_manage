# -*- coding: utf-8 -*-
"""Shipping mark (唛头) Word generation.

One mark block per carton, two blocks per A4 page. Each block fills exactly
half of the printable page, so a page is fully used top to bottom:

    唛头: KULON-PR.IN
    目的地：印度
    订单编号：KL-ZZ-261109-PR
    PO NO.：Non
    第 1 箱　共 4 箱
    ─────────────────────

Every line is written with an exact line height, and the gaps between the
lines are fixed too, so one block always occupies BLOCK_HEIGHT_PT points.
The page then holds two blocks (2 x 366 pt) inside the 739.8 pt printable
height of an A4 with 1.8 cm top/bottom margins.

The mark is a standalone document, separate from the CI & PL file.
"""

from __future__ import annotations

import os
from typing import Any, Dict, Tuple

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt

from core.country_codes import country_cn, country_code

BLOCKS_PER_PAGE = 2
MARK_PREFIX = 'KULON-'
MAX_CARTON_BLOCKS = 500
EMPTY_PO_TEXT = 'Non'

_MARK_FONT = '宋体'
_MARK_ASCII_FONT = 'Arial'

# A4 is 29.7 cm high; with 1.8 cm top/bottom margins 26.1 cm of text fits,
# which is 739.8 pt. Leave a little slack so rounding never pushes the second
# block onto a new page.
PAGE_HEIGHT_CM = 29.7
TOP_MARGIN_CM = 1.8
BOTTOM_MARGIN_CM = 1.8
BLOCK_HEIGHT_PT = 366.0
PAGE_BODY_HEIGHT_PT = (PAGE_HEIGHT_CM - TOP_MARGIN_CM - BOTTOM_MARGIN_CM) / 2.54 * 72


def carton_count(data: Dict[str, Any]) -> int:
    """Total cartons for the mark; falls back to 1 when unknown or zero."""
    totals = data.get('packing_totals') or {}
    unknown = set(totals.get('unknown_fields') or [])
    value = totals.get('cartons')
    if value is None or 'cartons' in unknown:
        total = 0
        for row in data.get('products_pl') or []:
            try:
                total += int(round(float(row.get('num_ctns') or 0)))
            except (TypeError, ValueError):
                continue
        value = total
    try:
        cartons = int(round(float(value or 0)))
    except (TypeError, ValueError):
        cartons = 0
    return max(1, cartons)


def customer_abbr(invoice_no: str) -> str:
    """Customer short code is the last dash segment: KL-ZZ-261109-PR -> PR."""
    parts = [part.strip() for part in str(invoice_no or '').split('-') if part.strip()]
    return parts[-1].upper() if parts else ''


def shipping_mark_values(data: Dict[str, Any]) -> Dict[str, Any]:
    """Values shared by every block of one shipping mark document."""
    invoice = data.get('invoice') or {}
    invoice_no = str(invoice.get('invoice_no') or '').strip()
    destination = str(data.get('destination') or '').strip()
    iso2, resolved = country_code(destination)
    abbr = customer_abbr(invoice_no)
    mark = MARK_PREFIX + (abbr + '.' if abbr else '') + iso2
    return {
        'mark': mark,
        'abbr': abbr,
        'iso2': iso2,
        'iso_resolved': resolved,
        'destination': destination,
        'destination_cn': country_cn(destination),
        'invoice_no': invoice_no,
        'po_no': str(invoice.get('po_no') or '').strip() or EMPTY_PO_TEXT,
        'cartons': min(carton_count(data), MAX_CARTON_BLOCKS),
    }


def _set_run_font(run, size: float, *, bold: bool = True) -> None:
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.name = _MARK_ASCII_FONT
    rpr = run._element.get_or_add_rPr()
    fonts = rpr.find(qn('w:rFonts'))
    if fonts is None:
        fonts = OxmlElement('w:rFonts')
        rpr.append(fonts)
    fonts.set(qn('w:eastAsia'), _MARK_FONT)
    fonts.set(qn('w:ascii'), _MARK_ASCII_FONT)
    fonts.set(qn('w:hAnsi'), _MARK_ASCII_FONT)


# key, font size (pt), exact line height (pt), space before (pt)
BLOCK_LINE_PLAN: Tuple[Tuple[str, float, float, float], ...] = (
    ('mark', 34.0, 42.5, 52.0),
    ('destination', 26.0, 32.5, 24.0),
    ('invoice', 14.0, 17.5, 36.0),
    ('po', 14.0, 17.5, 8.0),
    ('carton', 22.0, 27.5, 50.0),
    ('rule', 0.0, 6.0, 52.5),
)


def block_height_pt() -> float:
    """Height one mark block occupies: every line plus every gap."""
    return sum(line + gap for _, _, line, gap in BLOCK_LINE_PLAN)


def _plan(key: str) -> Tuple[float, float, float]:
    for name, size, line, gap in BLOCK_LINE_PLAN:
        if name == key:
            return size, line, gap
    raise KeyError(key)


def _write_line(document, text: str, size: float, *, align, line_pt: float,
                space_before: float = 0, indent_cm: float = 0):
    """One line with an exact height so a block always measures the same."""
    paragraph = document.add_paragraph()
    paragraph.alignment = align
    paragraph.paragraph_format.space_before = Pt(space_before)
    paragraph.paragraph_format.space_after = Pt(0)
    paragraph.paragraph_format.line_spacing_rule = WD_LINE_SPACING.EXACTLY
    paragraph.paragraph_format.line_spacing = Pt(line_pt)
    if indent_cm:
        paragraph.paragraph_format.left_indent = Cm(indent_cm)
    run = paragraph.add_run(text)
    _set_run_font(run, size)
    return paragraph


def _add_rule(document, *, line_pt: float = 6, space_before: float = 0) -> None:
    paragraph = document.add_paragraph()
    paragraph.paragraph_format.space_before = Pt(space_before)
    paragraph.paragraph_format.space_after = Pt(0)
    paragraph.paragraph_format.line_spacing_rule = WD_LINE_SPACING.EXACTLY
    paragraph.paragraph_format.line_spacing = Pt(line_pt)
    properties = paragraph._p.get_or_add_pPr()
    borders = OxmlElement('w:pBdr')
    bottom = OxmlElement('w:bottom')
    bottom.set(qn('w:val'), 'single')
    bottom.set(qn('w:sz'), '12')
    bottom.set(qn('w:space'), '1')
    bottom.set(qn('w:color'), '000000')
    borders.append(bottom)
    properties.append(borders)


def _write_block(document, values: Dict[str, Any], index: int, *,
                 new_page: bool = False) -> None:
    size, line, gap = _plan('mark')
    mark = _write_line(document, f"唛头: {values['mark']}", size,
                       align=WD_ALIGN_PARAGRAPH.CENTER, line_pt=line, space_before=gap)
    if new_page:
        # Break here instead of adding a break paragraph: an extra paragraph
        # would eat the few points left below the second block and spill over.
        mark.paragraph_format.page_break_before = True
    size, line, gap = _plan('destination')
    _write_line(document, f"目的地：{values['destination_cn']}", size,
                align=WD_ALIGN_PARAGRAPH.CENTER, line_pt=line, space_before=gap)
    size, line, gap = _plan('invoice')
    _write_line(document, f"订单编号：{values['invoice_no']}", size,
                align=WD_ALIGN_PARAGRAPH.LEFT, line_pt=line, space_before=gap,
                indent_cm=2.2)
    size, line, gap = _plan('po')
    _write_line(document, f"PO NO.：{values['po_no']}", size,
                align=WD_ALIGN_PARAGRAPH.LEFT, line_pt=line, space_before=gap,
                indent_cm=2.2)
    size, line, gap = _plan('carton')
    _write_line(document, f"第 {index} 箱　共 {values['cartons']} 箱", size,
                align=WD_ALIGN_PARAGRAPH.CENTER, line_pt=line, space_before=gap)
    _, line, gap = _plan('rule')
    _add_rule(document, line_pt=line, space_before=gap)


def generate_shipping_mark_docx(data: Dict[str, Any], output_dir: str,
                                invoice_no: str = '') -> Tuple[str, Dict[str, Any]]:
    """Write the shipping mark Word file and return (path, values)."""
    from core.excel_generator import sanitize_filename_component

    values = shipping_mark_values(data)
    document = Document()
    section = document.sections[0]
    section.page_width = Cm(21.0)
    section.page_height = Cm(PAGE_HEIGHT_CM)
    for side in ('left_margin', 'right_margin'):
        setattr(section, side, Cm(1.5))
    section.top_margin = Cm(TOP_MARGIN_CM)
    section.bottom_margin = Cm(BOTTOM_MARGIN_CM)

    style = document.styles['Normal']
    style.font.name = _MARK_ASCII_FONT
    style.font.size = Pt(10.5)
    style.element.rPr.rFonts.set(qn('w:eastAsia'), _MARK_FONT)

    cartons = values['cartons']
    for index in range(1, cartons + 1):
        # Blocks 1, 3, 5 ... open a page; every page carries exactly two.
        _write_block(document, values, index,
                     new_page=index > 1 and index % BLOCKS_PER_PAGE == 1)

    safe_no = sanitize_filename_component(invoice_no or values['invoice_no'] or 'Unknown')
    output_path = os.path.join(output_dir, f'Shipping Mark For {safe_no}.docx')
    document.save(output_path)
    return output_path, values


def shipping_mark_warning(values: Dict[str, Any]) -> str:
    """Operator-facing warning when the destination is not a known country."""
    if values.get('iso_resolved') or not values.get('destination'):
        return ''
    return (f'目的地“{values["destination"]}”不是标准英文国名，识别不出 ISO 国家代码，'
            f'已按前两位字母取“{values["iso2"]}”生成，请业务员自己核对并修改唛头。')
