import json
import os
import uuid
from copy import deepcopy
import openpyxl
from openpyxl.styles import Font, Alignment
from config import PRODUCTS_BACKEN_FILE # Import the new constant
from utils.app_logger import get_logger
from utils.customer_identity import (
    customer_ids_equal,
    customer_records_compatible,
    disambiguated_customer_id,
    find_identity_match,
    merge_customer_records,
    normalize_customer_id,
    normalize_external_identifier,
    ensure_customer_id,
)

log = get_logger("data")

try:
    from utils.text_utils import strip_background_check
except Exception:  # pragma: no cover - 兜底
    def strip_background_check(name):
        return name

# Preserve existing import paths while centralizing the commit protocol.
from utils.json_storage import load_json_data, save_json_data, JsonConflictError


def _coerce_str(value):
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    return str(value).strip()

def normalize_clients_data(data):
    if not isinstance(data, dict):
        data = {}
    clients = data.get("clients")
    if not isinstance(clients, list):
        clients = []

    normalized = []
    for item in clients:
        if not isinstance(item, dict):
            continue
        # 去掉孚盟导入带的「（已背调）」标记（区分客户靠 customer_key_id / bill_code，不靠公司名，故可安全去除）
        company_name = strip_background_check(_coerce_str(item.get("company_name")))
        if not company_name:
            continue
        address_detail = _coerce_str(item.get("address_detail") or item.get("address"))
        address_province_city = _coerce_str(item.get("address_province_city"))
        address_country = _coerce_str(item.get("address_country"))
        attn = _coerce_str(item.get("attn"))
        tel = _coerce_str(item.get("tel"))
        email = _coerce_str(item.get("email"))
        # 孚盟集成新增：客户编号 + 区域（用于业务员权限过滤）
        bill_code = _coerce_str(item.get("bill_code") or item.get("billCode"))
        region = _coerce_str(item.get("region"))
        whatsapp = _coerce_str(item.get("whatsapp"))
        customer_key_id = _coerce_str(item.get("customer_key_id"))
        owner_ct_id = _coerce_str(item.get("owner_ct_id") or item.get("ownerCtId"))
        owner_dept_key = _coerce_str(item.get("owner_dept_key") or item.get("ownerDeptKey"))
        customer_id = normalize_customer_id(item.get("customer_id"))
        explicit_identity = item.get("_customer_id_was_explicit")
        if not isinstance(explicit_identity, bool):
            explicit_identity = bool(customer_id)
        # 孚盟中“客户简称”和“客户简码”是两个独立字段。简码用于单号，
        # 简称仅用于显示和搜索。
        short_name = _coerce_str(item.get("short_name") or item.get("custShortName"))
        short_code = _coerce_str(item.get("short_code") or item.get("customstr2"))
        normalized_client = {
            "customer_id": customer_id,
            "_customer_id_was_explicit": explicit_identity,
            "company_name": company_name,
            "short_name": short_name,
            "short_code": short_code,
            "address_detail": address_detail,
            "address_province_city": address_province_city,
            "address_country": address_country,
            "attn": attn,
            "tel": tel,
            "email": email,
            "bill_code": bill_code,
            "region": region,
            "whatsapp": whatsapp,
            "customer_key_id": customer_key_id,
            "owner_ct_id": owner_ct_id,
            "owner_dept_key": owner_dept_key,
        }
        ensure_customer_id(normalized_client, mode="migration")
        normalized.append(normalized_client)

    def _ambiguous_values(field, *, without_bill=False):
        groups = {}
        for client in normalized:
            if without_bill and normalize_external_identifier(client.get("bill_code")):
                continue
            value = normalize_external_identifier(client.get(field))
            if value:
                groups.setdefault(value, []).append(client)

        ambiguous = set()
        for value, rows in groups.items():
            is_ambiguous = False
            for position, left in enumerate(rows):
                for right in rows[position + 1:]:
                    left_explicit = bool(left.get("_customer_id_was_explicit"))
                    right_explicit = bool(right.get("_customer_id_was_explicit"))
                    if (
                        left_explicit
                        and right_explicit
                        and not customer_ids_equal(
                            left.get("customer_id"), right.get("customer_id")
                        )
                    ):
                        is_ambiguous = True
                        break
                    # Legacy Fuma exports can contain a renamed company under
                    # the same Bill Code. When both records also retain the
                    # same owner and region, treat that as a migration merge;
                    # explicit customer IDs still take the conflict path above.
                    left_owner = normalize_external_identifier(left.get("owner_ct_id"))
                    right_owner = normalize_external_identifier(right.get("owner_ct_id"))
                    left_region = normalize_external_identifier(left.get("region"))
                    right_region = normalize_external_identifier(right.get("region"))
                    same_owner = bool(left_owner and left_owner == right_owner)
                    same_region = bool(left_region and left_region == right_region)
                    if field == "bill_code" and not left_explicit and not right_explicit and same_owner and same_region:
                        continue
                    if not customer_records_compatible(left, right):
                        is_ambiguous = True
                        break
                if is_ambiguous:
                    break
            if not is_ambiguous:
                continue
            ambiguous.add(value)
            id_counts = {}
            for row in rows:
                customer_id = normalize_customer_id(row.get("customer_id"))
                if customer_id:
                    canonical_id = str(uuid.UUID(customer_id))
                    id_counts[canonical_id] = id_counts.get(canonical_id, 0) + 1
            retained_duplicate_ids = set()
            for row in rows:
                customer_id = normalize_customer_id(row.get("customer_id"))
                canonical_id = str(uuid.UUID(customer_id)) if customer_id else ""
                duplicate_id = canonical_id and id_counts.get(canonical_id, 0) > 1
                keep_original = (
                    row.get("_customer_id_was_explicit")
                    and duplicate_id
                    and canonical_id not in retained_duplicate_ids
                )
                if keep_original:
                    retained_duplicate_ids.add(canonical_id)
                elif not row.get("_customer_id_was_explicit") or duplicate_id:
                    row["customer_id"] = disambiguated_customer_id(row)
        return ambiguous

    ambiguous_bill_codes = _ambiguous_values("bill_code")
    ambiguous_key_ids = _ambiguous_values("customer_key_id", without_bill=True)

    deduped = []
    customer_id_index = {}
    bill_code_index = {}
    customer_key_id_index = {}

    def _index_client(client, index):
        customer_id = normalize_customer_id(client.get("customer_id"))
        if customer_id:
            customer_id_index[str(uuid.UUID(customer_id))] = index
        bill_code = normalize_external_identifier(client.get("bill_code"))
        if bill_code and bill_code not in ambiguous_bill_codes:
            bill_code_index[bill_code] = index
        customer_key_id = normalize_external_identifier(client.get("customer_key_id"))
        if (
            not bill_code
            and customer_key_id
            and customer_key_id not in ambiguous_key_ids
        ):
            customer_key_id_index[customer_key_id] = index

    def _unindex_client(client, index):
        customer_id = normalize_customer_id(client.get("customer_id"))
        if customer_id:
            canonical_id = str(uuid.UUID(customer_id))
            if customer_id_index.get(canonical_id) == index:
                customer_id_index.pop(canonical_id, None)
        bill_code = normalize_external_identifier(client.get("bill_code"))
        if (
            bill_code
            and bill_code not in ambiguous_bill_codes
            and bill_code_index.get(bill_code) == index
        ):
            bill_code_index.pop(bill_code, None)
        customer_key_id = normalize_external_identifier(client.get("customer_key_id"))
        if (
            not bill_code
            and customer_key_id
            and customer_key_id not in ambiguous_key_ids
            and customer_key_id_index.get(customer_key_id) == index
        ):
            customer_key_id_index.pop(customer_key_id, None)

    for client in normalized:
        existing_index = find_identity_match(
            client,
            customer_id_index=customer_id_index,
            bill_code_index=bill_code_index,
            customer_key_id_index=customer_key_id_index,
        )
        if existing_index is None:
            deduped.append(client)
            _index_client(client, len(deduped) - 1)
        else:
            existing = deduped[existing_index]
            _unindex_client(existing, existing_index)
            existing_explicit = bool(existing.get("_customer_id_was_explicit"))
            incoming_explicit = bool(client.get("_customer_id_was_explicit"))
            if not existing_explicit and incoming_explicit:
                existing["customer_id"] = client["customer_id"]
            elif existing_explicit and not incoming_explicit:
                client["customer_id"] = existing["customer_id"]
            elif not existing_explicit and not incoming_explicit:
                combined_identity = dict(existing)
                for key in ("bill_code", "customer_key_id"):
                    if client.get(key):
                        combined_identity[key] = client[key]
                combined_identity.pop("customer_id", None)
                ensure_customer_id(combined_identity, mode="migration")
                existing["customer_id"] = combined_identity["customer_id"]
                client["customer_id"] = combined_identity["customer_id"]
            merged = merge_customer_records(existing, client, mode="migration")
            merged["_customer_id_was_explicit"] = existing_explicit or incoming_explicit
            deduped[existing_index] = merged
            _index_client(merged, existing_index)

    for client in deduped:
        client.pop("_customer_id_was_explicit", None)
    result = {"clients": sorted(deduped, key=lambda c: c.get("company_name", ""))}
    return result

