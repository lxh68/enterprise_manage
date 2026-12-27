# -*- coding: utf-8 -*-
"""Local authentication for the delivery edition.

The initial account deliberately has no password.  The login UI must ask the
operator to choose one before authentication is possible.  Passwords are only
persisted as salted PBKDF2 hashes.
"""
import os
import re
import json
import hashlib
import secrets
import base64
import uuid
from copy import deepcopy
from utils.json_storage import file_lock
from utils.app_logger import get_logger
from typing import Optional, Tuple

from config import DATA_DIR
from core.permissions import (
    DELIVERY_CORE_PERMISSIONS,
    get_all_permission_keys,
)

# 数据文件路径
USERS_FILE = os.path.join(DATA_DIR, "users.json")        # 员工登录账号
OPERATORS_FILE = os.path.join(DATA_DIR, "operators.json")  # 业务员身份（对外，不可登录）

# 密码哈希参数
HASH_ALGORITHM = "sha256"
HASH_ITERATIONS = 100_000
SALT_BYTES = 16

# 角色
ROLE_ADMIN = "admin"
ROLE_SALESPERSON = "salesperson"  # 兼容旧值，语义="非管理员员工"

# Kept as exported compatibility constants for older UI imports.  A fresh
# installation still starts with this one account; administrators may create
# additional local accounts after the first login.
ADMIN_USERNAME = "Admin"
# Default business identities. These are the people shown on quotations/PI
# documents; they are not login accounts and never receive passwords.
DEFAULT_OPERATORS = (
    {"username": "allen", "display_name": "Allen", "gender": "M", "region": "", "phone": "+86 13567100060", "email": "Allen@kulon.com"},
    {"username": "brown", "display_name": "Brown", "gender": "M", "region": "亚洲区", "phone": "+86 18157181715", "email": "Brown@kulon.com"},
    {"username": "anthony", "display_name": "Anthony", "gender": "M", "region": "", "phone": "+86 15356643798", "email": "Anthony@kulon.com"},
    {"username": "beatty", "display_name": "Beatty", "gender": "F", "region": "亚洲区", "phone": "+86 18157181719", "email": "Beatty@kulon.com"},
    {"username": "amanda", "display_name": "Amanda", "gender": "F", "region": "北美区", "phone": "+86 18157181752", "email": "Amanda@kulon.com"},
    {"username": "andrew", "display_name": "Andrew", "gender": "M", "region": "北美区", "phone": "+86 18157181769", "email": "Andrew@kulon.com"},
    {"username": "carla", "display_name": "Carla", "gender": "F", "region": "中非区", "phone": "+86 18157181731", "email": "Carla@kulon.com"},
    {"username": "charles", "display_name": "Charles", "gender": "M", "region": "中非区", "phone": "+86 18157181761", "email": "Charles@kulon.com"},
    {"username": "chloe", "display_name": "Chloe", "gender": "F", "region": "东澳区", "phone": "+86 18157181732", "email": "Chloe@kulon.com"},
    {"username": "rick", "display_name": "Rick", "gender": "M", "region": "东澳区", "phone": "+86 18157181783", "email": "Rick@kulon.com"},
    {"username": "monica", "display_name": "Monica", "gender": "F", "region": "欧洲区", "phone": "+86 18157181759", "email": "Monica@kulon.com"},
    {"username": "eric", "display_name": "Eric", "gender": "M", "region": "欧洲区", "phone": "+86 18157181751", "email": "Eric@kulon.com"},
    {"username": "alice", "display_name": "Alice", "gender": "F", "region": "南美洲", "phone": "+86 18157181781", "email": "Alice@kulon.com"},
    {"username": "helen", "display_name": "Helen", "gender": "M", "region": "南美洲", "phone": "+86 18157196682", "email": "Helen@kulon.com"},
)
_DEFAULT_OPERATOR_NAMES = frozenset(item["username"].casefold() for item in DEFAULT_OPERATORS)
DEFAULT_USERS = ({
    "username": ADMIN_USERNAME,
    "display_name": ADMIN_USERNAME,
    "role": ROLE_ADMIN,
    "region": "",
},)

_LOCAL_USERS_SCHEMA_VERSION = 2

