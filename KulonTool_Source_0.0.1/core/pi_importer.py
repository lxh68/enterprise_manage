"""Import existing PI files into the order structure used by CI&PL.

The current PI output is Word-based, but older generated PI files may still be
Excel workbooks.  Keep both paths supported so the import button can read
historical files and newly generated Word files.
"""

from __future__ import annotations

import os
import re
from typing import Any

from openpyxl import load_workbook

from core.excel_generator import get_buyer_address


EXCEL_EXTENSIONS = {".xlsx", ".xlsm", ".xltx", ".xltm", ".xls"}
WORD_EXTENSIONS = {".docx"}


def _read_cell(sheet, addr):
    """Read a cell value, resolving merged cells to their top-left value."""
    cell = sheet[addr]
    for merged_range in sheet.merged_cells.ranges:
        if cell.coordinate in merged_range:
            top_left = merged_range.coord.split(":")[0]
            return sheet[top_left].value
    return cell.value


def _str(val: Any) -> str:
    if val is None:
        return ""
    return str(val).strip()


def _compact_text(val: Any) -> str:
    return re.sub(r"\s+", " ", _str(val).replace("\xa0", " ")).strip()


def _parse_number(val: Any) -> float:
    """Extract a number from values that may contain currency/unit text."""
    if val is None:
        return 0.0
    if isinstance(val, (int, float)):
        return float(val)
    text = str(val).strip()
    text = re.sub(r"[^\d.\-]", "", text)
    try:
        return float(text) if text else 0.0
    except ValueError:
        return 0.0


def _format_weight(value: float, digits: int = 2) -> str:
    if value <= 0:
        return ""
    return f"{value:.{digits}f} KGS"


def _format_cbm(value: float) -> str:
    if value <= 0:
        return ""
    return f"{value:.3f} CBM"


def _parse_packing_summary(packing_qty: str, packing_gw_volume: str) -> dict:
    cartons = packing_qty.split("/", 1)[1].strip() if "/" in packing_qty else packing_qty

    gw_value = ""
    cbm_value = ""
    match_gw = re.search(r"G\.?W\.?:?\s*([0-9.]+)\s*KGS?", packing_gw_volume, re.IGNORECASE)
    if match_gw:
        gw_value = _format_weight(_parse_number(match_gw.group(1)))
    match_cbm = re.search(r"Volume:?\s*([0-9.]+)\s*CBM", packing_gw_volume, re.IGNORECASE)
    if match_cbm:
        cbm_value = _format_cbm(_parse_number(match_cbm.group(1)))

    return {"cartons": cartons, "gw": gw_value, "cbm": cbm_value}


def _currency_symbol_from_code(code: str) -> str:
    normalized = (code or "").upper().strip()
    return {
        "USD": "$",
        "RMB": "￥",
        "CNY": "￥",
        "EUR": "€",
        "GBP": "£",
        "HKD": "HK$",
        "AUD": "A$",
        "CAD": "C$",
        "SGD": "S$",
        "JPY": "¥",
    }.get(normalized, "$")


def _detect_currency_code(total_label: str = "", explicit: str = "") -> str:
    candidates = [explicit, total_label]
    match = re.search(r"\(([^)]+)\)", total_label or "")
    if match:
        candidates.insert(0, match.group(1))
    for candidate in candidates:
        text = re.sub(r"[^A-Za-z]", "", str(candidate or "")).upper()
        if text in {"USD", "RMB", "CNY", "EUR", "GBP", "HKD", "AUD", "CAD", "SGD", "JPY"}:
            return "RMB" if text == "CNY" else text
    return "USD"


def _detect_max_rows(sheet):
    """Detect whether an old Excel PI is based on the 5-row or 10-row layout."""
    val_h34 = _read_cell(sheet, "H34")
    val_h29 = _read_cell(sheet, "H29")
    if val_h34 is not None and _parse_number(val_h34) != 0:
        return 10
    if val_h29 is not None:
        return 5
    if _read_cell(sheet, "E28"):
        return 10
    return 5


def import_pi_from_file(filepath: str) -> dict:
    """Dispatch to the correct PI importer based on file extension."""
    ext = os.path.splitext(filepath or "")[1].lower()
    if ext in WORD_EXTENSIONS:
        return import_pi_from_docx(filepath)
    if ext in EXCEL_EXTENSIONS:
        return import_pi_from_excel(filepath)
    raise ValueError("不支持的 PI 文件格式，请选择 Word 或 Excel 文件")


