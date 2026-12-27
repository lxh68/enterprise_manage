"""Embedded module API v1. Modules are trusted reviewed application code, not a sandbox."""
from copy import deepcopy
from importlib import import_module
import re
import threading


class ModuleContext:
    api_version = 1

    def __init__(self, app, manifest):
        self._app = app
        self.module_id = manifest['id']
        self.title = manifest['title']
        self._closed = False

    @property
    def user(self):
        return deepcopy(self._app.current_user)

    def can(self, permission):
        return self._app.perm.can(permission)

    def call(self, action, body=None):
        if self._closed:
            raise RuntimeError('模块已关闭')
        if not isinstance(action, str) or not re.fullmatch(r'[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)*', action):
            raise ValueError('模块操作名称无效')
        from controlled.client import get_client
        return get_client().call('extension.' + self.module_id + '.' + action, body or {})

    def run_background(self, task, on_success, on_error):
        if self._closed:
            return
        def deliver(callback, value):
            if not self._closed:
                self._app._post_to_ui(lambda: None if self._closed else callback(value))
        def worker():
            try:
                result = task()
            except Exception as error:
                deliver(on_error, error)
            else:
                deliver(on_success, result)
        threading.Thread(target=worker, daemon=True, name='module-' + self.module_id).start()

    def close(self):
        self._closed = True


def extension_specs(app, installed):
    specs = {}
    for mid, manifest in installed.items():
        specs[mid] = _spec(app, manifest)
    return specs


def _spec(app, manifest):
    instance = None
    context = None

    def setup(parent):
        nonlocal instance, context
        # Import identity is derived exclusively from the validated shipped manifest.
        entry = import_module('modules.extensions.' + manifest['id'] + '.entry')
        context = ModuleContext(app, manifest)
        try:
            instance = entry.create(parent, context)
            if not callable(getattr(instance, 'on_show', None)) or not callable(getattr(instance, 'close', None)):
                raise TypeError('模块须提供 on_show 和 close 方法')
        except Exception:
            context.close()
            if instance is not None and callable(getattr(instance, 'close', None)):
                instance.close()
            instance = None
            raise

    def show():
        if instance is not None:
            instance.on_show()

    def close():
        try:
            if instance is not None:
                instance.close()
        finally:
            if context is not None:
                context.close()

    return setup, None, show, close