# 本地账号只持久化登录、角色和区域隔离所需字段。旧版本附加的未知字段会在
# 启动迁移或下一次保存时自动丢弃。
_LOCAL_ACCOUNT_FIELDS = frozenset({
    "username",
    "account_id",
    "feishu_account",
    "display_name",
    "password_hash",
    "must_change_password",
    "enabled",
    "role",
    "region",
    "permissions",
    "assigned_operators",
    "phone",
    "email",
})
_LOCAL_DISABLED_PERMISSION_KEYS = frozenset({
    "tab.customs",
    "tab.doc_center",
    "doc.view_all",
    "doc.view_quote",
    "doc.view_pi",
    "doc.view_cipl",
    "doc.view_freight",
    "doc.view_customs",
    "customs.generate",
    "settings.dropdown_options",
    "settings.customs_defaults",
    "settings.theme",
})
_LOCAL_PERMISSION_KEYS = (
    (frozenset(get_all_permission_keys()) - _LOCAL_DISABLED_PERMISSION_KEYS)
    | DELIVERY_CORE_PERMISSIONS
    | {"*"}
)


def _normalize_local_user(user: dict) -> bool:
    """Restrict an account to the local delivery schema and valid permissions."""
    if not isinstance(user, dict):
        return False
    changed = False
    for field in tuple(user):
        if field not in _LOCAL_ACCOUNT_FIELDS:
            user.pop(field)
            changed = True
    permissions = user.get("permissions")
    if isinstance(permissions, list):
        filtered = list(dict.fromkeys(
            item for item in permissions
            if isinstance(item, str) and item in _LOCAL_PERMISSION_KEYS
        ))
        if filtered != permissions:
            user["permissions"] = filtered
            changed = True
    return changed


# ---------- 密码哈希 ----------
def hash_password(password: str) -> str:
    """
    生成密码哈希字符串，格式：
      pbkdf2:sha256:<iterations>:<base64_salt>:<base64_hash>
    """
    if not password:
        raise ValueError("密码不能为空")
    salt = secrets.token_bytes(SALT_BYTES)
    dk = hashlib.pbkdf2_hmac(
        HASH_ALGORITHM,
        password.encode("utf-8"),
        salt,
        HASH_ITERATIONS,
    )
    return "pbkdf2:{}:{}:{}:{}".format(
        HASH_ALGORITHM,
        HASH_ITERATIONS,
        base64.b64encode(salt).decode("ascii"),
        base64.b64encode(dk).decode("ascii"),
    )


def verify_password(password: str, stored_hash: str) -> bool:
    """比对密码与存储哈希"""
    if not password or not stored_hash:
        return False
    try:
        parts = stored_hash.split(":")
        if len(parts) != 5 or parts[0] != "pbkdf2":
            return False
        algorithm = parts[1]
        iterations = int(parts[2])
        salt = base64.b64decode(parts[3])
        expected = base64.b64decode(parts[4])
        actual = hashlib.pbkdf2_hmac(
            algorithm, password.encode("utf-8"), salt, iterations
        )
        return secrets.compare_digest(actual, expected)
    except Exception:
        return False


# ---------- JSON 通用读写 ----------
def _load_json_raw(path: str, root_key: str) -> dict:
    """读取 JSON 文件，缺失/损坏时返回空结构"""
    if not os.path.exists(path):
        return {root_key: []}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return {root_key: []}
        if root_key not in data or not isinstance(data[root_key], list):
            data[root_key] = []
        return data
    except Exception:
        return {root_key: []}


def _save_json_raw(path: str, data: dict) -> bool:
    """保存 JSON 文件"""
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        return True
    except Exception:
        return False


def _save_json_atomic(path: str, data: dict) -> bool:
    """Caller holds the account lock. Stage, flush, replace and verify bytes."""
    temporary_path = None
    descriptor = None
    try:
        directory = os.path.dirname(os.path.abspath(path))
        os.makedirs(directory, exist_ok=True)
        payload = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8")
        candidate = os.path.join(directory, f".{os.path.basename(path)}.{uuid.uuid4().hex}.tmp")
        descriptor = os.open(candidate, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
        temporary_path = candidate
        with os.fdopen(descriptor, "wb") as output:
            descriptor = None
            output.write(payload)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary_path, path)
        temporary_path = None
        with open(path, "rb") as check:
            if check.read() != payload:
                raise OSError("Account commit not confirmed")
        return True
    except (OSError, ValueError, TypeError) as exc:
        _account_log.warning("Account storage write rejected: %s winerror=%s", type(exc).__name__, getattr(exc, "winerror", None))
        return False
    finally:
        if descriptor is not None:
            os.close(descriptor)
        if temporary_path is not None:
            try:
                os.unlink(temporary_path)
            except OSError:
                pass


_account_log = get_logger("auth")
ACCOUNT_STORE_WARNING = "账号数据不可用或格式异常，已停止登录/初始化。请先备份并由管理员检查共享盘、权限和账号格式；不要删除账号文件或重新设置 Admin。"


