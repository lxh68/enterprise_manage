# -*- coding: utf-8 -*-
"""Pure document-workflow helpers shared by UI and server-side adapters."""

from __future__ import annotations

import math
import re
import unicodedata
from copy import deepcopy
from utils.calculations import merge_invoice_fees
from datetime import datetime
from typing import Any, Iterable, Mapping

from config import CUFT_TO_CBM
from utils.calculations import (
    calculate_gross_weight_with_buffer,
    calculate_lcl_carton_adjustments,
    normalize_packing_input,
    parse_packing_components,
    round_up_cbm,
)
from utils.customer_identity import normalize_customer_id


def _text(value: Any) -> str:
    return str(value or "").strip()


def _amount(value: Any) -> float:
    if isinstance(value, bool):
        return 0.0
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        text = _text(value).replace(",", "")
        for prefix in ("US$", "HK$", "A$", "C$", "S$", "$", "€", "£", "¥", "￥"):
            text = text.replace(prefix, "")
        try:
            return float(text or 0)
        except (TypeError, ValueError):
            return 0.0


def _invoice_no(order: Mapping[str, Any]) -> str:
    invoice = order.get("invoice") if isinstance(order.get("invoice"), Mapping) else {}
    return _text(invoice.get("invoice_no"))


def _coverage_key(value: Any) -> str:
    return unicodedata.normalize("NFKC", str(value or "")).strip().casefold()


class _NormalizedCoverageSet(set):
    """Marker for normalized indexes produced by build_cipl_coverage."""


def _coverage_values(value: Any) -> Iterable[Any]:
    if isinstance(value, (list, tuple, set, frozenset)):
        return value
    return (value,)


def _normalized_coverage_set(values: Iterable[str]) -> set[str]:
    if isinstance(values, _NormalizedCoverageSet):
        return values
    return {_coverage_key(value) for value in values}


def build_cipl_coverage(records: Iterable[Mapping[str, Any]]) -> dict[str, set[str]]:
    """Build normalized PI and invoice indexes from CI & PL history."""
    coverage = {
        "pi_ids": _NormalizedCoverageSet(),
        "invoice_nos": _NormalizedCoverageSet(),
    }
    for record in records or ():
        if not isinstance(record, Mapping):
            continue
        for field in ("covered_pi_ids", "source_pi_ids"):
            for value in _coverage_values(record.get(field)):
                key = _coverage_key(value)
                if key:
                    coverage["pi_ids"].add(key)

        order_id = _coverage_key(record.get("order_id"))
        if order_id.startswith("pi_"):
            coverage["pi_ids"].add(order_id)

        for field in (
            "covered_invoice_nos",
            "source_invoice_nos",
            "merged_invoice_nos",
            "invoice_no",
        ):
            for value in _coverage_values(record.get(field)):
                key = _coverage_key(value)
                if key:
                    coverage["invoice_nos"].add(key)
    return coverage


def pi_has_generated_cipl(
    order: Mapping[str, Any],
    coverage: Mapping[str, Iterable[str]],
) -> bool:
    """Return whether a PI order is covered by a generated CI & PL record."""
    if not isinstance(order, Mapping) or not isinstance(coverage, Mapping):
        return False

    covered_pi_ids = _normalized_coverage_set(coverage.get("pi_ids", ()))
    covered_invoice_nos = _normalized_coverage_set(
        coverage.get("invoice_nos", ())
    )

    pi_id = _coverage_key(order.get("pi_id"))
    if pi_id and pi_id in covered_pi_ids:
        return True
    order_id = _coverage_key(order.get("order_id"))
    if order_id.startswith("pi_") and order_id in covered_pi_ids:
        return True

    invoice = order.get("invoice") if isinstance(order.get("invoice"), Mapping) else {}
    invoice_no = _coverage_key(invoice.get("invoice_no") or order.get("invoice_no"))
    return bool(invoice_no and invoice_no in covered_invoice_nos)


