"""Workstation-only CI/PL corrections; never writes a source PI or server history."""
from copy import deepcopy
from decimal import Decimal
import math
from utils.calculations import money_amount


def physical_number(value, *, integer=False):
    try:
        number = float(str(value).strip())
    except (ValueError, TypeError):
        raise ValueError('请输入有效数字') from None
    if not math.isfinite(number) or number < 0 or (integer and not number.is_integer()):
        raise ValueError('请输入非负整数' if integer else '请输入非负有限数字')
    return int(number) if integer else number


class CIPLDraft:
    def __init__(self, selection):
        self.selection = selection
        self.headers = {}
        self.products = {}
        self.packing_rows = {}
        self.totals = {}

    @property
    def changed(self):
        return bool(self.headers or self.products or self.packing_rows or self.totals)

    def set_header(self, path, value):
        self.headers[path] = str(value).strip()

    def set_product(self, index, field, value):
        if field == 'model':
            value = str(value).strip()
            if not value:
                raise ValueError('型号不能为空')
        elif field in ('qty', 'unit_price'):
            value = physical_number(value)
        else:
            raise ValueError('此列由数量和单价自动计算')
        self.products.setdefault(index, {})[field] = value
        # Regrouping/quantity changes invalidate manual row packing corrections.
        if field in ('model', 'qty'):
            self.packing_rows.clear()
            self.totals.clear()

    def set_packing(self, index, field, value):
        if field not in ('cartons', 'gw', 'nw', 'volume'):
            raise ValueError('请在产品明细中修改型号或数量')
        number = physical_number(value, integer=field == 'cartons')
        target = self.totals if index is None else self.packing_rows.setdefault(index, {})
        target[field] = number

    def apply(self, data):
        result = deepcopy(data)
        for (section, field), value in self.headers.items():
            result.setdefault(section, {})[field] = value

        def apply_products(products, offset=0):
            for index, product in enumerate(products, offset):
                edits = self.products.get(index)
                if not edits:
                    continue
                product.update(edits)
                if 'qty' in edits or 'unit_price' in edits:
                    product['line_amount'] = float(money_amount(
                        Decimal(str(product.get('qty', 0))) * Decimal(str(product.get('unit_price', 0)))))

        apply_products(result.get('products') or [])
        offset = 0
        for source in result.get('packing_sources') or []:
            products = source.get('products') or []
            apply_products(products, offset)
            offset += len(products)
        if any('qty' in edit or 'unit_price' in edit for edit in self.products.values()):
            fees = result.setdefault('fees', {})
            total = sum((money_amount(p.get('line_amount', 0)) for p in result.get('products') or []), Decimal(0))
            total += sum((money_amount(fees.get(k, 0)) for k in ('bank_fee', 'freight', 'co_bl_fee')), Decimal(0))
            fees['total_amount'] = float(money_amount(total))
        return result

    def apply_packing(self, rows, totals):
        rows, totals = deepcopy(rows), deepcopy(totals)
        unknown = set(totals.get('unknown_fields') or [])
        for index, fields in self.packing_rows.items():
            if index >= len(rows):
                continue
            row = rows[index]
            known = set(row.get('packing_known_fields') or [])
            for field, value in fields.items():
                row['num_ctns' if field == 'cartons' else field] = value
                if field == 'cartons':
                    row['carton_fraction'] = value
                known.add(field)
            row['packing_known_fields'] = sorted(known)
        for field in ('cartons', 'gw', 'nw', 'volume'):
            if rows and self.packing_rows and any(field in values for values in self.packing_rows.values()):
                if all(row.get('pcs_per_ctn', 0) > 0 or field in row.get('packing_known_fields', []) for row in rows):
                    totals[field] = sum(row['num_ctns' if field == 'cartons' else field] for row in rows)
                    unknown.discard(field)
            if field in self.totals:
                totals[field] = self.totals[field]
                unknown.discard(field)
        totals['unknown_fields'] = sorted(unknown)
        return rows, totals