class AccountStoreError(ValueError):
    """Invalid account state must never be reinterpreted as a first install."""


class _AccountDocument(dict):
    pass


class _AccountUsers(list):
    pass


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise AccountStoreError("Duplicate JSON field")
        result[key] = value
    return result


def _decode_account_json(raw):
    def reject_constant(value):
        raise AccountStoreError("Nonfinite JSON constant")
    return json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object, parse_constant=reject_constant)


def _valid_account_hash(value):
    if not isinstance(value, str):
        return False
    try:
        parts = value.split(":")
        return (len(parts) == 5 and parts[:2] == ["pbkdf2", HASH_ALGORITHM]
                and 0 < int(parts[2]) <= 2147483647
                and bool(base64.b64decode(parts[3], validate=True))
                and len(base64.b64decode(parts[4], validate=True)) == hashlib.new(HASH_ALGORITHM).digest_size)
    except (ValueError, TypeError):
        return False


def _validate_account_document(data):
    if not isinstance(data, dict) or type(data.get("schema_version")) is not int or data["schema_version"] != _LOCAL_USERS_SCHEMA_VERSION:
        raise AccountStoreError("Unsupported account schema")
    users = data.get("users")
    if not isinstance(users, list) or not users:
        raise AccountStoreError("Invalid account list")
    seen, account_ids, admins = set(), set(), []
    for user in users:
        if not isinstance(user, dict):
            raise AccountStoreError("Invalid account row")
        name = user.get("username")
        if not isinstance(name, str) or not name or name != name.strip() or len(name) > 64 or any(c.isspace() for c in name):
            raise AccountStoreError("Invalid account identity")
        key = name.casefold()
        if key in seen:
            raise AccountStoreError("Duplicate account identity")
        seen.add(key)
        if 'account_id' in user:
            account_id = user['account_id']
            if not isinstance(account_id, str) or not re.fullmatch(r'[0-9a-f]{32}', account_id) or account_id in account_ids:
                raise AccountStoreError('Invalid account identifier')
            account_ids.add(account_id)
        if type(user.get("enabled")) is not bool or user.get("role") not in {ROLE_ADMIN, ROLE_SALESPERSON}:
            raise AccountStoreError("Invalid account authority")
        for field in ("permissions", "assigned_operators"):
            if field in user and (not isinstance(user[field], list) or not all(isinstance(item, str) for item in user[field])):
                raise AccountStoreError("Invalid account permissions")
        if "must_change_password" in user and type(user["must_change_password"]) is not bool:
            raise AccountStoreError("Invalid password state")
        stored = user.get("password_hash")
        if key == ADMIN_USERNAME.casefold():
            admins.append(user)
            if user["role"] != ROLE_ADMIN or user["enabled"] is not True:
                raise AccountStoreError("Invalid Admin authority")
            if stored != "" and not _valid_account_hash(stored):
                raise AccountStoreError("Invalid Admin password hash")
        elif not _valid_account_hash(stored):
            raise AccountStoreError("Invalid employee password hash")
    if len(admins) != 1:
        raise AccountStoreError("Exactly one Admin is required")
    if admins[0]["password_hash"] == "" and (len(users) != 1 or admins[0].get("must_change_password") is not True):
        raise AccountStoreError("Invalid uninitialized account state")


def _state_file():
    return os.fspath(USERS_FILE) + ".state"


def _read_account_state():
    try:
        with open(_state_file(), "rb") as stream:
            state = _decode_account_json(stream.read())
    except FileNotFoundError:
        return None
    if not isinstance(state, dict) or type(state.get("initialized")) is not bool:
        raise AccountStoreError("Invalid account lifecycle marker")
    return state["initialized"]


def _load_users_raw() -> dict:
    with open(USERS_FILE, "rb") as stream:
        raw = stream.read()
    data = _decode_account_json(raw)
    _validate_account_document(data)
    document = _AccountDocument(data)
    document.revision = hashlib.sha256(raw).hexdigest()
    document.source = os.path.normcase(os.path.abspath(USERS_FILE))
    return document


def _account_phase(data):
    admin = next(u for u in data["users"] if u["username"].casefold() == ADMIN_USERNAME.casefold())
    marker = _read_account_state()
    if admin["password_hash"]:
        if marker is False:
            raise AccountStoreError("Configured password has inconsistent setup state")
        return "ready"
    if marker is False:
        return "pending"
    raise AccountStoreError("Existing accounts cannot reopen first-time setup")


