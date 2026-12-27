"""Store KulonTool login passwords in Windows Credential Manager.

This module deliberately has no file-based fallback.  Callers can therefore
treat a false/empty result as "secure storage unavailable" without risking a
plaintext password being written to disk.
"""

from __future__ import annotations

import ctypes
import hashlib
import os
import threading
import unicodedata
from ctypes import wintypes
from typing import Optional, Tuple


_TARGET_PREFIX = "KulonTool/LoginPassword/v1/"
if os.environ.get('KULONTOOL_CONTROLLED_ROLE') == 'client':
    import hashlib
    _service_scope = hashlib.sha256(os.environ.get('KULONTOOL_SERVICE_URL', 'http://127.0.0.1:8765').encode('utf-8')).hexdigest()[:16]
    _TARGET_PREFIX = 'KulonTool/ControlledTest/LoginPassword/v1/' + _service_scope + '/'
    if os.environ.get('KULONTOOL_CLIENT_EDITION') == 'server':
        _TARGET_PREFIX = 'KulonTool/ServerClient/LoginPassword/v1/' + _service_scope + '/'
elif os.environ.get('KULONTOOL_CONTROLLED_ROLE') == 'service':
    _TARGET_PREFIX = 'KulonTool/ControlledService/v1/'
_MAX_USERNAME_CHARS = 256
_MAX_USERNAME_BYTES = 1024
_MAX_PASSWORD_CHARS = 1024
_MAX_CREDENTIAL_BLOB_BYTES = 5 * 512

_CRED_TYPE_GENERIC = 1
_CRED_PERSIST_LOCAL_MACHINE = 2


class _CREDENTIALW(ctypes.Structure):
    pass


_PCREDENTIALW = ctypes.POINTER(_CREDENTIALW)

_CREDENTIALW._fields_ = [
    ("Flags", wintypes.DWORD),
    ("Type", wintypes.DWORD),
    ("TargetName", wintypes.LPWSTR),
    ("Comment", wintypes.LPWSTR),
    ("LastWritten", wintypes.FILETIME),
    ("CredentialBlobSize", wintypes.DWORD),
    ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
    ("Persist", wintypes.DWORD),
    ("AttributeCount", wintypes.DWORD),
    ("Attributes", ctypes.c_void_p),
    ("TargetAlias", wintypes.LPWSTR),
    ("UserName", wintypes.LPWSTR),
]


def _normalize_username(username: str) -> str:
    if not isinstance(username, str):
        raise TypeError("username must be a string")
    if not username or len(username) > _MAX_USERNAME_CHARS:
        raise ValueError("invalid username length")

    normalized = unicodedata.normalize("NFKC", username).strip().casefold()
    if not normalized or len(normalized) > _MAX_USERNAME_CHARS:
        raise ValueError("invalid username length")
    if len(normalized.encode("utf-8")) > _MAX_USERNAME_BYTES:
        raise ValueError("invalid username length")
    if any(unicodedata.category(char).startswith("C") for char in normalized):
        raise ValueError("username contains unsupported characters")
    return normalized


def _credential_target(normalized_username: str) -> str:
    digest = hashlib.sha256(normalized_username.encode("utf-8")).hexdigest()
    return f"{_TARGET_PREFIX}{digest}"


def _encode_password(password: str) -> bytes:
    if not isinstance(password, str):
        raise TypeError("password must be a string")
    if not password or len(password) > _MAX_PASSWORD_CHARS:
        raise ValueError("invalid password length")
    try:
        blob = password.encode("utf-16-le", errors="strict")
    except UnicodeError as exc:
        raise ValueError("password contains unsupported characters") from exc
    if not blob or len(blob) > _MAX_CREDENTIAL_BLOB_BYTES:
        raise ValueError("invalid password length")
    return blob