def import_pi_from_excel(filepath: str) -> dict:
    """Read one legacy PI Excel file and return the order dict used by CI&PL."""
    if os.path.splitext(filepath or "")[1].lower() == ".xls":
        raise ValueError("暂不支持旧版 .xls，请先另存为 .xlsx 或使用 Word PI")

    wb = load_workbook(filepath, data_only=True)
    try:
        sheet = wb.active
        max_rows = _detect_max_rows(sheet)

        buyer = {
            "company_name": _str(_read_cell(sheet, "C10")),
            "address_detail": _str(_read_cell(sheet, "B11")),
            "address_province_city": _str(_read_cell(sheet, "B12")),
            "address_country": _str(_read_cell(sheet, "B13")),
            "attn": _str(_read_cell(sheet, "C15")),
            "tel": _str(_read_cell(sheet, "C16")),
            "email": _str(_read_cell(sheet, "C17")),
        }
        # Normalize legacy three-row address data into the single detail field
        # while retaining the old keys for callers that still need country
        # metadata (for example customs destination mapping).
        buyer["address_detail"] = get_buyer_address(buyer)

        invoice_no = _str(_read_cell(sheet, "H10"))
        invoice = {
            "invoice_no": invoice_no,
            "po_no": _str(_read_cell(sheet, "H11")),
            "offering_date": _str(_read_cell(sheet, "H12")),
            "kulon_attn": _str(_read_cell(sheet, "H13")),
            "from_quote_no": "",
        }

        start_row = 23
        products = []
        for i in range(max_rows):
            row_num = start_row + i
            model = _str(_read_cell(sheet, f"E{row_num}"))
            if not model:
                continue
            qty_raw = _read_cell(sheet, f"F{row_num}")
            qty = int(_parse_number(qty_raw)) if qty_raw is not None else 0
            unit_price = _parse_number(_read_cell(sheet, f"G{row_num}"))
            line_amount = _parse_number(_read_cell(sheet, f"I{row_num}"))
            products.append({
                "line_no": len(products) + 1,
                "category": "Switching Power Supply",
                "model": model,
                "qty": qty,
                "unit_price": unit_price,
                "line_amount": line_amount,
                "packing": "",
            })

        if max_rows == 10:
            cells = {
                "bank_fee": "H34", "freight": "H35", "co_bl": "H36",
                "total_amount": "I38", "total_label": "A38",
                "quotation_valid": "D40", "payment_terms": "C41",
                "price_term": "C42", "packing_qty": "C43",
                "packing_gw": "C44", "lead_time": "H40",
                "shipping_method": "H41",
            }
        else:
            cells = {
                "bank_fee": "H29", "freight": "H30", "co_bl": "H31",
                "total_amount": "I33", "total_label": "A33",
                "quotation_valid": "D35", "payment_terms": "C36",
                "price_term": "C37", "packing_qty": "C38",
                "packing_gw": "C39", "lead_time": "H35",
                "shipping_method": "H36",
            }

        total_label = _str(_read_cell(sheet, cells["total_label"]))
        currency_code = _detect_currency_code(total_label)
        packing_qty = _str(_read_cell(sheet, cells["packing_qty"]))
        packing_gw = _str(_read_cell(sheet, cells["packing_gw"]))

        fees = {
            "currency_symbol": _currency_symbol_from_code(currency_code),
            "bank_fee": _parse_number(_read_cell(sheet, cells["bank_fee"])),
            "freight": _parse_number(_read_cell(sheet, cells["freight"])),
            "co_bl_fee": _parse_number(_read_cell(sheet, cells["co_bl"])),
            "total_label": total_label,
            "total_amount": _parse_number(_read_cell(sheet, cells["total_amount"])),
        }

        terms = {
            "quotation_valid": _str(_read_cell(sheet, cells["quotation_valid"])),
            "payment_terms": _str(_read_cell(sheet, cells["payment_terms"])),
            "price_term": _str(_read_cell(sheet, cells["price_term"])),
            "lead_time": _str(_read_cell(sheet, cells["lead_time"])),
            "shipping_method": _str(_read_cell(sheet, cells["shipping_method"])),
            "packing_qty_cartons": packing_qty,
            "packing_gw_volume": packing_gw,
            "packing_summary": _parse_packing_summary(packing_qty, packing_gw),
        }
    finally:
        wb.close()

    order_id = f"PI_{invoice_no}" if invoice_no else "PI_IMPORTED"
    return {
        "order_id": order_id,
        "pi_id": order_id,
        "buyer": buyer,
        "invoice": invoice,
        "bank": {"currency_code": currency_code},
        "currency_code": currency_code,
        "products": products,
        "fees": fees,
        "terms": terms,
        "xlsx_path": filepath,
    }


def _col_index(col: str) -> int:
    value = 0
    for char in str(col).upper():
        if "A" <= char <= "Z":
            value = value * 26 + ord(char) - ord("A") + 1
    return max(value - 1, 0)


