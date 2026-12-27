"""Procurement table conventions and supplier profile fields."""

TABLE_PREFIX = 'procurement_'
AUDIT_FIELDS = ('created_at', 'created_by', 'updated_at', 'updated_by', 'version')
EXTERNAL_KEYS = ('external_order_id', 'business_reference_id')

SUPPLIER_FIELDS = {
    'name': ('名称', 120),
    'tax_id': ('税号', 64),
    'address': ('地址', 255),
    'contact': ('联系人', 60),
    'phone': ('电话', 64),
}