class _WinCredApi:
    """Small ctypes adapter around the WinCred API."""

    def __init__(self) -> None:
        advapi32 = ctypes.WinDLL("Advapi32.dll", use_last_error=True)

        self._cred_write = advapi32.CredWriteW
        self._cred_write.argtypes = [ctypes.POINTER(_CREDENTIALW), wintypes.DWORD]
        self._cred_write.restype = wintypes.BOOL

        self._cred_read = advapi32.CredReadW
        self._cred_read.argtypes = [
            wintypes.LPCWSTR,
            wintypes.DWORD,
            wintypes.DWORD,
            ctypes.POINTER(_PCREDENTIALW),
        ]
        self._cred_read.restype = wintypes.BOOL

        self._cred_delete = advapi32.CredDeleteW
        self._cred_delete.argtypes = [
            wintypes.LPCWSTR,
            wintypes.DWORD,
            wintypes.DWORD,
        ]
        self._cred_delete.restype = wintypes.BOOL

        self._cred_free = advapi32.CredFree
        self._cred_free.argtypes = [ctypes.c_void_p]
        self._cred_free.restype = None

    def write(self, target: str, username: str, password_blob: bytes) -> bool:
        blob_buffer = (ctypes.c_ubyte * len(password_blob)).from_buffer_copy(
            password_blob
        )
        credential = _CREDENTIALW()
        credential.Type = _CRED_TYPE_GENERIC
        credential.TargetName = target
        credential.CredentialBlobSize = len(password_blob)
        credential.CredentialBlob = ctypes.cast(
            blob_buffer, ctypes.POINTER(ctypes.c_ubyte)
        )
        credential.Persist = _CRED_PERSIST_LOCAL_MACHINE
        credential.UserName = username
        return bool(self._cred_write(ctypes.byref(credential), 0))

    def read(self, target: str) -> Optional[Tuple[str, bytes]]:
        credential_pointer = _PCREDENTIALW()
        if not self._cred_read(
            target,
            _CRED_TYPE_GENERIC,
            0,
            ctypes.byref(credential_pointer),
        ):
            return None

        try:
            credential = credential_pointer.contents
            username = credential.UserName or ""
            size = int(credential.CredentialBlobSize)
            if size < 1 or size > _MAX_CREDENTIAL_BLOB_BYTES:
                return None
            if not credential.CredentialBlob:
                return None
            blob = ctypes.string_at(credential.CredentialBlob, size)
            return username, blob
        finally:
            self._cred_free(ctypes.cast(credential_pointer, ctypes.c_void_p))

    def delete(self, target: str) -> bool:
        return bool(self._cred_delete(target, _CRED_TYPE_GENERIC, 0))


_API_UNINITIALIZED = object()
_api: object = _API_UNINITIALIZED
_api_lock = threading.Lock()


def _get_api() -> Optional[_WinCredApi]:
    if os.name != "nt":
        return None

    global _api
    if _api is _API_UNINITIALIZED:
        with _api_lock:
            if _api is _API_UNINITIALIZED:
                try:
                    _api = _WinCredApi()
                except (AttributeError, OSError):
                    _api = None
    return _api if isinstance(_api, _WinCredApi) else None


def store_password(username: str, password: str) -> bool:
    """Securely store a password for *username*, or return ``False``."""

    try:
        normalized_username = _normalize_username(username)
        password_blob = _encode_password(password)
        api = _get_api()
        if api is None:
            return False
        return bool(
            api.write(
                _credential_target(normalized_username),
                normalized_username,
                password_blob,
            )
        )
    except Exception:
        return False


def load_password(username: str) -> str:
    """Load a password for *username*, or return an empty string."""

    try:
        normalized_username = _normalize_username(username)
        api = _get_api()
        if api is None:
            return ""
        result = api.read(_credential_target(normalized_username))
        if result is None:
            return ""

        stored_username, password_blob = result
        if _normalize_username(stored_username) != normalized_username:
            return ""
        if not password_blob or len(password_blob) > _MAX_CREDENTIAL_BLOB_BYTES:
            return ""
        password = password_blob.decode("utf-16-le", errors="strict")
        _encode_password(password)
        return password
    except Exception:
        return ""


def delete_password(username: str) -> bool:
    """Delete the stored password for *username*, or return ``False``."""

    try:
        normalized_username = _normalize_username(username)
        api = _get_api()
        if api is None:
            return False
        return bool(api.delete(_credential_target(normalized_username)))
    except Exception:
        return False


__all__ = ["store_password", "load_password", "delete_password"]
