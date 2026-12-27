import re
import os
import math
from copy import copy
from core.country_codes import address_en
from utils.calculations import money_amount

def sanitize_filename_component(value):
    raw = str(value or "").strip()
    if not raw:
        return "Untitled"
    sanitized = re.sub(r'[<>:"/\\|?*\x00-\x1F]', "_", raw)
    sanitized = re.sub(r"_+", "_", sanitized).rstrip(" .")
    return sanitized or "Untitled"

def format_currency_value(value, currency_symbol="$"):
    if value is None:
        return ""
    if isinstance(value, str) and not value.strip():
        return value
    try:
        amount = money_amount(value, strict=True)
    except (TypeError, ValueError):
        raw = str(value).strip()
        return raw
    return f"{currency_symbol} {amount:.2f}"


def get_buyer_address(buyer, *, include_legacy_parts=True):
    """Return the canonical single-line buyer address.

    New records store the complete value in ``address_detail`` (or the
    explicit ``address`` alias).  Historical records may still have separate
    detail, city and country fields, so merge those fields while avoiding
    duplicate values when a migrated detail already contains them. Quotation
    exports set include_legacy_parts=False to use the original complete address
    without appending localized country/city metadata.
    """
    if not isinstance(buyer, dict):
        return ""

    explicit = str(buyer.get("address") or "").strip()
    detail = str(buyer.get("address_detail") or "").strip()
    result = explicit or detail
    parts = [result] if result else []
    if explicit:
        # ``address`` is the canonical alias; do not append legacy columns.
        return explicit
    if not include_legacy_parts:
        return detail

    for key in ("address_province_city", "address_country"):
        value = str(buyer.get(key) or "").strip()
        if not value:
            continue
        folded = value.casefold()
        if any(folded == part.casefold() or folded in part.casefold() for part in parts):
            continue
        parts.append(value)
    # 孚盟 returns Chinese country names; export documents must print English.
    return address_en(", ".join(parts))

def write_to_cell(sheet, cell_address, value):
    cell = sheet[cell_address]
    cell_to_write = cell
    
    for merged_range in sheet.merged_cells.ranges:
        if cell.coordinate in merged_range:
            top_left_cell_address = merged_range.coord.split(':')[0]
            cell_to_write = sheet[top_left_cell_address]
            break

    original_font = copy(cell_to_write.font) if cell_to_write.font else None
    original_alignment = copy(cell_to_write.alignment) if cell_to_write.alignment else None
    original_border = copy(cell_to_write.border) if cell_to_write.border else None
    original_fill = copy(cell_to_write.fill) if cell_to_write.fill else None
    original_number_format = copy(cell_to_write.number_format) if cell_to_write.number_format else None

    cell_to_write.value = value

    cell_to_write.font = original_font
    cell_to_write.alignment = original_alignment
    cell_to_write.border = original_border
    cell_to_write.fill = original_fill
    cell_to_write.number_format = original_number_format