def _save_users_raw(data: dict) -> bool:
    try:
        with file_lock(USERS_FILE):
            current = _load_users_raw()
            if _account_phase(current) != "ready":
                return False
            if (getattr(data, "source", None) != current.source or getattr(data, "revision", None) != current.revision):
                return False
            _validate_account_document(data)
            if any(u["username"].casefold() == ADMIN_USERNAME.casefold() and not u["password_hash"] for u in data["users"]):
                return False
            if _read_account_state() is not True and not _save_json_atomic(_state_file(), {"initialized": True}):
                return False
            return _save_json_atomic(USERS_FILE, data)
    except (OSError, ValueError, TypeError):
        return False


# ---------- operators.json ----------
def _load_operators_raw() -> dict:
    return _load_json_raw(OPERATORS_FILE, "operators")


def _save_operators_raw(data: dict) -> bool:
    return _save_json_raw(OPERATORS_FILE, data)


def load_operators() -> list:
    """Return local business identities, never login accounts."""
    raw = _load_operators_raw().get("operators", [])
    result = [dict(item) for item in raw if isinstance(item, dict)]
    return result or [dict(item) for item in DEFAULT_OPERATORS]


def save_operators(operators: list) -> bool:
    """Persist local business identities independently of ``users.json``."""
    if not isinstance(operators, list):
        return False
    normalized = []
    seen = set()
    for item in operators:
        if not isinstance(item, dict):
            continue
        username = str(item.get("username") or "").strip()
        if not username or username.casefold() in seen:
            continue
        seen.add(username.casefold())
        gender = str(item.get("gender") or "M").upper()
        normalized.append({
            "username": username,
            "display_name": str(item.get("display_name") or username).strip() or username,
            "gender": gender if gender in {"M", "F"} else "M",
            "region": str(item.get("region") or "").strip(),
            "phone": str(item.get("phone") or "").strip(),
            "email": str(item.get("email") or "").strip(),
        })
    return _save_operators_raw({"operators": normalized})


def _ensure_default_operators() -> bool:
    """Seed the 14 business identities without creating any login accounts."""
    existing = load_operators()
    by_name = {str(item.get("username") or "").casefold(): item for item in existing}
    merged = []
    for default in DEFAULT_OPERATORS:
        merged.append(dict(by_name.get(default["username"].casefold(), default)))
    for item in existing:
        username = str(item.get("username") or "").casefold()
        if username and username not in _DEFAULT_OPERATOR_NAMES:
            merged.append(item)
    current = _load_operators_raw().get("operators", [])
    if current == merged:
        return True
    return save_operators(merged)


def get_operator_usernames_for_region(region: str, operators: list = None) -> list:
    """按区域返回业务员身份用户名，保留调用方数据中的顺序。"""
    region = (region or "").strip()
    source = operators if operators is not None else load_operators()
    result = []
    seen = set()
    for operator in source:
        if not isinstance(operator, dict):
            continue
        username = (operator.get("username") or "").strip()
        if not username or username.lower() in seen:
            continue
        if (operator.get("region") or "").strip() != region:
            continue
        result.append(username)
        seen.add(username.lower())
    return result


def _user_enabled_value(user: dict) -> bool:
    value = user.get("enabled", True)
    if type(value) is not bool:
        raise ValueError("enabled 必须是布尔值")
    return value


def get_operator_title(operator: dict) -> str:
    """根据业务员性别返回称谓前缀：Mr. 或 Ms."""
    if not isinstance(operator, dict):
        return "Mr."
    return "Ms." if (operator.get("gender") or "M").upper() == "F" else "Mr."


def _canonical_local_user(source: dict = None, *, force_admin: bool = False) -> dict:
    """Build the account schema accepted by this delivery edition."""
    source = dict(source) if isinstance(source, dict) else {}
    username = str(source.get("username") or "").strip()
    if force_admin or username.casefold() == ADMIN_USERNAME.casefold():
        username = ADMIN_USERNAME
        role = ROLE_ADMIN
    else:
        role = str(source.get("role") or ROLE_SALESPERSON).strip().casefold()
        if role not in {ROLE_ADMIN, ROLE_SALESPERSON}:
            role = ROLE_SALESPERSON
    password_hash = source.get("password_hash", "")
    if not isinstance(password_hash, str):
        password_hash = ""
    permissions = source.get("permissions")
    if role == ROLE_ADMIN:
        permissions = ["*"]
    else:
        permissions = [
            item for item in (permissions if isinstance(permissions, list) else [])
            if isinstance(item, str) and item in _LOCAL_PERMISSION_KEYS and item != "*"
        ]
        if not permissions:
            permissions = sorted(DELIVERY_CORE_PERMISSIONS)
    result = {
        "username": username,
        "display_name": str(source.get("display_name") or username).strip() or username,
        "password_hash": password_hash,
        "must_change_password": bool(
            source.get("must_change_password", not bool(password_hash))
        ),
        "enabled": source.get("enabled", True) is not False,
        "role": role,
        "region": str(source.get("region") or "").strip(),
        "permissions": list(dict.fromkeys(permissions)),
        "assigned_operators": list(source.get("assigned_operators") or [])
        if isinstance(source.get("assigned_operators"), list) else [],
    }
    account_id = source.get("account_id")
    if isinstance(account_id, str) and re.fullmatch(r"[0-9a-f]{32}", account_id):
        result["account_id"] = account_id
    if isinstance(source.get("feishu_account"), str):
        result["feishu_account"] = source["feishu_account"]
    return result