def normalize_banks_data(data):
    if not isinstance(data, dict):
        data = {}
    banks = data.get("banks")
    if not isinstance(banks, list):
        banks = []

    normalized = []
    for item in banks:
        if not isinstance(item, dict):
            continue
        bank_name = _coerce_str(item.get("bank_name"))
        currency_code = _coerce_str(item.get("currency_code")).upper()
        if not bank_name or not currency_code:
            continue
        normalized.append(
            {
                "bank_name": bank_name,
                "beneficiary": _coerce_str(item.get("beneficiary")),
                "account_no": _coerce_str(item.get("account_no")),
                "bank_address": _coerce_str(item.get("bank_address")),
                "swift_code": _coerce_str(item.get("swift_code")),
                "currency_code": currency_code,
                "currency_symbol": _coerce_str(item.get("currency_symbol")),
            }
        )

    deduped = {}
    for bank in normalized:
        key = (bank["bank_name"].strip().lower(), bank["currency_code"])
        existing = deduped.get(key)
        if existing is None:
            deduped[key] = bank
        else:
            for field in ["beneficiary", "account_no", "bank_address", "swift_code", "currency_symbol"]:
                if not existing.get(field) and bank.get(field):
                    existing[field] = bank[field]

    result = {"banks": sorted(deduped.values(), key=lambda b: (b.get("currency_code", ""), b.get("bank_name", "")))}
    return result