def populate_invoice_template(sheet, data, max_rows):
    buyer = data.get("buyer", {})
    write_to_cell(sheet, 'C10', buyer.get("company_name", ""))
    # The current workflow exposes one detailed address field.  Keep the
    # historical three-row Excel layout readable by writing the complete
    # address to its first row and clearing the legacy continuation rows.
    write_to_cell(sheet, 'B11', get_buyer_address(buyer))
    for continuation in ("B12", "B13"):
        # A few historical templates vertically merge B11:B13.  Writing to a
        # merged continuation resolves to B11 and would erase the value just
        # written, so only clear genuinely independent cells.
        merged_with_first = any(
            "B11" in merged_range and continuation in merged_range
            for merged_range in sheet.merged_cells.ranges
        )
        if not merged_with_first:
            write_to_cell(sheet, continuation, "")
    write_to_cell(sheet, 'B15', buyer.get("attn", ""))
    write_to_cell(sheet, 'B16', buyer.get("tel", ""))
    write_to_cell(sheet, 'B17', buyer.get("email", ""))

    invoice = data.get("invoice", {})
    fees = data.get("fees", {})
    currency_symbol = fees.get("currency_symbol", "$")
    currency_code = data.get("currency_code", "")

    if max_rows == 10:
        # 10行版模板：右侧字段在 G/H 列
        write_to_cell(sheet, 'G10', invoice.get("invoice_no", ""))
        write_to_cell(sheet, 'G11', invoice.get("po_no", ""))
        write_to_cell(sheet, 'G12', invoice.get("offering_date", ""))
        write_to_cell(sheet, 'G13', invoice.get("kulon_attn", ""))

        start_row = 23
        products = data.get("products", [])
        for i, product_row_data in enumerate(products):
            row_num = start_row + i
            write_to_cell(sheet, f'A{row_num}', "Switching Power Supply")
            write_to_cell(sheet, f'E{row_num}', product_row_data.get('name', ''))
            write_to_cell(sheet, f'F{row_num}', product_row_data.get('qty', ''))
            write_to_cell(sheet, f'G{row_num}', format_currency_value(product_row_data.get('unit_price', ''), currency_symbol))
            write_to_cell(sheet, f'I{row_num}', product_row_data.get('total_price', ''))

        for i in range(len(products), max_rows):
            row_num = start_row + i
            write_to_cell(sheet, f'A{row_num}', "")
            write_to_cell(sheet, f'E{row_num}', "")
            write_to_cell(sheet, f'F{row_num}', "")
            write_to_cell(sheet, f'G{row_num}', "")
            write_to_cell(sheet, f'I{row_num}', "")

        cells = {
            'bank_fee': 'H34',
            'freight': 'H35',
            'co_bl': 'H36',
            'total_amount': 'I38',
            'total_label': 'A38',
            'quotation_valid': 'D40',
            'payment_terms': 'C41',
            'price_term': 'C42',
            'packing_qty': 'C43',
            'packing_gw': 'C44',
            'lead_time': 'H40',
            'shipping_method': 'H41',
            'bank_details': 'A47',
            'currency_col1': 'G21',
            'currency_col2': 'I21',
        }
    else:
        # 5行版模板：右侧字段在 I/J 列（新模板列右移）
        write_to_cell(sheet, 'I10', invoice.get("invoice_no", ""))
        write_to_cell(sheet, 'I11', invoice.get("po_no", ""))
        write_to_cell(sheet, 'I12', invoice.get("offering_date", ""))
        write_to_cell(sheet, 'I13', invoice.get("kulon_attn", ""))

        start_row = 23
        products = data.get("products", [])
        for i, product_row_data in enumerate(products):
            row_num = start_row + i
            write_to_cell(sheet, f'A{row_num}', "Switching Power Supply")
            write_to_cell(sheet, f'E{row_num}', product_row_data.get('name', ''))
            write_to_cell(sheet, f'F{row_num}', product_row_data.get('qty', ''))
            write_to_cell(sheet, f'H{row_num}', format_currency_value(product_row_data.get('unit_price', ''), currency_symbol))
            write_to_cell(sheet, f'J{row_num}', product_row_data.get('total_price', ''))

        for i in range(len(products), max_rows):
            row_num = start_row + i
            write_to_cell(sheet, f'A{row_num}', "")
            write_to_cell(sheet, f'E{row_num}', "")
            write_to_cell(sheet, f'F{row_num}', "")
            write_to_cell(sheet, f'H{row_num}', "")
            write_to_cell(sheet, f'J{row_num}', "")

        cells = {
            'bank_fee': 'J29',
            'freight': 'J30',
            'co_bl': 'J31',
            'total_amount': 'J33',
            'total_label': 'A33',
            'quotation_valid': 'D35',
            'payment_terms': 'C36',
            'price_term': 'C37',
            'packing_qty': 'C38',
            'packing_gw': 'C39',
            'lead_time': 'J35',
            'shipping_method': 'J37',
            'bank_details': 'A42',
            'currency_col1': 'H21',
            'currency_col2': 'J21',
        }

    bank_fee = fees.get("bank_fee", 0.0)
    freight_fee = fees.get("freight_fee", 0.0)
    co_bl_fee = fees.get("co_bl_fee", 0.0)
    total_price = fees.get("total_price", 0.0)

    write_to_cell(sheet, cells['bank_fee'], format_currency_value(bank_fee, currency_symbol))
    write_to_cell(sheet, cells['freight'], format_currency_value(freight_fee, currency_symbol))
    write_to_cell(sheet, cells['co_bl'], format_currency_value(co_bl_fee, currency_symbol))
    write_to_cell(sheet, cells['total_amount'], format_currency_value(total_price, currency_symbol))
    write_to_cell(sheet, cells['total_label'], fees.get("total_label", ""))

    terms = data.get("terms", {})
    write_to_cell(sheet, cells['quotation_valid'], terms.get("quotation_valid", ""))
    write_to_cell(sheet, cells['payment_terms'], terms.get("payment_terms", ""))
    write_to_cell(sheet, cells['price_term'], terms.get("price_term", ""))
    write_to_cell(sheet, cells['packing_qty'], terms.get("packing_qty_cartons", ""))
    write_to_cell(sheet, cells['packing_gw'], terms.get("packing_gw_volume", ""))
    write_to_cell(sheet, cells['lead_time'], terms.get("lead_time", ""))
    write_to_cell(sheet, cells['shipping_method'], terms.get("shipping_method", ""))

    write_to_cell(sheet, cells['bank_details'], data.get("bank_details", ""))

    write_to_cell(sheet, cells['currency_col1'], currency_code)
    write_to_cell(sheet, cells['currency_col2'], currency_code)