def _canonical_admin(source: dict = None) -> dict:
    return _canonical_local_user(source, force_admin=True)


def ensure_default_admins() -> bool:
    """Accept valid schema2 unchanged; create only in a genuinely empty directory."""
    created = False
    try:
        with file_lock(USERS_FILE):
            try:
                data = _load_users_raw()
            except FileNotFoundError:
                if _read_account_state() is not None:
                    raise AccountStoreError("Account file missing after bootstrap")
                directory = os.path.dirname(os.path.abspath(USERS_FILE))
                lock_name = "." + os.path.basename(USERS_FILE) + ".lock"
                if any(name != lock_name for name in os.listdir(directory)):
                    raise AccountStoreError("Nonempty directory is not a first install")
                if not _save_json_atomic(_state_file(), {"initialized": False}):
                    return False
                data = {"schema_version": _LOCAL_USERS_SCHEMA_VERSION, "users": [_canonical_admin()]}
                if not _save_json_atomic(USERS_FILE, data):
                    return False
                created = True
            phase = _account_phase(data)
            if phase == "ready" and _read_account_state() is not True:
                if not _save_json_atomic(_state_file(), {"initialized": True}):
                    return False
        return _ensure_default_operators() if created else True
    except (OSError, ValueError, TypeError) as exc:
        _account_log.warning("Account bootstrap refused: %s", type(exc).__name__)
        return False


def load_users() -> list:
    """Fail closed. Preserve the source revision and unknown compatibility fields."""
    try:
        document = _load_users_raw()
        _account_phase(document)
        rows = []
        for source in document["users"]:
            canonical = _canonical_admin(source) if source["username"].casefold() == ADMIN_USERNAME.casefold() else _canonical_local_user(source)
            rows.append({**source, **canonical})
        rows.sort(key=lambda user: user["username"] != ADMIN_USERNAME)
        result = _AccountUsers(rows)
        result.document = document
        return result
    except (OSError, ValueError, TypeError):
        return []


def get_user_by_username(username: str) -> Tuple[Optional[dict], str]:
    username = (username or "").strip()
    if not username:
        return None, "请输入用户名"
    for u in load_users():
        if not isinstance(u, dict):
            continue
        if (u.get("username") or "").strip().lower() == username.lower():
            return u, "ok"
    return None, f"用户 {username} 不存在"


def save_users(users: list) -> bool:
    """Commit a list loaded from this store, rejecting corrupt/stale current data."""
    if not isinstance(users, _AccountUsers) or not users:
        return False
    try:
        _validate_account_document({**users.document, "users": users})
    except (ValueError, TypeError):
        return False
    normalized, seen, admin = [], set(), None
    for source in users:
        if not isinstance(source, dict):
            return False
        username = str(source.get("username") or "").strip()
        if not username or username.casefold() in seen:
            return False
        seen.add(username.casefold())
        canonical = _canonical_admin(source) if username.casefold() == ADMIN_USERNAME.casefold() else _canonical_local_user(source)
        record = {**source, **canonical}
        if canonical["username"] == ADMIN_USERNAME:
            admin = record
        else:
            normalized.append(record)
    if admin is None:
        return False
    document = deepcopy(users.document)
    document["users"] = [admin, *normalized]
    return _save_users_raw(document)


def admin_setup_status() -> str:
    """Three states: ready, proven pending bootstrap, or error (never setup)."""
    try:
        with file_lock(USERS_FILE):
            return _account_phase(_load_users_raw())
    except (OSError, ValueError, TypeError):
        return "error"


def admin_password_is_initialized() -> bool:
    return admin_setup_status() == "ready"