def normalize_products_data(data, normalize_packing_func):
    if not isinstance(data, dict):
        data = {}
    products = data.get("products")
    if not isinstance(products, list):
        products = []

    normalized = []
    for item in products:
        if not isinstance(item, dict):
            continue
        name = _coerce_str(item.get("name"))
        if not name:
            continue
        packing_raw = _coerce_str(item.get("packing"))
        packing = normalize_packing_func(packing_raw) if packing_raw else ""
        if packing is None:
            packing = packing_raw
        # 保留孚盟商品编号字段（兼容历史里写成 billCode 的情况）
        bill_code = _coerce_str(item.get("bill_code") or item.get("billCode"))
        normalized.append({"name": name, "packing": packing, "bill_code": bill_code})

    deduped = {}
    for prod in normalized:
        key = prod["name"].strip().lower()
        existing = deduped.get(key)
        if existing is None:
            deduped[key] = prod
        else:
            if (not existing.get("packing")) and prod.get("packing"):
                existing["packing"] = prod["packing"]
            if (not existing.get("bill_code")) and prod.get("bill_code"):
                existing["bill_code"] = prod["bill_code"]

    result = {"products": sorted(deduped.values(), key=lambda p: p.get("name", ""))}
    return result

def add_or_update_product_packing(product_name, packing_value, product_file=PRODUCTS_BACKEN_FILE):
    data = load_json_data(product_file, {"products": []})
    if not isinstance(data, dict) or not getattr(data, '_json_writable', False) or not isinstance(data.get('products'), list):
        return False

    products = data.get("products", [])
    product_name_norm = product_name.strip().upper()

    found = False
    for prod in products:
        if prod.get("name", "").strip().upper() == product_name_norm:
            prod["packing"] = packing_value
            found = True
            break
    
    if not found:
        products.append({"name": product_name, "packing": packing_value})

    data["products"] = sorted(products, key=lambda p: p.get("name", ""))
    return save_json_data(product_file, data)