def _invoice_recency_key(order: Mapping[str, Any]) -> datetime:
    invoice = order.get("invoice") if isinstance(order.get("invoice"), Mapping) else {}
    for part in _text(invoice.get("invoice_no")).split("-"):
        if len(part) == 6 and part.isdigit():
            try:
                return datetime.strptime(part, "%y%m%d")
            except ValueError:
                pass
    offering_date = _text(invoice.get("offering_date"))
    for date_format in ("%Y-%m-%d", "%d-%b-%y", "%d-%b-%Y", "%Y/%m/%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(offering_date, date_format)
        except ValueError:
            continue
    return datetime.min


def _unique_join(values: Iterable[Any], separator: str = " / ") -> str:
    result = []
    seen = set()
    for value in values:
        text = _text(value)
        key = text.casefold()
        if text and key not in seen:
            seen.add(key)
            result.append(text)
    return separator.join(result)


def _packing_public_value(product: Mapping[str, Any]) -> dict[str, Any]:
    name = _text(product.get("name") or product.get("model"))
    packing = _text(product.get("packing"))
    parsed = parse_packing_components(packing) if packing else None
    return {
        "name": name,
        "model": name,
        "bill_code": _text(product.get("bill_code")),
        "packing": packing,
        "packing_parsed": parsed or {},
    }


def search_product_catalog(
    products: Iterable[Mapping[str, Any]],
    query: str = "",
    limit: int = 20,
) -> list[dict[str, Any]]:
    """Search the local product catalog without exposing its backing file."""
    try:
        selected_limit = max(1, min(int(limit), 100))
    except (TypeError, ValueError):
        selected_limit = 20
    needle = _text(query).upper()
    matches = []
    for raw in products or ():
        if not isinstance(raw, Mapping):
            continue
        row = _packing_public_value(raw)
        name = row["name"].upper()
        bill_code = row["bill_code"].upper()
        if needle and needle not in name and needle not in bill_code:
            continue
        if needle == name or needle == bill_code:
            rank = 0
        elif name.startswith(needle) or bill_code.startswith(needle):
            rank = 1
        else:
            rank = 2
        matches.append((rank, len(name), name, row))
    matches.sort(key=lambda item: item[:3])
    return [item[3] for item in matches[:selected_limit]]


def _customer_identity(orders: list[dict[str, Any]]) -> tuple[str, str]:
    ids = []
    names = []
    for order in orders:
        buyer = order.get("buyer") if isinstance(order.get("buyer"), Mapping) else {}
        customer_id = normalize_customer_id(buyer.get("customer_id"))
        ids.append(customer_id)
        names.append(" ".join(_text(buyer.get("company_name")).casefold().split()))
    if any(ids):
        if not all(ids) or len(set(ids)) != 1:
            raise ValueError("selected PI orders do not share one stable customer")
        return "id", ids[0]
    if not all(names) or len(set(names)) != 1:
        raise ValueError("selected PI orders do not share one customer")
    return "legacy", names[0]


def _validate_same_currency(orders: list[dict[str, Any]]) -> None:
    codes = {
        _text((order.get("bank") or {}).get("currency_code") or order.get("currency_code")).upper()
        for order in orders
    }
    symbols = {
        _text((order.get("fees") or {}).get("currency_symbol"))
        for order in orders
    }
    codes.discard("")
    symbols.discard("")
    if len(codes) > 1 or len(symbols) > 1:
        raise ValueError("selected PI orders use different currencies")


def merge_pi_orders_for_cipl(
    orders: Iterable[Mapping[str, Any]],
    primary_invoice_no: str = "",
) -> dict[str, Any]:
    """Merge same-customer PI orders while preserving every CI product line."""
    selected = [deepcopy(dict(order)) for order in orders or () if isinstance(order, Mapping)]
    if not selected:
        raise ValueError("at least one PI order is required")
    invoice_map = {}
    for order in selected:
        number = _invoice_no(order)
        if not number or number in invoice_map:
            raise ValueError("PI invoice numbers must be present and unique")
        invoice_map[number] = order
    _customer_identity(selected)
    _validate_same_currency(selected)

    requested_primary = _text(primary_invoice_no)
    if requested_primary:
        if requested_primary not in invoice_map:
            raise ValueError("primary invoice must be selected")
        base = invoice_map[requested_primary]
    else:
        base = max(selected, key=_invoice_recency_key)

    invoice_nos = [_invoice_no(order) for order in selected]
    po_nos = [
        _text(((order.get("invoice") or {}).get("po_no")))
        for order in selected
    ]
    products = []
    for order in selected:
        source_invoice_no = _invoice_no(order)
        for product in order.get("products") or ():
            if not isinstance(product, Mapping):
                continue
            row = deepcopy(dict(product))
            row["source_invoice_no"] = source_invoice_no
            row["line_no"] = len(products) + 1
            products.append(row)

    fees = deepcopy(base.get("fees") or {})
    fees.update(merge_invoice_fees(selected))

    invoice = deepcopy(base.get("invoice") or {})
    invoice["invoice_no"] = _invoice_no(base)
    invoice["po_no"] = _unique_join(po_nos)
    merged = deepcopy(base)
    merged["invoice"] = invoice
    merged["products"] = products
    merged["packing_sources"] = [
        {"invoice": deepcopy(order.get("invoice") or {}),
         "products": deepcopy(order.get("products") or []),
         "terms": deepcopy(order.get("terms") or {})}
        for order in selected
    ]
    merged["fees"] = fees
    merged["merged_invoice_nos"] = list(dict.fromkeys(invoice_nos))
    merged["source_pi_ids"] = list(
        dict.fromkeys(
            _text(order.get("pi_id") or order.get("order_id") or f"PI_{_invoice_no(order)}")
            for order in selected
        )
    )
    merged["order_id"] = f"CIPL_{invoice['invoice_no']}"
    return merged


def _group_products_for_cross_pi_packing(
    products: Iterable[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    grouped = []
    grouped_by_key = {}
    for index, product in enumerate(products or ()):
        if not isinstance(product, Mapping):
            continue
        model = _text(product.get("model") or product.get("name"))
        packing_raw = _text(product.get("packing"))
        normalized_packing = normalize_packing_input(packing_raw)
        packing = normalized_packing or packing_raw
        model_key = "".join(model.upper().split())
        components = parse_packing_components(normalized_packing) if normalized_packing else None
        if components:
            packing_key: Any = (
                components["unit_kg"],
                components["pcs_per_carton"],
                components["ctn_kg"],
                round(components["ctn_cbm"], 9),
            )
        else:
            packing_key = packing.casefold()
        key = (model_key or f"__line_{index}", packing_key)
        target = grouped_by_key.get(key)
        if target is None:
            target = {
                "model": model,
                "packing": packing,
                "qty": 0.0,
                "source_invoice_nos": [],
            }
            grouped_by_key[key] = target
            grouped.append(target)
        target["qty"] += _amount(product.get("qty"))
        source_invoice_no = _text(product.get("source_invoice_no"))
        if source_invoice_no and source_invoice_no not in target["source_invoice_nos"]:
            target["source_invoice_nos"].append(source_invoice_no)
    return grouped


def build_cross_pi_pl_rows(
    products: Iterable[Mapping[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, float], bool]:
    """Build PL rows after one shared cross-PI packing pass."""
    rows = []
    lcl_products = []
    lcl_row_indexes = []
    for product in _group_products_for_cross_pi_packing(products):
        qty = _amount(product.get("qty"))
        normalized = normalize_packing_input(product.get("packing", ""))
        row = {
            "model": product.get("model", ""),
            "source_invoice_nos": list(product.get("source_invoice_nos") or []),
            "qty": qty,
            "num_ctns": 0,
            "carton_fraction": 0.0,
            "gw": 0.0,
            "nw": 0.0,
            "volume": 0.0,
            "pcs_per_ctn": 0,
        }
        if normalized:
            components = parse_packing_components(normalized)
            if components and components["pcs_per_carton"] > 0:
                pcs_per_carton = components["pcs_per_carton"]
                row["pcs_per_ctn"] = pcs_per_carton
                row["carton_fraction"] = qty / pcs_per_carton
                row["gw"] = calculate_gross_weight_with_buffer(
                    components["ctn_kg"], pcs_per_carton, qty
                )
                row["nw"] = math.ceil(components["unit_kg"] * qty * 100) / 100
                row["volume"] = round_up_cbm(
                    (components["cuft"] / pcs_per_carton) * qty * CUFT_TO_CBM
                )
                lcl_products.append({"qty": qty, "pcs_per_carton": pcs_per_carton})
                lcl_row_indexes.append(len(rows))
        rows.append(row)

    lcl_cartons, needs_manual_warning = calculate_lcl_carton_adjustments(lcl_products)
    for index, row_index in enumerate(lcl_row_indexes):
        rows[row_index]["num_ctns"] = lcl_cartons[index]
    totals = {
        "cartons": sum(int(row["num_ctns"]) for row in rows),
        "qty": sum(float(row["qty"]) for row in rows),
        "gw": sum(float(row["gw"]) for row in rows),
        "nw": sum(float(row["nw"]) for row in rows),
        "volume": sum(float(row["volume"]) for row in rows),
    }
    return rows, totals, needs_manual_warning


def _packing_summary_values(order):
    from core.pi_importer import _parse_packing_summary
    terms = order.get('terms') or {}
    summary = terms.get('packing_summary') or _parse_packing_summary(
        _text(terms.get('packing_qty_cartons')), _text(terms.get('packing_gw_volume')))
    values = {}
    for key, source in (('cartons','cartons'),('gw','gw'),('volume','cbm'),('nw','nw')):
        match = re.fullmatch(r'\s*(\d+(?:\.\d+)?)\s*(?:Cartons?|KGS?|CBM)?\s*',
                             _text(summary.get(source)), re.IGNORECASE)
        if match:
            value = float(match.group(1))
            if math.isfinite(value) and value > 0 and (key != 'cartons' or value.is_integer()):
                values[key] = value
    return values


def build_cipl_packing(data, builder=build_cross_pi_pl_rows, *, catalog=None):
    """Fill absent packing from exact catalog matches without changing source PIs.

    Conflicting duplicate models are deliberately not guessed. Existing valid PI
    specifications take precedence. Incomplete source PIs still use their whole
    original summary, avoiding a partial calculation plus a duplicate summary.
    """
    prepared = deepcopy(data)
    index = {}
    entries = catalog.get('products', []) if isinstance(catalog, Mapping) else catalog or []
    def model_key(value):
        return unicodedata.normalize('NFKC', _text(value)).upper()
    def valid_packing(value):
        normalized = normalize_packing_input(value or '') or ''
        components = parse_packing_components(normalized)
        return normalized if components and components['pcs_per_carton'] > 0 else ''
    for entry in entries:
        key = model_key(entry.get('name') or entry.get('model'))
        packing = valid_packing(entry.get('packing'))
        if key and packing:
            index.setdefault(key, set()).add(packing)
    matched, missing = set(), set()
    sources = prepared.get('packing_sources') or [prepared]
    for order in sources:
        for product in order.get('products') or []:
            if valid_packing(product.get('packing')):
                continue
            key = model_key(product.get('model'))
            candidates = index.get(key, set())
            if len(candidates) == 1:
                product['packing'] = next(iter(candidates))
                matched.add(key)
            else:
                missing.add(key or '未填写型号')
    # The normal cross-PI path uses the flattened list; keep it in sync with
    # the enriched source lists, including when every PI has valid specs.
    if prepared.get('packing_sources'):
        for product in prepared.get('products') or []:
            if not valid_packing(product.get('packing')):
                candidates = index.get(model_key(product.get('model')), set())
                if len(candidates) == 1:
                    product['packing'] = next(iter(candidates))
    rows, totals, warning = _build_cipl_packing(prepared, builder)
    if catalog is not None:
        unknown = set(totals.get('unknown_fields') or [])
        if any(not row.get('packing_summary_only') and row.get('pcs_per_ctn', 0) <= 0 for row in rows):
            unknown.update(('cartons','gw','nw','volume'))
        totals['unknown_fields'] = sorted(unknown)
        totals['catalog_matches'] = sorted(matched)
        totals['catalog_unmatched'] = sorted(missing)
        original = [_packing_summary_values(order) for order in sources]
        totals['source_packing_totals'] = {
            field: sum(values[field] for values in original)
            for field in ('cartons','gw','nw','volume')
            if original and all(field in values for values in original)
        }
    return rows, totals, warning


def packing_comparison_text(totals):
    """Compare the final (possibly edited) totals with preserved PI summaries."""
    differences = []
    unknown = set(totals.get('unknown_fields') or [])
    for field, label, unit, precision in (
        ('cartons','箱数','箱',0), ('gw','毛重','KGS',2),
        ('nw','净重','KGS',2), ('volume','体积','CBM',3),
    ):
        original = (totals.get('source_packing_totals') or {}).get(field)
        if original is None or field in unknown:
            continue
        current = totals[field]
        if round(current, precision) != round(original, precision):
            differences.append(f'{label}：原 PI {original:.{precision}f} {unit} → 本次 {current:.{precision}f} {unit}')
    return '\n'.join(differences)


def _build_cipl_packing(data, builder=build_cross_pi_pl_rows):
    """Preserve PI-level packing totals when product-level specifications are absent.

    Summary values belong to their source PI, never to an individual model.
    Fully specified products still share the original cross-PI packing pass.
    """
    normal, summary_orders = [], []
    for order in data.get('packing_sources') or [data]:
        products = order.get('products') or []
        values = _packing_summary_values(order)
        complete = all(parse_packing_components(normalize_packing_input(p.get('packing','')) or '')
                       for p in products)
        if products and not complete and values:
            summary_orders.append((order, values))
        else:
            normal.extend(products)
    if not summary_orders:
        return builder(data.get('products') or [])
    rows, totals, warning = builder(normal)
    unknown = set() if all(parse_packing_components(normalize_packing_input(p.get('packing','')) or '')
                          for p in normal) else {'cartons','gw','nw','volume'}
    invoices = []
    for order, values in summary_orders:
        # No allocation or catalog-based guess: keep each model's packing blank.
        blank_products = [dict(p, packing='') for p in order.get('products') or []]
        blank_rows, blank_totals, _ = builder(blank_products)
        for row in blank_rows:
            row['packing_summary_only'] = True
        rows.extend(blank_rows)
        totals['qty'] += blank_totals['qty']
        for key in ('cartons','gw','nw','volume'):
            if key in values:
                totals[key] += values[key]
            else:
                unknown.add(key)
        invoices.append(_invoice_no(order))
    totals['cartons'] = int(totals['cartons'])
    totals['unknown_fields'] = sorted(unknown)
    totals['summary_invoices'] = invoices
    return rows, totals, warning


def packing_summary_fields(
    products: Iterable[Mapping[str, Any]],
) -> tuple[str, str, list[dict[str, Any]], dict[str, float], bool]:
    selected_products = [product for product in products or () if isinstance(product, Mapping)]
    rows, totals, warning = build_cross_pi_pl_rows(selected_products)
    total_qty = sum(_amount(product.get("qty")) for product in selected_products)
    carton_unit = "Carton" if int(totals["cartons"]) == 1 else "Cartons"
    qty_text = int(total_qty) if float(total_qty).is_integer() else total_qty
    return (
        f"{qty_text} PCS / {int(totals['cartons'])} {carton_unit}",
        f"G.W.: {totals['gw']:.2f} KGS Volume: {totals['volume']:.3f} CBM",
        rows,
        totals,
        warning,
    )