def initialize_admin_password(new_password: str) -> Tuple[bool, str]:
    """Check and set first password in the same cross-process critical section."""
    if not new_password or len(new_password) < 6:
        return False, "密码长度至少 6 位"
    try:
        with file_lock(USERS_FILE):
            document = _load_users_raw()
            if _account_phase(document) != "pending":
                return False, "Admin 密码已经设置"
            admin = next(u for u in document["users"] if u["username"].casefold() == ADMIN_USERNAME.casefold())
            admin["password_hash"] = hash_password(new_password)
            admin["must_change_password"] = False
            # Seal setup first. A later account-write failure must require recovery,
            # rather than make an uncertain first-password commit retryable.
            if not _save_json_atomic(_state_file(), {"initialized": True}):
                return False, "初始化状态保存未确认，请退出并由管理员检查"
            if not _save_json_atomic(USERS_FILE, document):
                return False, "保存结果未确认，请停止重复初始化并联系管理员"
            return True, "ok"
    except (OSError, ValueError, TypeError):
        return False, ACCOUNT_STORE_WARNING


# ---------- 登录验证 ----------
def authenticate(username: str, password: str) -> Tuple[Optional[dict], str]:
    """
    用户名密码验证。
    返回 (user_dict, message)；失败时 user_dict 为 None。
    """
    username = (username or "").strip()
    if not username:
        return None, "请输入用户名"
    if not password:
        return None, "请输入密码"
    users = load_users()
    if not users:
        return None, ACCOUNT_STORE_WARNING
    for u in users:
        if not isinstance(u, dict):
            continue
        if (u.get("username") or "").strip().casefold() == username.casefold():
            if u.get("enabled", True) is not True:
                return None, "账号已停用"
            if not u.get("password_hash"):
                return None, "请先设置 Admin 密码" if (u.get("username") or "").casefold() == ADMIN_USERNAME.casefold() else "该账号尚未设置密码"
            if verify_password(password, u.get("password_hash", "")):
                return u, "ok"
            return None, "密码错误"
    return None, f"用户 {username} 不存在"


# ---------- 密码管理 ----------
def _change_password_local_only(username: str, new_password: str) -> Tuple[bool, str]:
    """修改指定用户的密码（不验证旧密码，由调用方负责验证）"""
    if not new_password or len(new_password) < 6:
        return False, "新密码长度至少 6 位"
    users = load_users()
    for u in users:
        if (u.get("username") or "").strip().casefold() == str(username or "").strip().casefold():
            u["password_hash"] = hash_password(new_password)
            u["must_change_password"] = False
            if save_users(users):
                return True, "ok"
            return False, "保存失败"
    return False, f"用户 {username} 不存在"


def _change_own_password_local_only(username: str, old_password: str, new_password: str) -> Tuple[bool, str]:
    """Validate and update the same snapshot; concurrent resets invalidate it."""
    if not new_password or len(new_password) < 6:
        return False, "新密码长度至少 6 位"
    users = load_users()
    for user in users:
        if user["username"].casefold() != str(username or "").strip().casefold():
            continue
        if user.get("enabled") is not True:
            return False, "账号已停用"
        if not old_password or not verify_password(old_password, user["password_hash"]):
            return False, "旧密码错误"
        user["password_hash"] = hash_password(new_password)
        user["must_change_password"] = False
        if save_users(users):
            return True, "ok"
        return False, "账号已变更或保存失败，请重新登录后重试"
    return False, "账号不可用"


# ---------- 用户管理（管理员用） ----------
def change_password(
    username: str,
    new_password: str,
    must_change_password: bool = False,
) -> Tuple[bool, str]:
    """Reset a local account password (administrator-only UI operation)."""
    if not new_password or len(new_password) < 6:
        return False, "新密码长度至少 6 位"
    users = load_users()
    for u in users:
        if (u.get("username") or "").strip().casefold() == str(username or "").strip().casefold():
            u["password_hash"] = hash_password(new_password)
            u["must_change_password"] = must_change_password
            if save_users(users):
                return True, "ok"
            return False, "保存失败"
    return False, f"用户 {username} 不存在"


def change_own_password(username: str, old_password: str, new_password: str) -> Tuple[bool, str]:
    """修改当前本地账号的密码。"""
    if not new_password or len(new_password) < 6:
        return False, "新密码长度至少 6 位"

    return _change_own_password_local_only(username, old_password, new_password)


def _normalize_feishu_account(value):
    if not isinstance(value, str):
        raise ValueError("飞书账号格式无效")
    value = value.strip().lower()
    if re.fullmatch(r"\+861[3-9][0-9]{9}", value):
        value = value[3:]
    if value and (len(value) > 254 or not re.fullmatch(r"1[3-9][0-9]{9}|\+(?!86)[1-9][0-9]{6,14}|ou_[a-z0-9]+|[^\s@]+@[^\s@]+\.[^\s@]+", value)):
        raise ValueError("请输入飞书绑定的手机号、工作邮箱或应用 Open ID")
    return value