def add_or_update_product_bill_code(product_name, bill_code, product_file=PRODUCTS_BACKEN_FILE):
    """
    单条更新某型号的孚盟商品编号 (bill_code)。
    新型号会自动创建（packing 留空）。
    """
    data = load_json_data(product_file, {"products": []})
    if not isinstance(data, dict) or not getattr(data, '_json_writable', False) or not isinstance(data.get('products'), list):
        return False

    products = data.get("products", [])
    product_name_norm = (product_name or "").strip().upper()
    if not product_name_norm:
        return False

    bill_code = (bill_code or "").strip()

    found = False
    for prod in products:
        if prod.get("name", "").strip().upper() == product_name_norm:
            prod["bill_code"] = bill_code
            found = True
            break

    if not found:
        products.append({"name": product_name, "packing": "", "bill_code": bill_code})

    data["products"] = sorted(products, key=lambda p: p.get("name", ""))
    return save_json_data(product_file, data)


def batch_update_product_bill_codes(name_to_bill_code, product_file=PRODUCTS_BACKEN_FILE):
    """
    批量保存「型号 → bill_code」映射。
    name_to_bill_code: dict[str, str]，键不区分大小写。
    返回保存成功与否的布尔值。
    """
    data = load_json_data(product_file, {"products": []})
    if not isinstance(data, dict) or not getattr(data, '_json_writable', False) or not isinstance(data.get('products'), list):
        return False

    products = data.get("products", [])

    # 建立 upper(name) → 引用 的快速索引
    by_key = {(p.get("name") or "").strip().upper(): p for p in products if isinstance(p, dict)}

    for name, bill_code in (name_to_bill_code or {}).items():
        key = (name or "").strip().upper()
        if not key:
            continue
        bc = (bill_code or "").strip()
        if key in by_key:
            by_key[key]["bill_code"] = bc
        else:
            products.append({"name": name, "packing": "", "bill_code": bc})

    data["products"] = sorted(products, key=lambda p: (p.get("name") or ""))
    return save_json_data(product_file, data)


def update_customer_transaction_table(table_file, order_data):
    """
    Appends order data to the transaction table. Skips products that already exist for the same order_no.
    """
    if not os.path.exists(table_file):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "成交记录"
        headers = ["客户名", "国家", "订单号", "型号", "数量", "单价", "总金额"]
        ws.append(headers)
        header_font = Font(bold=True)
        for cell in ws[1]:
            cell.font = header_font
            cell.alignment = Alignment(horizontal='center')
    else:
        try:
            wb = openpyxl.load_workbook(table_file)
            ws = wb.active
        except Exception:
            log.exception("成交表打开失败: %s", table_file)
            return False

    # Get existing order_no and model combinations to avoid duplicates
    existing_records = set()
    for row in ws.iter_rows(min_row=2, values_only=True):
        if len(row) >= 4:
            order_no = str(row[2])
            model = str(row[3])
            existing_records.add((order_no, model))

    customer = order_data.get('buyer', {}).get('company_name', '')
    country = order_data.get('buyer', {}).get('address_country', '')
    order_no = order_data.get('invoice', {}).get('invoice_no', '')
    
    added = False
    for product in order_data.get('products', []):
        model = product.get('model', '')
        if (str(order_no), str(model)) in existing_records:
            continue
            
        qty = product.get('qty', 0)
        price = product.get('unit_price', 0)
        total = product.get('line_amount', 0)
        
        ws.append([customer, country, order_no, model, qty, price, total])
        added = True
            
    if added:
        # Adjust column widths
        for col in ws.columns:
            max_length = 0
            column = col[0].column_letter
            for cell in col:
                try:
                    if cell.value and len(str(cell.value)) > max_length:
                        max_length = len(str(cell.value))
                except:
                    pass
            adjusted_width = (max_length + 2)
            ws.column_dimensions[column].width = adjusted_width
        
        try:
            wb.save(table_file)
            return True
        except Exception:
            log.exception("成交表保存失败: %s", table_file)
            return False
    return True

