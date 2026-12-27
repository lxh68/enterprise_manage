"""Storage helpers for the delivery edition's Fumamx credentials.

The delivery build is used from several employee computers.  The shared
Fumamx record therefore lives in the company T-drive file configured by
``config.FUMAMX_SHARED_CONFIG_FILE``.  It contains the non-secret settings
and the App Secret so every client can authenticate with the same read-only
Fumamx application.  The old Windows Credential Manager helpers remain as a
backward-compatible fallback for older single-computer installations.
"""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Mapping

from config import FUMAMX_SHARED_CONFIG_FILE
from utils.windows_credentials import delete_password, load_password, store_password


_CREDENTIAL_NAME = "KulonTool.Fumamx.AppSecret.v1"
_MAX_SECRET_CHARS = 1024
_MAX_APP_ID_CHARS = 256
_SHARED_CONFIG_VERSION = 1
_UNSET = object()


def _valid_secret(secret: str) -> bool:
    return (
        isinstance(secret, str)
        and 0 < len(secret) <= _MAX_SECRET_CHARS
        and not any(ord(char) < 32 for char in secret)
    )


def _clean_app_id(value) -> str:
    return str(value or "").strip()[:_MAX_APP_ID_CHARS]


def _as_bool(value) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on", "enabled"}
    return bool(value)


def _shared_path() -> str:
    return str(FUMAMX_SHARED_CONFIG_FILE or "").strip().strip('"')


def _read_shared_record() -> dict | None:
    path = _shared_path()
    if not path:
        return None
    try:
        with open(path, "r", encoding="utf-8") as handle:
            raw = json.load(handle)
    except (OSError, TypeError, ValueError):
        return None
    if not isinstance(raw, Mapping):
        return None
    secret = raw.get("app_secret")
    if not _valid_secret(secret):
        secret = ""
    return {
        "enabled": _as_bool(raw.get("enabled", False)),
        "app_id": _clean_app_id(raw.get("app_id")),
        "app_secret": secret,
    }


def _write_shared_record(settings: Mapping, app_secret: str) -> bool:
    path = _shared_path()
    if not path:
        return False
    directory = os.path.dirname(os.path.abspath(path)) or "."
    temporary_path = ""
    try:
        os.makedirs(directory, exist_ok=True)
        payload = {
            "version": _SHARED_CONFIG_VERSION,
            "enabled": _as_bool(settings.get("enabled", False)),
            "app_id": _clean_app_id(settings.get("app_id")),
        }
        if app_secret:
            payload["app_secret"] = app_secret
        descriptor, temporary_path = tempfile.mkstemp(
            prefix=f".{os.path.basename(path)}.",
            suffix=".tmp",
            dir=directory,
        )
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_path, path)
        temporary_path = ""
        return True
    except (OSError, TypeError, ValueError):
        return False
    finally:
        if temporary_path:
            try:
                os.unlink(temporary_path)
            except OSError:
                pass


def load_shared_fumamx_settings() -> dict | None:
    """Return shared ``enabled``/``app_id`` settings, or ``None`` if absent."""

    record = _read_shared_record()
    if record is None:
        return None
    return {"enabled": record["enabled"], "app_id": record["app_id"]}


def load_shared_app_secret() -> str:
    """Return the shared T-drive App Secret when the file is readable."""

    record = _read_shared_record()
    return record["app_secret"] if record else ""


def save_shared_fumamx_settings(
    settings: Mapping,
    *,
    app_secret=_UNSET,
) -> bool:
    """Persist shared Fumamx settings and, optionally, a new App Secret.

    When ``app_secret`` is omitted, an existing shared secret is preserved;
    if this is the first migration from an older build, the local Windows
    credential is copied into the shared record.
    """

    source = settings if isinstance(settings, Mapping) else {}
    existing = _read_shared_record()
    if app_secret is _UNSET:
        if existing is not None:
            # An existing shared record is authoritative, including an
            # intentionally empty Secret after an administrator clears it.
            app_secret = existing.get("app_secret", "")
        else:
            app_secret = load_password(_CREDENTIAL_NAME)
    if app_secret is None:
        app_secret = ""
    if app_secret and not _valid_secret(app_secret):
        return False
    return _write_shared_record(source, app_secret)


def store_shared_app_secret(secret: str) -> bool:
    """Store a new App Secret in the shared T-drive record."""

    if not _valid_secret(secret):
        return False
    existing = _read_shared_record() or {}
    settings = {
        "enabled": existing.get("enabled", False),
        "app_id": existing.get("app_id", ""),
    }
    return save_shared_fumamx_settings(settings, app_secret=secret)


def delete_shared_app_secret() -> bool:
    """Remove only the shared App Secret while retaining App ID and enabled flag."""

    existing = _read_shared_record()
    if existing is None:
        return False
    settings = {"enabled": existing["enabled"], "app_id": existing["app_id"]}
    return save_shared_fumamx_settings(settings, app_secret="")


def store_app_secret(secret: str) -> bool:
    """Store *secret* in the legacy per-Windows-user credential store."""

    if not _valid_secret(secret):
        return False
    return bool(store_password(_CREDENTIAL_NAME, secret))


def load_app_secret() -> str:
    """Return the shared secret first, then the legacy local fallback."""

    shared_record = _read_shared_record()
    if shared_record is not None:
        return shared_record["app_secret"]
    secret = load_password(_CREDENTIAL_NAME)
    return secret if _valid_secret(secret) else ""


def delete_app_secret() -> bool:
    """Remove both the shared secret and any legacy local copy."""

    shared_deleted = delete_shared_app_secret()
    local_deleted = bool(delete_password(_CREDENTIAL_NAME))
    return shared_deleted or local_deleted


# Short aliases keep settings-page call sites readable.
store_secret = store_app_secret
load_secret = load_app_secret
delete_secret = delete_app_secret


__all__ = [
    "store_app_secret",
    "load_app_secret",
    "delete_app_secret",
    "store_shared_app_secret",
    "load_shared_app_secret",
    "delete_shared_app_secret",
    "load_shared_fumamx_settings",
    "save_shared_fumamx_settings",
    "store_secret",
    "load_secret",
    "delete_secret",
]

if os.environ.get('KULONTOOL_CONTROLLED_ROLE') == 'client':
    from controlled.fumamx_client import install_credentials
    install_credentials(globals())
elif os.environ.get('KULONTOOL_CONTROLLED_ROLE') == 'service':
    from controlled.service_credentials import install
    install(globals())