def _employee_feishu_account(value, users, username):
    value = _normalize_feishu_account(value)
    if value and any(user["username"].casefold() != username.casefold() and user.get("feishu_account") == value for user in users):
        raise ValueError("该飞书账号已绑定其他员工")
    return value


def add_user(username: str, display_name: str, role: str,
             password: str, permissions: list,
             region: str = "", assigned_operators: list = None, *, feishu_account: str = None) -> Tuple[bool, str]:
    """Create a local employee/admin account from the administrator UI."""
    username = str(username or "").strip()
    display_name = str(display_name or username).strip() or username
    role = str(role or ROLE_SALESPERSON).strip().casefold()
    if not username:
        return False, "用户名不能为空"
    if username.casefold() == ADMIN_USERNAME.casefold():
        return False, "Admin 账号只能在首次启动时创建"
    if any(char.isspace() for char in username) or len(username) > 64:
        return False, "用户名不能包含空格且长度不能超过 64 位"
    if role not in {ROLE_ADMIN, ROLE_SALESPERSON}:
        return False, "账号类型无效"
    if not password or len(password) < 6:
        return False, "密码长度至少 6 位"
    users = load_users()
    if not users:
        if not ensure_default_admins():
            return False, "初始化 Admin 账号失败"
        users = load_users()
    if any((item.get("username") or "").casefold() == username.casefold() for item in users):
        return False, "用户名已存在"
    try:
        if feishu_account is not None:
            feishu_account = _employee_feishu_account(feishu_account, users, username)
    except ValueError as error:
        return False, str(error)
    users.append(_canonical_local_user({
        "username": username,
        "account_id": uuid.uuid4().hex,
        "display_name": display_name,
        "role": role,
        "password_hash": hash_password(password),
        "must_change_password": False,
        "enabled": True,
        "region": region,
        "permissions": permissions,
        "assigned_operators": assigned_operators or [],
        "feishu_account": feishu_account,
    }))
    return (True, "ok") if save_users(users) else (False, "保存失败")


def delete_user(username: str) -> Tuple[bool, str]:
    """Delete a non-Admin local account."""
    username = str(username or "").strip()
    if username.casefold() == ADMIN_USERNAME.casefold():
        return False, "Admin 账号不能删除"
    users = load_users()
    remaining = [u for u in users if (u.get("username") or "").casefold() != username.casefold()]
    if len(remaining) == len(users):
        return False, f"用户 {username} 不存在"
    users[:] = remaining
    return (True, "ok") if save_users(users) else (False, "保存失败")


def update_user_enabled(username: str, enabled: bool) -> Tuple[bool, str]:
    """启用或停用本地员工账号。"""
    if type(enabled) is not bool:
        return False, "enabled 必须是布尔值"
    if str(username or "").strip().casefold() == ADMIN_USERNAME.casefold() and not enabled:
        return False, "Admin 账号不能停用"
    users = load_users()
    for user in users:
        if (user.get("username") or "").strip().casefold() != str(username or "").strip().casefold():
            continue
        if user.get("enabled", True) is enabled:
            return True, "ok"
        user["enabled"] = enabled
        return (True, "ok") if save_users(users) else (False, "保存失败")
    return False, f"用户 {username} 不存在"


def update_user_permissions(username: str, permissions: list) -> Tuple[bool, str]:
    """Update the explicit permission list for a local account."""
    users = load_users()
    for u in users:
        if (u.get("username") or "").strip().casefold() == str(username or "").strip().casefold():
            if u.get("role") == ROLE_ADMIN:
                u["permissions"] = ["*"]
            else:
                u["permissions"] = list(dict.fromkeys(
                    item for item in (permissions or [])
                    if isinstance(item, str) and item in _LOCAL_PERMISSION_KEYS and item != "*"
                ))
            if save_users(users):
                return True, "ok"
            return False, "保存失败"
    return False, f"用户 {username} 不存在"


