"""Fixed, authenticated Fumamx operations; no arbitrary URL or module proxy."""
import base64
from pathlib import Path
import config
from core.permissions import PermissionChecker
from controlled.authority import reject
from controlled import service_credentials as credentials
from controlled.policy import MAX_FILE


def handle_fumamx(user, name, body):
    from utils.fumamx_client import FumamxClient
    admin = user.get('role') == 'admin'
    if name == 'settings':
        return {**credentials.settings(), 'secret_configured': bool(credentials.secret())}
    if name in ('save_settings', 'save_secret', 'clear_secret', 'test'):
        if not admin:
            reject('forbidden', '孚盟配置仅限管理员')
        if name == 'save_secret':
            return credentials.store_secret(body.get('secret'))
        if name == 'clear_secret':
            return credentials.clear_secret()
        if name == 'save_settings':
            return credentials.save_settings(body.get('settings', {}))
        client = FumamxClient(body.get('settings') or credentials.settings(), app_secret=body.get('secret') or None)
        return client.test_connection()
    client = FumamxClient(credentials.settings())
    if name == 'customers':
        rows, message = client.list_customers()
        if rows is None:
            return [None, message]
        rows = PermissionChecker(user).filter_clients(rows)
        return [[{k: v for k, v in row.items() if k != 'raw'} for row in rows], message]
    if name == 'contacts':
        key = body.get('customer_key_id')
        if not isinstance(key, str) or not key or len(key) > 256:
            reject('invalid', '客户标识无效')
        customer, _ = client.get_customer_detail_by_key_id(key)
        if not customer or not PermissionChecker(user).can_see_client(customer):
            reject('forbidden', '无权读取此客户联系人')
        rows, message = client.list_customer_contacts(key)
        return [[{k: v for k, v in row.items() if k != 'raw'} for row in rows] if rows is not None else None, message]
    if name == 'image':
        model, code = body.get('model'), body.get('bill_code')
        if not isinstance(model, str) or not isinstance(code, str) or not model or not code or max(len(model), len(code)) > 256:
            reject('invalid', '型号信息无效')
        cache = Path(config.DATA_DIR) / 'product_images'
        cache.mkdir(exist_ok=True)
        path, message = client.fetch_product_image(model, code, cache_dir=str(cache), force_refresh=body.get('force_refresh') is True)
        if not path:
            return [None, message]
        target = Path(path).resolve()
        if not target.is_relative_to(cache.resolve()) or target.stat().st_size > MAX_FILE:
            reject('invalid', '商品图片缓存异常')
        return [{'content': base64.b64encode(target.read_bytes()).decode('ascii')}, message]
    reject('forbidden', '不支持的孚盟操作')
