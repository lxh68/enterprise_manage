"""Stable page identities and later business invariants.

An order owns one demand; cross-order grouping must retain original PI lines.
Supplier lists own one supplier and allocation rows retain source order quantities.
Purchase-list and sales-order archival have independent lifecycles.
"""

PAGES = {
    'demands': '采购需求',
    'summary': '采购需求汇总',
    'suppliers': '供应商管理',
    'supplier-lists': '供应商采购清单',
    'payments': '付款清单',
    'receipts': '交付登记',
    'orders': '销售订单进度',
}
