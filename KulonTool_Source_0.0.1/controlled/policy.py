"""Fixed protocol names; never accept filesystem paths or arbitrary methods."""
COLLECTIONS = {
    'quotations': ('quotations.json', 'quotations'),
    'orders': ('order.json', 'orders'),
    'freight': ('freight_inquiries.json', 'inquiries'),
    'products': ('products_backen.json', 'products'),
    'rates': ('freight_rates.json', None),
    'config': ('config.json', None),
}
AUTH_READ = frozenset({'load_users', 'get_user', 'get_user_by_username',
    'load_operators', 'get_all_operators', 'get_operator_by_username',
    'get_operator_usernames_for_region'})
AUTH_ADMIN = frozenset({'add_user', 'delete_user', 'update_user_enabled',
    'update_user_permissions', 'update_user_profile', 'update_user_assigned_operators',
    'change_password', 'add_operator', 'update_operator', 'delete_operator'})
AUTH_METHODS = AUTH_READ | AUTH_ADMIN | {'change_own_password'}
PATH_FIELDS = frozenset({'docx_path', 'pdf_path', 'archive_docx_path', 'archive_pdf_path'})
MAX_BODY = 24 * 1024 * 1024
MAX_FILE = 12 * 1024 * 1024


def source_revision(row):
    import hashlib
    import json
    source = {k: v for k, v in row.items() if k != 'status'}
    return hashlib.sha256(json.dumps(source, sort_keys=True, ensure_ascii=False, allow_nan=False).encode('utf-8')).hexdigest()