def _docx_cell(table, row_no: int, col: str) -> str:
    row_idx = row_no - 1
    col_idx = _col_index(col)
    if row_idx < 0 or row_idx >= len(table.rows):
        return ""
    cells = table.rows[row_idx].cells
    if col_idx < 0 or col_idx >= len(cells):
        return ""
    return _str(cells[col_idx].text)


def _row_text(row) -> str:
    return "\n".join(_str(cell.text) for cell in row.cells)


def _find_docx_row(table, needle: str, start_row: int = 1) -> int | None:
    target = (needle or "").lower()
    for idx, row in enumerate(table.rows[start_row - 1:], start=start_row):
        if target in _row_text(row).lower():
            return idx
    return None


def _parse_docx_products(
    table,
    bank_fee_row: int | None,
    current_template: bool = False,
) -> list[dict]:
    end_row = bank_fee_row or len(table.rows) + 1
    # 产品明细起始行不写死：定位 ART#/MODEL 表头行，从它下一行开始读，避免
    # 产品行数少、表头提前一行时被固定起始行漏掉（range 会变成空区间）。
    product_start = _find_docx_row(table, "ART#", 1) or _find_docx_row(table, "MODEL", 1)
    product_start = (product_start + 1) if product_start else 20
    model_col = "E" if current_template else "G"
    qty_col = "H" if current_template else "K"
    unit_price_col = "J" if current_template else "M"
    line_amount_col = "N" if current_template else "Q"
    products = []
    for row_no in range(product_start, end_row):
        model = _compact_text(_docx_cell(table, row_no, model_col))
        if not model or model.upper() in {"ART#", "MODEL"}:
            continue
        category = _compact_text(_docx_cell(table, row_no, "A")) or "Switching Power Supply"
        qty = _parse_number(_docx_cell(table, row_no, qty_col))
        products.append({
            "line_no": len(products) + 1,
            "category": category,
            "model": model,
            "qty": int(qty) if qty.is_integer() else qty,
            "unit_price": _parse_number(_docx_cell(table, row_no, unit_price_col)),
            "line_amount": _parse_number(_docx_cell(table, row_no, line_amount_col)),
            "packing": "",
        })
    return products


def _value_at_row(table, row_no: int | None, col: str) -> str:
    if not row_no:
        return ""
    return _compact_text(_docx_cell(table, row_no, col))


