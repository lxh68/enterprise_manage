"""Service credentials: Windows vault or explicit Linux isolated helper, no legacy read."""
import os
import sys
from pathlib import Path
import config
from utils import windows_credentials as vault
from utils.json_storage import load_json_data, save_json_data

NAME = 'KulonTool.ControlledService.Fumamx.v1'


def settings():
    path = Path(config.DATA_DIR) / 'fumamx_public.json'
    data = load_json_data(path, {'enabled': False, 'app_id': ''})
    if not getattr(data, '_json_writable', False) or 'app_secret' in data:
        raise OSError('孚盟公开配置异常，请检查服务；不会读取旧共享 Secret')
    return {'enabled': data.get('enabled') is True, 'app_id': str(data.get('app_id') or '')[:256]}


def secret():
    if sys.platform == 'linux':
        from controlled.linux_credentials import request
        return request('load')
    return vault.load_password(NAME) or ''


def store_secret(value):
    if not isinstance(value, str) or not 0 < len(value) <= 1024 or any(ord(c) < 32 for c in value):
        return False
    if sys.platform == 'linux':
        from controlled.linux_credentials import request
        return request('store', value)
    return bool(vault.store_password(NAME, value))


def clear_secret():
    if sys.platform == 'linux':
        from controlled.linux_credentials import request
        return request('clear')
    if not secret():
        return True
    return bool(vault.delete_password(NAME))


_UNSET = object()


def save_settings(value, *, app_secret=_UNSET):
    if app_secret is not _UNSET:
        if not (store_secret(app_secret) if app_secret else clear_secret()):
            return False
    path = Path(config.DATA_DIR) / 'fumamx_public.json'
    data = load_json_data(path, {})
    if not getattr(data, '_json_writable', False) or 'app_secret' in data:
        return False
    data.clear()
    data.update({'enabled': value.get('enabled') is True, 'app_id': str(value.get('app_id') or '')[:256]})
    return save_json_data(path, data)


def install(namespace):
    namespace.update(load_shared_fumamx_settings=settings, save_shared_fumamx_settings=save_settings,
        load_app_secret=secret, load_shared_app_secret=secret, load_secret=secret,
        store_app_secret=store_secret, store_shared_app_secret=store_secret, store_secret=store_secret,
        delete_app_secret=clear_secret, delete_shared_app_secret=clear_secret, delete_secret=clear_secret)
