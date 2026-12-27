"""Thin workbench host for a pinned business WebView."""
import tkinter as tk
from tkinter import ttk


class EmbeddedComponent:
    def __init__(self, app, page, client=None):
        self.app, self.page, self.client, self.module = app, page, client, None
        self.closed = False
        self._open_after = None

    def setup(self, parent):
        self.parent = parent
        self.status = ttk.Label(parent, text='')
        self.host = tk.Frame(parent)
        self.host.pack(fill='both', expand=True)
        self.host.bind('<Map>', lambda _event: self._notify_visibility(True), add='+')
        self.host.bind('<Unmap>', lambda _event: self._notify_visibility(False), add='+')
        parent.bind('<Destroy>', lambda event: self.close() if event.widget is parent else None, add='+')

    def _notify_visibility(self, visible):
        view = getattr(self.module, 'view', None)
        if self.closed or view is None:
            return
        event = self.namespace + ('-view-shown' if visible else '-view-hidden')
        try:
            view.eval_js(f"window.dispatchEvent(new Event('{event}'))", on_error=lambda _error: None)
        except (RuntimeError, tk.TclError):
            pass

    def _cancel_open_timer(self):
        if self._open_after is not None and getattr(self, 'host', None) is not None:
            try:
                self.host.after_cancel(self._open_after)
            except (RuntimeError, tk.TclError):
                pass
        self._open_after = None

    def on_show(self):
        if self.closed:
            return
        self._cancel_open_timer()
        try:
            self._open_after = self.host.after(15, self._open_or_sync)
        except (AttributeError, RuntimeError, tk.TclError):
            self._open_or_sync()

    def _open_or_sync(self):
        self._open_after = None
        if self.closed:
            return
        if getattr(self, 'host', None) is not None:
            try:
                if not self.host.winfo_exists():
                    return
            except (RuntimeError, tk.TclError):
                return
        if self.client is None:
            from controlled.client import get_client
            self.client = get_client()
        identity = (self.client.token, self.client.username)
        if self.module is not None and (self.module.bridge.closed or self.module.bridge.identity != identity):
            self.module.close(); self.module = None
        if self.module is not None:
            if getattr(self.module, 'view', None) is not None:
                try:
                    self.module.view.sync_bounds()
                except Exception:
                    pass
                self._notify_visibility(True)
            return
        try:
            self.module = self.open_module(self.host, self.client, self.page)
            self.status.pack_forget()
        except (ImportError, RuntimeError, OSError, tk.TclError):
            self.status.configure(text=f'{self.title}模块内嵌组件或资源不可用，请更新完整客户端后重试。')
            self.status.pack(fill='x', padx=16, pady=12)

    def reload(self):
        if self.closed:
            return
        self._cancel_open_timer()
        if self.module is not None:
            self.module.close()
            self.module = None

    def close(self):
        if self.closed:
            return
        self.closed = True
        self._cancel_open_timer()
        if self.module is not None:
            self.module.close(); self.module = None