def populate_ci_template(sheet, data, max_rows=5):
    buyer = data.get("buyer", {})
    fees = data.get("fees", {})
    currency_symbol = fees.get("currency_symbol", "$")

    if max_rows == 10:
        # 10行版 CI 模板：列位置与旧版基本一致
        write_to_cell(sheet, 'C9', buyer.get("company_name", ""))
        write_to_cell(sheet, 'C10', data.get("destination", ""))
        write_to_cell(sheet, 'B12', buyer.get("attn", ""))
        write_to_cell(sheet, 'B13', buyer.get("tel", ""))
        write_to_cell(sheet, 'B14', buyer.get("fax", ""))

        invoice = data.get("invoice", {})
        write_to_cell(sheet, 'H9', invoice.get("invoice_no", ""))
        write_to_cell(sheet, 'H10', invoice.get("po_no", ""))

        terms = data.get("terms", {})
        write_to_cell(sheet, 'H11', terms.get("price_term", ""))
        write_to_cell(sheet, 'H12', terms.get("payment_terms", ""))
        write_to_cell(sheet, 'H13', invoice.get("offering_date", ""))
        write_to_cell(sheet, 'H14', invoice.get("kulon_attn", ""))

        start_row = 17
        products = data.get("products", [])
        total_qty = 0
        total_amount = 0

        for i, p in enumerate(products):
            row_num = start_row + i
            write_to_cell(sheet, f'A{row_num}', p.get('category', 'Switching Power Supply'))
            write_to_cell(sheet, f'D{row_num}', p.get('model', ''))
            qty = float(p.get('qty') or 0)
            write_to_cell(sheet, f'E{row_num}', qty)
            unit_price = float(p.get('unit_price') or 0)
            write_to_cell(sheet, f'G{row_num}', format_currency_value(unit_price, currency_symbol))
            amount = float(p.get('line_amount') or 0)
            write_to_cell(sheet, f'H{row_num}', format_currency_value(amount, currency_symbol))
            total_qty += qty
            total_amount += amount

        total_row = 27
        write_to_cell(sheet, f'E{total_row}', total_qty)
        write_to_cell(sheet, f'H{total_row}', format_currency_value(total_amount, currency_symbol))
    else:
        # 5行版 CI 模板：列位置全面右移（新模板）
        write_to_cell(sheet, 'C9', buyer.get("company_name", ""))
        write_to_cell(sheet, 'C10', data.get("destination", ""))
        write_to_cell(sheet, 'B12', buyer.get("attn", ""))
        write_to_cell(sheet, 'B13', buyer.get("tel", ""))
        write_to_cell(sheet, 'B14', buyer.get("fax", ""))

        invoice = data.get("invoice", {})
        write_to_cell(sheet, 'K9', invoice.get("invoice_no", ""))
        write_to_cell(sheet, 'J10', invoice.get("po_no", ""))

        terms = data.get("terms", {})
        write_to_cell(sheet, 'K11', terms.get("price_term", ""))
        write_to_cell(sheet, 'K12', terms.get("payment_terms", ""))
        write_to_cell(sheet, 'K13', invoice.get("offering_date", ""))
        write_to_cell(sheet, 'K14', invoice.get("kulon_attn", ""))

        start_row = 17
        products = data.get("products", [])
        total_qty = 0
        total_amount = 0

        for i, p in enumerate(products):
            row_num = start_row + i
            # A 列是序号 No.，B 列是品名 NAME（模板表头 A16=No. / B16=NAME）
            write_to_cell(sheet, f'A{row_num}', i + 1)
            write_to_cell(sheet, f'B{row_num}', p.get('category', 'Switching Power Supply'))
            write_to_cell(sheet, f'G{row_num}', p.get('model', ''))
            qty = float(p.get('qty') or 0)
            write_to_cell(sheet, f'H{row_num}', qty)
            unit_price = float(p.get('unit_price') or 0)
            write_to_cell(sheet, f'J{row_num}', format_currency_value(unit_price, currency_symbol))
            amount = float(p.get('line_amount') or 0)
            write_to_cell(sheet, f'K{row_num}', format_currency_value(amount, currency_symbol))
            total_qty += qty
            total_amount += amount

        # 清空未使用的产品行（模板预填了 No. 序号 1~5，产品不足时清掉残留）
        for j in range(len(products), max_rows):
            row_num = start_row + j
            for col in ('A', 'B', 'G', 'H', 'J', 'K'):
                write_to_cell(sheet, f'{col}{row_num}', "")

        total_row = 25
        write_to_cell(sheet, f'H{total_row}', total_qty)
        write_to_cell(sheet, f'K{total_row}', format_currency_value(total_amount, currency_symbol))

