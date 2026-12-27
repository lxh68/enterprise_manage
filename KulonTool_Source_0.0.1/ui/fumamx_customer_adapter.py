"""Read-only Fumamx customer access with a disposable offline snapshot.

KulonTool uses Fumamx only as a read-only source of customer and contact
details. Quotation, PI and CI/PL data are created inside KulonTool and are not
read from Fumamx.
"""

from __future__ import annotations

import threading
from ui import feedback as messagebox
from typing import Any, Callable, Iterable, Mapping, Optional

from utils.customer_identity import fuma_customer_id
from utils.fumamx_client import FumamxClient
from utils.customer_cache import customer_scope, save_customer_cache, load_customer_cache, cacheable_customers


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def normalize_customers(records: Iterable[Mapping[str, Any]]) -> list[dict]:
    customers = []
    for source in records or ():
        customer = dict(_mapping(source))
        customer.pop("raw", None)
        customer["customer_id"] = fuma_customer_id(
            bill_code=customer.get("bill_code"),
            customer_key_id=customer.get("customer_key_id"),
        )
        primary_name = str(customer.get("attn") or "").strip()
        customer["contacts"] = []
        if primary_name:
            customer["contacts"].append(
                {
                    "contact_name": primary_name,
                    "tel": customer.get("tel", ""),
                    "email": customer.get("email", ""),
                    "whatsapp": customer.get("whatsapp", ""),
                    "is_primary": True,
                }
            )
        customers.append(customer)
    return customers


def _post(ctx: Any, callback: Callable[[], None]) -> bool:
    post = getattr(ctx, "post_to_ui", None)
    return bool(callable(post) and post(callback))


def refresh_customers_async(
    ctx: Any,
    root: Any,
    *,
    on_success: Optional[Callable[[int], None]] = None,
    on_finish: Optional[Callable[[], None]] = None,
) -> bool:
    """Replace memory and cache only after a successful scoped online read."""

    client = FumamxClient(
        _mapping(getattr(ctx, "config_data", {})).get("fumamx_api_settings", {})
    )
    if not client.enabled:
        messagebox.showwarning(
            "孚盟未配置",
            "请先由管理员启用孚盟并填写 App ID/App Secret。",
            parent=root,
        )
        return False

    scope = customer_scope(ctx)
    if scope is None:
        return False
    generation = getattr(ctx, 'customer_refresh_generation', 0) + 1
    ctx.customer_refresh_generation = generation

    def still_current():
        return (getattr(ctx, 'customer_refresh_generation', 0) == generation
                and customer_scope(ctx) == scope)

    def finish_error(message):
        if still_current():
            _finish_with_error(root, message, on_finish)
        elif callable(on_finish):
            on_finish()

    def worker():
        try:
            records, message = client.list_customers()
        except Exception:
            records, message = None, '请求异常，已保留原客户资料。'
        if records is None:
            _post(
                ctx,
                lambda: finish_error(f"刷新孚盟客户失败：{message}（已保留原资料）"),
            )
            return
        try:
            customers = ctx.perm.filter_clients(cacheable_customers(normalize_customers(records)))
        except (ValueError, TypeError, AttributeError):
            _post(ctx, lambda: finish_error('孚盟客户数据格式异常，已保留原资料。'))
            return

        def apply_result():
            if not still_current():
                if callable(on_finish):
                    on_finish()
                return
            saved = save_customer_cache(ctx, customers)
            ctx.clients_data = {"clients": customers}
            ctx.customer_cache_scope = scope
            if saved:
                _, status = load_customer_cache(ctx)
                ctx.customer_cache_status = status.replace('只读离线缓存', '孚盟刷新成功，缓存时间').split('；')[0]
            else:
                ctx.customer_cache_status = '客户来源：孚盟在线资料；离线缓存保存未确认，重启可能回到旧资料'
                messagebox.showwarning('离线缓存保存未确认', ctx.customer_cache_status, parent=root)
            if callable(on_success):
                on_success(len(customers))
            if callable(on_finish):
                on_finish()

        _post(ctx, apply_result)

    threading.Thread(
        target=worker,
        daemon=True,
        name="fumamx-customer-refresh",
    ).start()
    return True


def load_customer_contacts_async(
    ctx: Any,
    root: Any,
    customer: Mapping[str, Any],
    on_loaded: Callable[[list[dict]], None],
) -> bool:
    """Load one customer's contacts into the current process only."""

    key_id = str(_mapping(customer).get("customer_key_id") or "").strip()
    if not key_id:
        return False
    client = FumamxClient(
        _mapping(getattr(ctx, "config_data", {})).get("fumamx_api_settings", {})
    )
    if not client.enabled:
        return False

    def worker():
        records, message = client.list_customer_contacts(key_id)
        if records is None:
            _post(
                ctx,
                lambda: messagebox.showerror(
                    "孚盟联系人", f"读取联系人失败：{message}", parent=root
                ),
            )
            return
        contacts = []
        for record in records:
            item = dict(_mapping(record))
            item.pop("raw", None)
            contacts.append(item)
        _post(ctx, lambda: on_loaded(contacts))

    threading.Thread(
        target=worker,
        daemon=True,
        name="fumamx-contact-load",
    ).start()
    return True


def _finish_with_error(root: Any, message: str, on_finish: Optional[Callable]) -> None:
    messagebox.showerror("孚盟 API", message, parent=root)
    if callable(on_finish):
        on_finish()


__all__ = [
    "load_customer_contacts_async",
    "normalize_customers",
    "refresh_customers_async",
]