def _parse_bank_details(text: str, currency_code: str) -> dict:
    bank = {"currency_code": currency_code}
    label_map = {
        "beneficiary": "beneficiary",
        "account no": "account_no",
        "bank name": "bank_name",
        "bank address": "bank_address",
        "swift code": "swift_code",
        "beneficiary address": "beneficiary_address",
        "address": "beneficiary_address",
    }
    current_key = None
    for raw_line in str(text or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        match = re.match(r"^([A-Za-z ]+):\s*(.*)$", line)
        if match:
            label = match.group(1).strip().lower()
            key = label_map.get(label)
            if key:
                bank[key] = match.group(2).strip()
                current_key = key
                continue
        if current_key == "bank_address":
            bank[current_key] = f"{bank.get(current_key, '').rstrip()} {line}".strip()
    return bank


def _parse_structured_docx_bank(table, header_row: int, currency_code: str) -> tuple[dict, str]:
    """Read the row-per-field bank block used by the current Word PI template."""
    bank = {"currency_code": currency_code}
    lines = []
    current_bank_address = []
    for row_no in range(header_row + 1, len(table.rows) + 1):
        label = _compact_text(_docx_cell(table, row_no, "A")).rstrip(":").lower()
        if not label:
            continue
        value = _compact_text(_docx_cell(table, row_no, "C"))
        if label == "beneficiary":
            bank["beneficiary"] = value
        elif label == "account no":
            bank["account_no"] = value
        elif label == "bank name":
            bank["bank_name"] = value
        elif label == "swift code":
            bank["swift_code"] = value
        elif label == "bank address":
            if value:
                current_bank_address.append(value)
        elif label in {"address", "beneficiary address"}:
            bank["beneficiary_address"] = value

    if current_bank_address:
        bank["bank_address"] = " ".join(current_bank_address)
    ordered = (
        ("Beneficiary", "beneficiary"),
        ("Account No", "account_no"),
        ("Bank Name", "bank_name"),
        ("Bank Address", "bank_address"),
        ("Swift Code", "swift_code"),
        ("Beneficiary Address", "beneficiary_address"),
    )
    for label, key in ordered:
        value = bank.get(key, "")
        if value:
            lines.append(f"{label}: {value}")
    return bank, "\n".join(lines)


def import_pi_from_docx(filepath: str) -> dict:
    """Read one Word PI generated by KulonTool and return the CI&PL order dict."""
    from docx import Document

    document = Document(filepath)
    if not document.tables:
        raise ValueError("未识别到 PI 表格")
    table = document.tables[0]

    # 新旧模板的本质区别是列布局（新模板数据在 M/N 列、≤15 列；旧模板在 P/Q
    # 列、≥17 列），而非产品行数。按行数判断会在产品少的 PI 上误判成旧模板，
    # 导致发票号等右侧字段读越界，故只按列数判断。
    is_current_template = len(table.columns) <= 15
    buyer = {
        "company_name": _compact_text(_docx_cell(table, 8, "B" if is_current_template else "C")),
        "address_detail": _compact_text(_docx_cell(table, 9, "B")),
        "address_province_city": _compact_text(_docx_cell(table, 10, "B")),
        "address_country": _compact_text(_docx_cell(table, 11, "B")),
        "attn": _compact_text(_docx_cell(table, 13, "B")),
        "tel": _compact_text(_docx_cell(table, 14, "B")),
        "email": _compact_text(_docx_cell(table, 15, "B")),
    }
    buyer["address_detail"] = get_buyer_address(buyer)

    invoice_col = "M" if is_current_template else "P"
    invoice_no = _compact_text(_docx_cell(table, 8, invoice_col))
    invoice = {
        "invoice_no": invoice_no,
        "po_no": _compact_text(_docx_cell(table, 9, invoice_col)),
        "offering_date": _compact_text(_docx_cell(table, 10, invoice_col)),
        "kulon_attn": _compact_text(_docx_cell(table, 11, invoice_col)),
        "from_quote_no": "",
    }

    bank_fee_row = _find_docx_row(table, "Bank Fee", 20)
    shipping_row = _find_docx_row(table, "Shipping Costs", bank_fee_row or 20)
    co_bl_row = _find_docx_row(table, "CO & B/L Fee", bank_fee_row or 20)
    total_row = _find_docx_row(table, "TOTAL AMOUNT", bank_fee_row or 20)
    products = _parse_docx_products(table, bank_fee_row, current_template=is_current_template)

    total_label = _value_at_row(table, total_row, "A")
    currency_code = _detect_currency_code(
        total_label,
        _docx_cell(table, 18, "J" if is_current_template else "M"),
    )
    fee_col = "N" if is_current_template else "Q"
    fees = {
        "currency_symbol": _currency_symbol_from_code(currency_code),
        "bank_fee": _parse_number(_value_at_row(table, bank_fee_row, fee_col)),
        "freight": _parse_number(_value_at_row(table, shipping_row, fee_col)),
        "co_bl_fee": _parse_number(_value_at_row(table, co_bl_row, fee_col)),
        "total_label": total_label,
        "total_amount": _parse_number(_value_at_row(table, total_row, fee_col)),
    }

    quotation_row = _find_docx_row(table, "Quotation Valid", total_row or 20)
    payment_row = _find_docx_row(table, "Payment:", total_row or 20)
    price_row = _find_docx_row(table, "Price Term", total_row or 20)
    packing_rows = [
        idx
        for idx, row in enumerate(table.rows, start=1)
        if idx > (price_row or total_row or 0)
        and "packing" in _row_text(row).lower()
    ]
    packing_qty = ""
    packing_gw = ""
    for row_no in packing_rows:
        value = _value_at_row(table, row_no, "D")
        if not value:
            continue
        if "g.w" in value.lower() or "volume" in value.lower():
            packing_gw = value
        elif not packing_qty:
            packing_qty = value

    terms = {
        "quotation_valid": _value_at_row(table, quotation_row, "C" if is_current_template else "D"),
        "payment_terms": _value_at_row(table, payment_row, "C" if is_current_template else "D"),
        "price_term": _value_at_row(table, price_row, "C" if is_current_template else "D"),
        "lead_time": _value_at_row(table, quotation_row, "K" if is_current_template else "N"),
        "shipping_method": _value_at_row(table, payment_row, "K" if is_current_template else "N"),
        "packing_qty_cartons": packing_qty,
        "packing_gw_volume": packing_gw,
        "packing_summary": _parse_packing_summary(packing_qty, packing_gw),
    }

    bank_header_row = _find_docx_row(table, "BANK & BENEFICIARY", total_row or 1)
    if bank_header_row and is_current_template:
        bank, bank_details = _parse_structured_docx_bank(table, bank_header_row, currency_code)
    else:
        bank_details = _docx_cell(table, bank_header_row + 1, "A") if bank_header_row else ""
        bank = _parse_bank_details(bank_details, currency_code)

    order_id = f"PI_{invoice_no}" if invoice_no else "PI_IMPORTED"
    return {
        "order_id": order_id,
        "pi_id": order_id,
        "buyer": buyer,
        "invoice": invoice,
        "bank": bank,
        "bank_details": bank_details,
        "currency_code": currency_code,
        "products": products,
        "fees": fees,
        "terms": terms,
        "docx_path": filepath,
    }