def populate_pl_template(sheet, data, max_rows=5):
    buyer = data.get("buyer", {})

    if max_rows == 10:
        # 10行版 PL 模板
        write_to_cell(sheet, 'B9', buyer.get("company_name", ""))
        write_to_cell(sheet, 'B10', data.get("destination", ""))
        write_to_cell(sheet, 'B12', buyer.get("attn", ""))
        write_to_cell(sheet, 'B13', buyer.get("tel", ""))
        write_to_cell(sheet, 'B14', buyer.get("fax", ""))

        invoice = data.get("invoice", {})
        write_to_cell(sheet, 'G9', invoice.get("invoice_no", ""))
        write_to_cell(sheet, 'G10', invoice.get("po_no", ""))

        terms = data.get("terms", {})
        write_to_cell(sheet, 'J11', terms.get("price_term", ""))
        write_to_cell(sheet, 'J12', terms.get("payment_terms", ""))
        write_to_cell(sheet, 'I13', invoice.get("offering_date", ""))
        write_to_cell(sheet, 'G14', invoice.get("kulon_attn", ""))

        # From and To at Row 16
        write_to_cell(sheet, 'B16', "Hangzhou , China")
        write_to_cell(sheet, 'E16', data.get("destination", ""))

        start_row = 21
        products = data.get("products_pl", [])
        total_cartons = 0
        total_carton_fraction = 0.0
        total_qty = 0
        total_gw = 0
        total_nw = 0
        total_volume = 0

        for i, p in enumerate(products):
            row_num = start_row + i
            write_to_cell(sheet, f'A{row_num}', f"No.{i+1}")
            write_to_cell(sheet, f'B{row_num}', "Switching Power Supply")
            write_to_cell(sheet, f'C{row_num}', p.get('model', ''))

            # Package (D and E)
            num_ctns = p.get('num_ctns', 0)
            write_to_cell(sheet, f'D{row_num}', num_ctns)
            write_to_cell(sheet, f'E{row_num}', "Carton" if num_ctns == 1 else "Cartons")

            # Quantity (F and G)
            qty = p.get('qty', 0)
            write_to_cell(sheet, f'F{row_num}', qty)
            write_to_cell(sheet, f'G{row_num}', "Pcs")

            # Gross Weight (H and I)
            gw = p.get('gw', 0.0)
            write_to_cell(sheet, f'H{row_num}', f"{gw:.2f}")
            write_to_cell(sheet, f'I{row_num}', "KGS")

            # Net Weight (J and K)
            nw = p.get('nw', 0.0)
            write_to_cell(sheet, f'J{row_num}', f"{nw:.2f}")
            write_to_cell(sheet, f'K{row_num}', "KGS")

            # Volume (L and M)
            volume = p.get('volume', 0.0)
            write_to_cell(sheet, f'L{row_num}', f"{volume:.3f}")
            write_to_cell(sheet, f'M{row_num}', "CBM")

            total_cartons += num_ctns
            total_carton_fraction += float(p.get('carton_fraction', num_ctns) or 0)
            total_qty += qty
            total_gw += gw
            total_nw += nw
            total_volume += volume

        # 清空未使用的产品行（模板预填了 No.1 + 品名，产品不足时清掉残留）
        for j in range(len(products), max_rows):
            row_num = start_row + j
            for col in ('A', 'B', 'C', 'D', 'E', 'F', 'G', 'H', 'I', 'J', 'K', 'L', 'M'):
                write_to_cell(sheet, f'{col}{row_num}', "")

        total_row = 32
        footer_row = 39

        total_cartons_value = int(total_cartons)
        if total_carton_fraction > 0:
            total_cartons_value = math.ceil(total_carton_fraction)

        # Total row
        write_to_cell(sheet, f'D{total_row}', total_cartons_value)
        write_to_cell(sheet, f'E{total_row}', "Carton" if total_cartons_value == 1 else "Cartons")
        write_to_cell(sheet, f'F{total_row}', total_qty)
        write_to_cell(sheet, f'G{total_row}', "Pcs")
        write_to_cell(sheet, f'H{total_row}', f"{total_gw:.2f}")
        write_to_cell(sheet, f'I{total_row}', "KGS")
        write_to_cell(sheet, f'J{total_row}', f"{total_nw:.2f}")
        write_to_cell(sheet, f'K{total_row}', "KGS")
        write_to_cell(sheet, f'L{total_row}', f"{total_volume:.3f}")
        write_to_cell(sheet, f'M{total_row}', "CBM")

        dimension_cell = 'C36'
        summary_cell = 'G43'
    else:
        # 5行版 PL 模板（新模板列位置偏移）
        write_to_cell(sheet, 'B9', buyer.get("company_name", ""))
        write_to_cell(sheet, 'B10', data.get("destination", ""))
        write_to_cell(sheet, 'B12', buyer.get("attn", ""))
        write_to_cell(sheet, 'B13', buyer.get("tel", ""))
        write_to_cell(sheet, 'B14', buyer.get("fax", ""))

        invoice = data.get("invoice", {})
        write_to_cell(sheet, 'J9', invoice.get("invoice_no", ""))
        write_to_cell(sheet, 'J10', invoice.get("po_no", ""))

        terms = data.get("terms", {})
        write_to_cell(sheet, 'M11', terms.get("price_term", ""))
        write_to_cell(sheet, 'M12', terms.get("payment_terms", ""))
        write_to_cell(sheet, 'L13', invoice.get("offering_date", ""))
        write_to_cell(sheet, 'L14', invoice.get("kulon_attn", ""))

        # From and To at Row 16
        write_to_cell(sheet, 'B16', "Hangzhou , China")
        write_to_cell(sheet, 'H16', data.get("destination", ""))

        start_row = 21
        products = data.get("products_pl", [])
        total_cartons = 0
        total_carton_fraction = 0.0
        total_qty = 0
        total_gw = 0
        total_nw = 0
        total_volume = 0

        for i, p in enumerate(products):
            row_num = start_row + i
            write_to_cell(sheet, f'A{row_num}', f"No.{i+1}")
            write_to_cell(sheet, f'B{row_num}', "Switching Power Supply")
            write_to_cell(sheet, f'E{row_num}', p.get('model', ''))

            # Package (G)
            num_ctns = p.get('num_ctns', 0)
            write_to_cell(sheet, f'G{row_num}', num_ctns)
            # Carton/Cartons label in H
            write_to_cell(sheet, f'H{row_num}', "Carton" if num_ctns == 1 else "Cartons")

            # Quantity (I)
            qty = p.get('qty', 0)
            write_to_cell(sheet, f'I{row_num}', qty)
            # Pcs label in J
            write_to_cell(sheet, f'J{row_num}', "Pcs")

            # Gross Weight (K)
            gw = p.get('gw', 0.0)
            write_to_cell(sheet, f'K{row_num}', f"{gw:.2f}")
            # KGS label in L
            write_to_cell(sheet, f'L{row_num}', "KGS")

            # Net Weight (M)
            nw = p.get('nw', 0.0)
            write_to_cell(sheet, f'M{row_num}', f"{nw:.2f}")
            # KGS label in N
            write_to_cell(sheet, f'N{row_num}', "KGS")

            # Volume (O)
            volume = p.get('volume', 0.0)
            write_to_cell(sheet, f'O{row_num}', f"{volume:.3f}")
            # CBM label in P
            write_to_cell(sheet, f'P{row_num}', "CBM")

            total_cartons += num_ctns
            total_carton_fraction += float(p.get('carton_fraction', num_ctns) or 0)
            total_qty += qty
            total_gw += gw
            total_nw += nw
            total_volume += volume

        # 清空未使用的产品行（模板预填了 No.1~No.5 + 品名，产品不足时清掉残留）
        for j in range(len(products), max_rows):
            row_num = start_row + j
            for col in ('A', 'B', 'E', 'G', 'H', 'I', 'J', 'K', 'L', 'M', 'N', 'O', 'P'):
                write_to_cell(sheet, f'{col}{row_num}', "")

        total_row = 27
        footer_row = 34

        total_cartons_value = int(total_cartons)
        if total_carton_fraction > 0:
            total_cartons_value = math.ceil(total_carton_fraction)

        # Total row
        write_to_cell(sheet, f'G{total_row}', total_cartons_value)
        write_to_cell(sheet, f'H{total_row}', "Carton" if total_cartons_value == 1 else "Cartons")
        write_to_cell(sheet, f'I{total_row}', total_qty)
        write_to_cell(sheet, f'J{total_row}', "Pcs")
        write_to_cell(sheet, f'K{total_row}', f"{total_gw:.2f}")
        write_to_cell(sheet, f'L{total_row}', "KGS")
        write_to_cell(sheet, f'M{total_row}', f"{total_nw:.2f}")
        write_to_cell(sheet, f'N{total_row}', "KGS")
        write_to_cell(sheet, f'O{total_row}', f"{total_volume:.3f}")
        write_to_cell(sheet, f'P{total_row}', "CBM")

        dimension_cell = 'C31'
        summary_cell = 'I38'

    # Total volume dimensions
    if total_volume > 0:
        base_edge = total_volume ** (1 / 3)
        length = base_edge * 1.2
        width = base_edge
        height = total_volume / (length * width)
        write_to_cell(sheet, dimension_cell, f"{length:.2f} * {width:.2f} * {height:.2f} (m)")
    else:
        write_to_cell(sheet, dimension_cell, "")

    carton_text = "Carton" if total_cartons_value == 1 else "Cartons"
    write_to_cell(
        sheet,
        summary_cell,
        f"{total_qty} PCS / {total_cartons_value} {carton_text} / {total_gw:.2f} KGS / {total_volume:.3f} CBM"
    )

    # HS Code
    hs_code = "8504401400"
    write_to_cell(sheet, f'A{footer_row}', f"Switching Power Supply HS Code: {hs_code}")