def update_user_profile(username: str, display_name: str = None,
                        role: str = None, region: str = None,
                        client_view_all: bool = None, *, feishu_account: str = None) -> Tuple[bool, str]:
    """Update the editable profile fields of a local account."""
    target = str(username or "").strip().casefold()
    if not target:
        return False, "用户名不能为空"
    if client_view_all is not None and type(client_view_all) is not bool:
        return False, "全部客户授权必须为勾选状态"
    users = load_users()
    try:
        if feishu_account is not None:
            feishu_account = _employee_feishu_account(feishu_account, users, target)
    except ValueError as error:
        return False, str(error)
    for user in users:
        if (user.get("username") or "").strip().casefold() != target:
            continue
        if display_name is not None:
            user["display_name"] = str(display_name or user.get("username") or "").strip()
        if feishu_account is not None:
            user["feishu_account"] = feishu_account
        if role is not None and target != ADMIN_USERNAME.casefold():
            role = str(role).strip().casefold()
            if role not in {ROLE_ADMIN, ROLE_SALESPERSON}:
                return False, "账号类型无效"
            user["role"] = role
            if role == ROLE_ADMIN:
                user["permissions"] = ["*"]
        if region is not None:
            user["region"] = str(region or "").strip()
        if client_view_all is not None and user.get('role') != ROLE_ADMIN:
            permissions = [key for key in user.get('permissions', []) if key != 'client.view_all']
            if client_view_all:
                permissions.append('client.view_all')
            user['permissions'] = permissions
        if save_users(users):
            return True, "ok"
        return False, "保存失败"
    return False, f"用户 {username} 不存在"


def get_user(username: str) -> Optional[dict]:
    """根据用户名获取最新用户数据"""
    for u in load_users():
        if (u.get("username") or "").strip().casefold() == str(username or "").strip().casefold():
            return u
    return None


def get_all_operators() -> list:
    """返回所有业务员身份（来自 operators.json）"""
    return [dict(o) for o in load_operators() if isinstance(o, dict)]


def get_operator_by_username(operator_username: str) -> Optional[dict]:
    """根据用户名获取业务员身份信息"""
    name = (operator_username or "").strip().lower()
    for o in load_operators():
        if isinstance(o, dict) and (o.get("username") or "").strip().lower() == name:
            return dict(o)
    return None


def add_operator(username: str, display_name: str, region: str = "",
                 phone: str = "", email: str = "", gender: str = "M") -> Tuple[bool, str]:
    """Add a business identity; this does not create a login account."""
    username = str(username or "").strip()
    if not username:
        return False, "业务员用户名不能为空"
    operators = load_operators()
    if any(str(item.get("username") or "").casefold() == username.casefold() for item in operators):
        return False, f"业务员 {username} 已存在"
    operators.append({
        "username": username,
        "display_name": str(display_name or username).strip() or username,
        "gender": "F" if str(gender or "M").upper() == "F" else "M",
        "region": str(region or "").strip(),
        "phone": str(phone or "").strip(),
        "email": str(email or "").strip(),
    })
    return (True, "ok") if save_operators(operators) else (False, "保存失败")


def update_operator(username: str, display_name: str = None, region: str = None,
                    phone: str = None, email: str = None, gender: str = None) -> Tuple[bool, str]:
    """Update a business identity without touching login users."""
    target = str(username or "").strip().casefold()
    operators = load_operators()
    for item in operators:
        if str(item.get("username") or "").casefold() != target:
            continue
        if display_name is not None:
            item["display_name"] = str(display_name or item.get("username") or "").strip()
        if region is not None:
            item["region"] = str(region or "").strip()
        if phone is not None:
            item["phone"] = str(phone or "").strip()
        if email is not None:
            item["email"] = str(email or "").strip()
        if gender is not None:
            item["gender"] = "F" if str(gender).upper() == "F" else "M"
        return (True, "ok") if save_operators(operators) else (False, "保存失败")
    return False, f"业务员 {username} 不存在"


def delete_operator(username: str) -> Tuple[bool, str]:
    """Delete a business identity; login accounts remain untouched."""
    target = str(username or "").strip().casefold()
    operators = load_operators()
    remaining = [item for item in operators if str(item.get("username") or "").casefold() != target]
    if len(remaining) == len(operators):
        return False, f"业务员 {username} 不存在"
    return (True, "ok") if save_operators(remaining) else (False, "保存失败")


def update_user_assigned_operators(username: str, operators: list) -> Tuple[bool, str]:
    """Assign business identities to a login user."""
    users = load_users()
    for u in users:
        if (u.get("username") or "").strip().casefold() == str(username or "").strip().casefold():
            available = {str(item.get("username") or "").casefold() for item in load_operators()}
            selected = []
            for value in operators or []:
                name = str(value or "").strip()
                if name and name.casefold() in available and name.casefold() not in {
                    item.casefold() for item in selected
                }:
                    selected.append(name)
            u["assigned_operators"] = selected
            if save_users(users):
                return True, "ok"
            return False, "保存失败"
    return False, f"用户 {username} 不存在"


if os.environ.get('KULONTOOL_CONTROLLED_ROLE') == 'client':
    from controlled.client import install_auth_adapters
    install_auth_adapters(globals())


