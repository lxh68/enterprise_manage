"""Strict, read-only client for Fumamx customer/contact and product images.

The client intentionally has no configurable base URL and no write methods.
Only documented HTTPS endpoints on ``opengw.fumamx.com`` are reachable for
API calls; signed product-image downloads are separately restricted to
``cdncerespuc.fumamx.com``. Each redirect is followed manually after the same
validation has been applied.

Generic API responses stay in memory. Customer/contact helpers return
normalized records with only a minimal source identity. Product details are
only allowed by billCode to resolve ``imagesId``; product listing and writes
are intentionally unavailable.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple
from urllib.parse import urljoin, urlsplit

import requests

from config import PRODUCT_IMAGES_DIR
from utils.fumamx_credentials import load_app_secret


FUMAMX_ORIGIN = "https://opengw.fumamx.com"
TOKEN_PATH = "/auth-server/open/acquire_token"
LIST_PATH = "/bill-server/pure/get_page_list"
OPEN_DETAIL_PATH = "/open-platform-server/pure/get_detail_info"

TOKEN_URL = FUMAMX_ORIGIN + TOKEN_PATH
LIST_URL = FUMAMX_ORIGIN + LIST_PATH
OPEN_DETAIL_URL = FUMAMX_ORIGIN + OPEN_DETAIL_PATH

CUSTOMER_MODULE = "NewBF001"
CONTACT_MODULE = "NewBF003"
FOLLOWUP_MODULE = "NewBF004"
PRODUCT_MODULE = "NewPP001"
SALES_ORDER_MODULE = "NewSC002"
_ALLOWED_PATHS = frozenset({TOKEN_PATH, LIST_PATH, OPEN_DETAIL_PATH})
_DETAIL_STRUCTS = {
    CUSTOMER_MODULE: frozenset({1, 16, 28}),
    CONTACT_MODULE: frozenset({1}),
    FOLLOWUP_MODULE: frozenset({1}),
    # Product detail is allowlisted only for resolving an image by billCode.
    # Product listing/search and product writes remain unavailable.
    PRODUCT_MODULE: frozenset({1}),
}
_LIST_MODULES = frozenset({CUSTOMER_MODULE, CONTACT_MODULE, FOLLOWUP_MODULE})
_DETAIL_PATH_BY_MODULE = {
    CUSTOMER_MODULE: OPEN_DETAIL_PATH,
    CONTACT_MODULE: OPEN_DETAIL_PATH,
    FOLLOWUP_MODULE: OPEN_DETAIL_PATH,
    PRODUCT_MODULE: OPEN_DETAIL_PATH,
}
_FUMAMX_IMAGE_HOSTS = frozenset({
    "opengw.fumamx.com",
    "cdncerespuc.fumamx.com",
})
_IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp")
_MAX_IMAGE_BYTES = 12 * 1024 * 1024
_REDIRECT_CODES = frozenset({301, 302, 303, 307, 308})
_MAX_REDIRECTS = 5
_MAX_PAGE_SIZE = 500
_MAX_PAGES = 100
_LOG = logging.getLogger(__name__)


class _FumamxError(RuntimeError):
    pass


class _FumamxHttpError(_FumamxError):
    def __init__(self, status_code: int):
        self.status_code = status_code
        super().__init__(f"孚盟 API 请求失败（HTTP {status_code}）")


def _as_bool(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on", "enabled"}
    return bool(value)


def _clean_text(value: Any, *, maximum: int = 4096) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    if len(text) > maximum:
        return text[:maximum]
    return text


def _converted_value(row: Mapping[str, Any], *keys: str) -> str:
    converted = row.get("_convert")
    converted = converted if isinstance(converted, Mapping) else {}
    for key in keys:
        value = converted.get(key)
        if value not in (None, ""):
            return _clean_text(value)
        value = row.get(key)
        if value not in (None, ""):
            return _clean_text(value)
    return ""


def _first_value(row: Mapping[str, Any], *keys: str) -> str:
    for key in keys:
        value = row.get(key)
        if value not in (None, ""):
            return _clean_text(value)
    return ""


def _minimal_source(row: Mapping[str, Any], module_code: str) -> Dict[str, str]:
    """Keep only stable, non-secret source identifiers for persistence/debugging."""

    source = {"module_code": module_code}
    for output_key, candidates in (
        ("key_id", ("key_id", "keyId")),
        ("master_id", ("master_id", "masterId", "main_id")),
        ("bill_code", ("billCode", "bill_code", "spuCode")),
    ):
        value = _first_value(row, *candidates)
        if value:
            source[output_key] = value
    return source


def _validate_endpoint_url(url: str, expected_path: Optional[str] = None) -> str:
    text = str(url or "").strip()
    if not text or "\\" in text or any(char in text for char in "\r\n\t"):
        raise _FumamxError("孚盟 API 地址无效")
    try:
        parsed = urlsplit(text)
        port = parsed.port
    except (TypeError, ValueError) as exc:
        raise _FumamxError("孚盟 API 地址无效") from exc

    if parsed.scheme.lower() != "https":
        raise _FumamxError("孚盟 API 只允许 HTTPS")
    if parsed.username is not None or parsed.password is not None:
        raise _FumamxError("孚盟 API 地址不得包含用户信息")
    if not parsed.hostname or parsed.hostname.lower() != "opengw.fumamx.com":
        raise _FumamxError("孚盟 API 域名不在白名单")
    if parsed.netloc.endswith(":") or port not in (None, 443):
        raise _FumamxError("孚盟 API 端口不在白名单")
    if parsed.path not in _ALLOWED_PATHS:
        raise _FumamxError("孚盟 API 路径不在白名单")
    if expected_path is not None and parsed.path != expected_path:
        raise _FumamxError("孚盟 API 重定向改变了固定接口")
    if parsed.query or parsed.fragment:
        raise _FumamxError("孚盟 API 地址不得包含查询参数或片段")
    return text


def _parse_expiry(value: Any, now: float) -> float:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        number = float(value)
        if number > 10_000_000_000:
            number /= 1000.0
        if number > now:
            return number
        if number > 0:
            return now + number

    text = _clean_text(value, maximum=128)
    if not text:
        return 0.0
    if re.fullmatch(r"\d+(?:\.\d+)?", text):
        return _parse_expiry(float(text), now)
    iso_value = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        parsed = datetime.fromisoformat(iso_value)
        if parsed.tzinfo is None:
            return parsed.timestamp()
        return parsed.astimezone(timezone.utc).timestamp()
    except ValueError:
        pass
    for fmt in ("%Y/%m/%d %H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(text, fmt).timestamp()
        except ValueError:
            continue
    return 0.0


class FumamxClient:
    """Read-only Fumamx API client with an in-memory access-token cache."""

    def __init__(
        self,
        settings: Optional[Mapping[str, Any]] = None,
        *,
        app_secret: Optional[str] = None,
        session: Optional[requests.Session] = None,
        timeout: Tuple[float, float] = (8.0, 30.0),
        time_fn=time.time,
    ) -> None:
        self._session = session or requests.Session()
        self._timeout = timeout
        self._time = time_fn
        self._token_lock = threading.Lock()
        self._token = ""
        self._token_expiry = 0.0
        self._secret_override = app_secret
        self._loaded_secret: Optional[str] = None
        self.settings: Dict[str, Any] = {}
        self.reload_settings(settings or {}, app_secret=app_secret)

    def reload_settings(
        self,
        settings: Optional[Mapping[str, Any]],
        *,
        app_secret: Optional[str] = None,
    ) -> None:
        source = settings if isinstance(settings, Mapping) else {}
        # Deliberately ignore app_secret and all URL fields from config.
        self.settings = {
            "enabled": _as_bool(source.get("enabled")),
            "app_id": _clean_text(source.get("app_id"), maximum=256),
        }
        self._secret_override = app_secret
        self._loaded_secret = None
        self.clear_token_cache()

    def clear_token_cache(self) -> None:
        with self._token_lock:
            self._token = ""
            self._token_expiry = 0.0

    def _app_secret(self) -> str:
        if self._secret_override is not None:
            return self._secret_override if isinstance(self._secret_override, str) else ""
        if self._loaded_secret is None:
            self._loaded_secret = load_app_secret()
        return self._loaded_secret

    @property
    def enabled(self) -> bool:
        return bool(
            self.settings.get("enabled")
            and self.settings.get("app_id")
            and self._app_secret()
        )

    def _send_json(
        self,
        url: str,
        payload: Mapping[str, Any],
        *,
        access_token: str = "",
    ) -> Any:
        expected_path = urlsplit(_validate_endpoint_url(url)).path
        current_url = url
        headers = {"Content-Type": "application/json"}
        if access_token:
            headers["accessToken"] = access_token

        for redirect_count in range(_MAX_REDIRECTS + 1):
            current_url = _validate_endpoint_url(current_url, expected_path)
            # These allowlisted endpoints only obtain a token or read records.
            # Retry one quick transport failure, never a CRM write. A slow
            # timeout must not double the caller's existing wait budget.
            started = time.monotonic()
            for attempt in range(2):
                timeout = self._timeout if attempt == 0 else (min(self._timeout[0], 3.0), min(self._timeout[1], 8.0))
                try:
                    response = self._session.request(
                        "POST", current_url, json=dict(payload), headers=dict(headers),
                        timeout=timeout, allow_redirects=False,
                    )
                    break
                except requests.RequestException as exc:
                    # Do not log exception text, payloads, headers or tokens.
                    _LOG.warning('Fumamx transport failure path=%s type=%s attempt=%d',
                                 expected_path, type(exc).__name__, attempt + 1)
                    stage = '令牌获取' if expected_path == TOKEN_PATH else '客户资料读取'
                    if isinstance(exc, requests.exceptions.SSLError):
                        raise _FumamxError(f'孚盟{stage}失败：后台与孚盟的 HTTPS 证书校验失败，请联系管理员') from exc
                    if isinstance(exc, requests.exceptions.ProxyError):
                        raise _FumamxError(f'孚盟{stage}失败：后台代理连接异常，请联系管理员') from exc
                    transient = isinstance(exc, (requests.ConnectionError, requests.Timeout))
                    if attempt == 0 and transient and time.monotonic() - started < 10:
                        continue
                    reason = '连接超时' if isinstance(exc, requests.Timeout) else '连接中断'
                    raise _FumamxError(f'无法连接孚盟 API（{stage}，后台{reason}），请稍后重试；未采用不完整的客户资料') from exc

            status_code = int(getattr(response, "status_code", 0) or 0)
            response_headers = getattr(response, "headers", {}) or {}
            if status_code in _REDIRECT_CODES:
                location = response_headers.get("location") or response_headers.get("Location")
                try:
                    if not location:
                        raise _FumamxError("孚盟 API 返回了无目标重定向")
                    if redirect_count >= _MAX_REDIRECTS:
                        raise _FumamxError("孚盟 API 重定向次数过多")
                    current_url = _validate_endpoint_url(
                        urljoin(current_url, str(location).strip()),
                        expected_path,
                    )
                finally:
                    close = getattr(response, "close", None)
                    if callable(close):
                        close()
                continue

            try:
                if status_code < 200 or status_code >= 300:
                    raise _FumamxHttpError(status_code)
                try:
                    return response.json()
                except (TypeError, ValueError) as exc:
                    raise _FumamxError("孚盟 API 返回了无效 JSON") from exc
            finally:
                close = getattr(response, "close", None)
                if callable(close):
                    close()

        raise _FumamxError("孚盟 API 重定向次数过多")

    @staticmethod
    def _unwrap_response(response: Any) -> Any:
        if not isinstance(response, Mapping):
            raise _FumamxError("孚盟 API 返回格式无效")
        code = _clean_text(response.get("code"), maximum=64)
        if code and code != "0":
            raise _FumamxError(f"孚盟 API 返回业务错误（code={code}）")
        return response.get("data")

    def _acquire_token(self) -> str:
        app_id = _clean_text(self.settings.get("app_id"), maximum=256)
        secret = self._app_secret()
        if not self.settings.get("enabled") or not app_id or not secret:
            raise _FumamxError("孚盟 API 未启用或缺少 App ID/App Secret")

        response = self._send_json(
            TOKEN_URL,
            {"appId": app_id, "appSecret": secret},
        )
        data = self._unwrap_response(response)
        token_record: Any = data
        if isinstance(data, Sequence) and not isinstance(data, (str, bytes)):
            token_record = data[0] if data else None
        if not isinstance(token_record, Mapping):
            raise _FumamxError("孚盟 API 未返回 accessToken")
        token = token_record.get("accessToken")
        if not isinstance(token, str) or not token.strip():
            raise _FumamxError("孚盟 API 未返回 accessToken")

        now = float(self._time())
        expiry = _parse_expiry(
            token_record.get("expireTime")
            or token_record.get("expiresAt")
            or token_record.get("expiresIn"),
            now,
        )
        self._token_expiry = expiry if expiry > now else now + 3600.0
        return token.strip()

    def _get_token(self, *, force_refresh: bool = False, rejected_token: str = "") -> str:
        with self._token_lock:
            now = float(self._time())
            if (
                not force_refresh
                and self._token
                and self._token != rejected_token
                and now < self._token_expiry - 60.0
            ):
                return self._token
            token = self._acquire_token()
            self._token = token
            return token

    def test_connection(self) -> Tuple[bool, str]:
        """Force a token request without exposing the token in the result."""

        try:
            self._get_token(force_refresh=True)
            return True, "孚盟 API 连接成功"
        except _FumamxError as exc:
            return False, str(exc)

    @staticmethod
    def _validate_module(module_code: str) -> str:
        module = _clean_text(module_code, maximum=32)
        if module not in _DETAIL_STRUCTS:
            raise _FumamxError("孚盟模块不在只读白名单")
        return module

    def list_records(
        self,
        module_code: str,
        *,
        page_size: int = 200,
        parent_key_id: str = "",
        max_pages: int = _MAX_PAGES,
        respect_rights: bool = False,
    ) -> Tuple[Optional[List[Dict[str, Any]]], str]:
        """Read all rows for an allowlisted module using the generic list API."""
        try:
            module = self._validate_module(module_code)
            if module not in _LIST_MODULES:
                raise _FumamxError("该孚盟模块不允许列表读取")
        except _FumamxError as exc:
            return None, str(exc)
        return self._list_pages(module, page_size, max_pages, parent_key_id, respect_rights)

    def sales_order_headers(self):
        return self._list_pages(SALES_ORDER_MODULE, 500, _MAX_PAGES, "", True)

    def _list_pages(self, module, page_size, max_pages, parent_key_id, respect_rights):
        try:
            page_size = int(page_size)
            max_pages = int(max_pages)
            if page_size < 1 or page_size > _MAX_PAGE_SIZE:
                raise _FumamxError("分页大小必须在 1 到 500 之间")
            if max_pages < 1 or max_pages > _MAX_PAGES:
                raise _FumamxError("分页次数超出安全限制")

            parent_key = _clean_text(parent_key_id, maximum=128)
            if parent_key and module != CONTACT_MODULE:
                raise _FumamxError("只有联系人列表允许指定父级客户")
            if module == CONTACT_MODULE and not parent_key:
                raise _FumamxError("联系人列表需要客户主档 ID")
            parent_key_value: Any = parent_key
            if module == CONTACT_MODULE:
                try:
                    parent_key_value = int(parent_key)
                except (TypeError, ValueError) as exc:
                    raise _FumamxError("客户主档 ID 必须是整数") from exc

            token = self._get_token()
            offset = 0
            all_rows: List[Dict[str, Any]] = []
            seen_page_signatures = set()
            total_num: Optional[int] = None

            for _ in range(max_pages):
                payload: Dict[str, Any] = {
                    "moduleCode": module,
                    "page": {"from": offset, "size": page_size},
                }
                if respect_rights:
                    payload['withoutRight'] = False
                if parent_key:
                    payload["subBill"] = {
                        "keyId": parent_key_value,
                        "originModuleCode": CUSTOMER_MODULE,
                        "targetModuleCode": CONTACT_MODULE,
                    }
                data = self._unwrap_response(
                    self._send_json(LIST_URL, payload, access_token=token)
                )
                if module == SALES_ORDER_MODULE and not (
                    isinstance(data, list) or isinstance(data, Mapping) and isinstance(data.get("list"), list)
                ):
                    raise _FumamxError("孚盟销售订单列表返回格式无效")
                if isinstance(data, Mapping):
                    page_rows = data.get("list") or []
                    candidate_total = data.get("totalNum")
                    try:
                        total_num = int(candidate_total)
                    except (TypeError, ValueError):
                        pass
                elif isinstance(data, list):
                    page_rows = data
                else:
                    page_rows = []

                if not isinstance(page_rows, list):
                    raise _FumamxError("孚盟列表返回格式无效")
                rows = [dict(row) for row in page_rows if isinstance(row, Mapping)]
                if module == SALES_ORDER_MODULE and len(rows) != len(page_rows):
                    raise _FumamxError("孚盟销售订单列表含无效记录")
                if not rows:
                    if total_num is not None and len(all_rows) < total_num:
                        raise _FumamxError("孚盟分页提前结束，未返回完整数据")
                    break

                signature = tuple(
                    _first_value(row, "key_id", "keyId", "billCode", "spuCode")
                    or f"row:{index}:{len(row)}"
                    for index, row in enumerate(rows)
                )
                if signature in seen_page_signatures:
                    raise _FumamxError("孚盟分页重复，已停止读取")
                seen_page_signatures.add(signature)
                all_rows.extend(rows)

                if total_num is not None:
                    if len(all_rows) >= total_num:
                        break
                elif len(page_rows) < page_size:
                    break
                offset += len(page_rows)
            else:
                if total_num is None or len(all_rows) < total_num:
                    raise _FumamxError("孚盟分页数量超过安全限制")

            return all_rows, "ok"
        except (_FumamxError, TypeError, ValueError) as exc:
            return None, str(exc)

    def sales_order_structure(self, struct_id: int, *, bill_code="", master_key_id="") -> list[dict]:
        if struct_id not in (1, 2) or bool(bill_code) == bool(master_key_id):
            raise _FumamxError("销售订单明细参数无效")
        payload = {"moduleCode": SALES_ORDER_MODULE, "structId": struct_id, "withoutRight": False}
        if bill_code:
            payload["billCode"] = bill_code
        else:
            payload["masterKeyId"] = master_key_id
        token = self._get_token()
        try:
            response = self._send_json(OPEN_DETAIL_URL, payload, access_token=token)
        except _FumamxHttpError as error:
            if error.status_code != 401:
                raise
            # Another request may already have replaced the rejected token.
            token = self._get_token(rejected_token=token)
            response = self._send_json(OPEN_DETAIL_URL, payload, access_token=token)
        data = self._unwrap_response(response)
        return self._extract_detail_rows(data, struct_id)

    def detail(
        self,
        module_code: str,
        *,
        struct_id: int = 1,
        bill_code: str = "",
        master_key_id: str = "",
    ) -> Tuple[Optional[List[Dict[str, Any]]], str]:
        """Read one documented structure for an allowlisted Fumamx module."""

        try:
            module = self._validate_module(module_code)
            structure = int(struct_id)
            if structure not in _DETAIL_STRUCTS[module]:
                raise _FumamxError("该模块结构号不在只读白名单")
            bill = _clean_text(bill_code, maximum=256)
            master_key = _clean_text(master_key_id, maximum=128)
            if bool(bill) == bool(master_key):
                raise _FumamxError("billCode 和 masterKeyId 必须且只能提供一个")

            payload: Dict[str, Any] = {
                "moduleCode": module,
                "structId": structure,
            }
            if bill:
                payload["billCode"] = bill
            else:
                payload["masterKeyId"] = master_key

            path = _DETAIL_PATH_BY_MODULE[module]
            endpoint = FUMAMX_ORIGIN + path
            token = self._get_token()
            data = self._unwrap_response(
                self._send_json(endpoint, payload, access_token=token)
            )
            rows = self._extract_detail_rows(data, structure)
            return rows, "ok"
        except (_FumamxError, TypeError, ValueError) as exc:
            return None, str(exc)

    @staticmethod
    def _extract_detail_rows(data: Any, struct_id: int) -> List[Dict[str, Any]]:
        value = data
        if isinstance(data, Mapping):
            struct_key = f"struct_{struct_id}"
            if struct_key in data:
                value = data.get(struct_key)
            elif str(struct_id) in data:
                value = data.get(str(struct_id))
            elif "list" in data:
                value = data.get("list")
            else:
                value = data
        elif isinstance(data, list) and len(data) == 1 and isinstance(data[0], Mapping):
            holder = data[0]
            struct_key = f"struct_{struct_id}"
            if struct_key in holder:
                value = holder.get(struct_key)

        if value in (None, ""):
            return []
        if isinstance(value, Mapping):
            return [dict(value)]
        if isinstance(value, list):
            return [dict(row) for row in value if isinstance(row, Mapping)]
        raise _FumamxError("孚盟详情返回格式无效")

    @staticmethod
    def _deduplicate(
        records: Iterable[Dict[str, Any]], keys: Sequence[str]
    ) -> List[Dict[str, Any]]:
        result: List[Dict[str, Any]] = []
        seen = set()
        for record in records:
            identity = tuple(_clean_text(record.get(key)).casefold() for key in keys)
            if any(identity) and identity in seen:
                continue
            if any(identity):
                seen.add(identity)
            result.append(record)
        return result

    @staticmethod
    def _normalize_customer(row: Mapping[str, Any]) -> Dict[str, Any]:
        return {
            "company_name": _first_value(row, "custName", "customerName"),
            "short_name": _converted_value(row, "custShortName"),
            "short_code": _converted_value(row, "customstr2"),
            "bill_code": _first_value(row, "billCode", "custCode"),
            "customer_key_id": _first_value(row, "key_id", "keyId"),
            "address_detail": _first_value(row, "custAddr", "detailAddr"),
            "address_country": _converted_value(row, "countryId_1", "countryId", "countryid"),
            "address_province_city": " ".join(
                value
                for value in (
                    _converted_value(row, "provinceId_1", "provinceId"),
                    _converted_value(row, "cityId_1", "cityId"),
                )
                if value
            ),
            "attn": _first_value(row, "contName", "contact_name"),
            "tel": _first_value(row, "tel", "mobile"),
            "email": _first_value(row, "mailAddress", "mailaddress"),
            "whatsapp": _first_value(row, "whatsapp", "realWhatsapp", "realWp"),
            "region": _converted_value(row, "custAreas"),
            "owner": _converted_value(row, "ownerCtId"),
            "raw": _minimal_source(row, CUSTOMER_MODULE),
        }

    @staticmethod
    def _normalize_contact(row: Mapping[str, Any]) -> Dict[str, Any]:
        primary_display = _converted_value(row, "primaryContact").casefold()
        primary_value = row.get("primaryContact")
        return {
            "contact_name": _first_value(row, "contName", "contactName", "name"),
            "jobs": _first_value(row, "jobs", "jobTitle"),
            "mobile": _first_value(row, "mobile"),
            "tel": _first_value(row, "tel"),
            "email": _first_value(row, "mailAddress", "mailaddress", "email"),
            "whatsapp": _first_value(row, "whatsapp", "realWhatsapp", "realWp"),
            "is_primary": bool(primary_value is True or str(primary_value) == "1")
            or primary_display in {"yes", "true", "是"},
            "raw": _minimal_source(row, CONTACT_MODULE),
        }

    def list_customers(
        self, *, page_size: int = 200
    ) -> Tuple[Optional[List[Dict[str, Any]]], str]:
        rows, message = self.list_records(CUSTOMER_MODULE, page_size=page_size)
        if rows is None:
            return None, message
        normalized = [self._normalize_customer(row) for row in rows]
        normalized = [
            row for row in normalized if row.get("company_name") or row.get("bill_code")
        ]
        return self._deduplicate(normalized, ("bill_code", "customer_key_id")), "ok"

    def list_customer_contacts(
        self, customer_key_id: str, *, page_size: int = 100
    ) -> Tuple[Optional[List[Dict[str, Any]]], str]:
        rows, message = self.list_records(
            CONTACT_MODULE,
            page_size=page_size,
            parent_key_id=customer_key_id,
        )
        if rows is None:
            return None, message
        normalized = [self._normalize_contact(row) for row in rows]
        normalized = [row for row in normalized if row.get("contact_name")]
        return self._deduplicate(normalized, ("contact_name", "email", "mobile")), "ok"

    def get_customer_detail(
        self, bill_code: str = "", *, master_key_id: str = ""
    ) -> Tuple[Optional[Dict[str, Any]], str]:
        rows, message = self.detail(
            CUSTOMER_MODULE,
            struct_id=1,
            bill_code=bill_code,
            master_key_id=master_key_id,
        )
        if rows is None:
            return None, message
        if not rows:
            return None, "孚盟未返回客户详情"
        return self._normalize_customer(rows[0]), "ok"

    def get_customer_detail_by_key_id(
        self, customer_key_id: str
    ) -> Tuple[Optional[Dict[str, Any]], str]:
        return self.get_customer_detail(master_key_id=customer_key_id)

    def get_product_detail(
        self, bill_code: str
    ) -> Tuple[Optional[Dict[str, Any]], str]:
        """Read one product detail only to resolve its Fumamx image metadata."""

        rows, message = self.detail(
            PRODUCT_MODULE,
            struct_id=1,
            bill_code=bill_code,
        )
        if rows is None:
            return None, message
        if not rows:
            return None, "孚盟未返回商品详情"
        return dict(rows[0]), "ok"

    @staticmethod
    def _safe_image_filename(model: str) -> str:
        cleaned = re.sub(r"[^A-Za-z0-9_\-.]+", "_", str(model or "").strip())
        return cleaned or "unknown"

    @classmethod
    def _cached_product_image(cls, model: str, cache_dir: str = "") -> Optional[str]:
        directory = os.path.abspath(cache_dir or PRODUCT_IMAGES_DIR)
        filename = cls._safe_image_filename(model)
        for extension in _IMAGE_EXTENSIONS:
            path = os.path.join(directory, f"{filename}{extension}")
            if os.path.isfile(path):
                return path
        return None

    @staticmethod
    def _validate_image_url(url: str) -> str:
        text = str(url or "").strip()
        if not text or "\\" in text or any(char in text for char in "\r\n\t"):
            raise _FumamxError("孚盟图片地址无效")
        try:
            parsed = urlsplit(text)
            port = parsed.port
        except (TypeError, ValueError) as exc:
            raise _FumamxError("孚盟图片地址无效") from exc
        host = (parsed.hostname or "").lower().rstrip(".")
        if parsed.scheme.lower() != "https":
            raise _FumamxError("孚盟图片只允许 HTTPS")
        if parsed.username is not None or parsed.password is not None:
            raise _FumamxError("孚盟图片地址不得包含用户信息")
        if host not in _FUMAMX_IMAGE_HOSTS:
            raise _FumamxError("孚盟图片域名不在白名单")
        if parsed.netloc.endswith(":") or port not in (None, 443):
            raise _FumamxError("孚盟图片端口不在白名单")
        if parsed.fragment:
            raise _FumamxError("孚盟图片地址不得包含片段")
        return text

    @classmethod
    def _extract_image_sources(cls, value: Any) -> List[Tuple[str, str]]:
        """Extract signed image URLs from Fumamx's imagesId field."""

        parsed: Any = value
        if isinstance(value, str):
            text = value.strip()
            if not text:
                return []
            if text.lower().startswith("https://"):
                parsed = [{"url": text}]
            elif text.startswith(("[", "{")):
                try:
                    parsed = json.loads(text)
                except (TypeError, ValueError, json.JSONDecodeError):
                    return []
            else:
                return []
        items = parsed if isinstance(parsed, list) else [parsed]
        result: List[Tuple[str, str]] = []
        for item in items:
            if not isinstance(item, Mapping):
                continue
            url = _first_value(item, "url", "Url", "URL")
            if not url:
                continue
            name_hint = _first_value(item, "name", "fileName", "filename")
            try:
                result.append((cls._validate_image_url(url), name_hint))
            except _FumamxError:
                continue
        return result[:5]

    def _download_fumamx_image(
        self, model: str, url: str, *, name_hint: str = "", cache_dir: str = ""
    ) -> Optional[str]:
        current_url = self._validate_image_url(url)
        response = None
        temp_path = ""
        try:
            for _ in range(_MAX_REDIRECTS + 1):
                response = self._session.request(
                    "GET",
                    current_url,
                    timeout=self._timeout,
                    stream=True,
                    allow_redirects=False,
                )
                status_code = int(getattr(response, "status_code", 0) or 0)
                if status_code in _REDIRECT_CODES:
                    location = (getattr(response, "headers", {}) or {}).get("location")
                    if not location:
                        return None
                    current_url = self._validate_image_url(
                        urljoin(current_url, str(location).strip())
                    )
                    close = getattr(response, "close", None)
                    if callable(close):
                        close()
                    response = None
                    continue
                if status_code < 200 or status_code >= 300:
                    return None
                break
            else:
                return None

            headers = getattr(response, "headers", {}) or {}
            extension = ""
            content_type = str(headers.get("content-type") or "").lower()
            for marker, candidate in (
                ("png", ".png"), ("webp", ".webp"),
                ("jpeg", ".jpg"), ("jpg", ".jpg"),
                ("gif", ".gif"), ("bmp", ".bmp"),
            ):
                if marker in content_type:
                    extension = candidate
                    break
            if not extension and name_hint:
                extension = os.path.splitext(name_hint.lower())[1]
                if extension == ".jpeg":
                    extension = ".jpg"
            if extension not in _IMAGE_EXTENSIONS:
                extension = ".jpg"

            directory = os.path.abspath(cache_dir or PRODUCT_IMAGES_DIR)
            os.makedirs(directory, exist_ok=True)
            target = os.path.join(directory, f"{self._safe_image_filename(model)}{extension}")
            temp_path = target + f".{threading.get_ident()}.tmp"
            total = 0
            with open(temp_path, "wb") as handle:
                iterator = getattr(response, "iter_content", None)
                chunks = iterator(chunk_size=8192) if callable(iterator) else [getattr(response, "content", b"")]
                for chunk in chunks:
                    if not chunk:
                        continue
                    total += len(chunk)
                    if total > _MAX_IMAGE_BYTES:
                        return None
                    handle.write(chunk)
            os.replace(temp_path, target)
            return target
        except (OSError, requests.RequestException, _FumamxError):
            return None
        finally:
            close = getattr(response, "close", None)
            if callable(close):
                close()
            if temp_path:
                try:
                    os.remove(temp_path)
                except FileNotFoundError:
                    pass

    def fetch_product_image(
        self,
        model: str,
        bill_code: str,
        *,
        cache_dir: str = "",
        force_refresh: bool = False,
    ) -> Tuple[Optional[str], str]:
        """Resolve and cache a product image from Fumamx by billCode."""

        if not self.enabled:
            return None, "孚盟 API 未启用或缺少 App ID/App Secret"
        model = _clean_text(model, maximum=256)
        bill_code = _clean_text(bill_code, maximum=256)
        if not model or not bill_code:
            return None, "型号或 billCode 为空"
        if not force_refresh:
            cached = self._cached_product_image(model, cache_dir)
            if cached:
                return cached, "命中本地孚盟图片缓存"
        detail, message = self.get_product_detail(bill_code)
        if not detail:
            return None, message
        images_id = detail.get("imagesId") or detail.get("images_id")
        sources = self._extract_image_sources(images_id)
        if not sources:
            return None, "孚盟商品详情中没有可下载图片"
        for url, name_hint in sources:
            local_path = self._download_fumamx_image(
                model, url, name_hint=name_hint, cache_dir=cache_dir
            )
            if local_path:
                return local_path, "已从孚盟获取图片"
        return None, "孚盟图片下载失败"

FumamxReadOnlyClient = FumamxClient

if os.environ.get('KULONTOOL_CONTROLLED_ROLE') == 'client':
    from controlled.fumamx_client import RemoteFumamx
    FumamxClient = FumamxReadOnlyClient = RemoteFumamx


__all__ = [
    "FumamxClient",
    "FumamxReadOnlyClient",
    "CUSTOMER_MODULE",
    "CONTACT_MODULE",
    "PRODUCT_MODULE",
    "TOKEN_URL",
    "LIST_URL",
    "OPEN_DETAIL_URL",
]
