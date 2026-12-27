"""Thin Tk host for the isolated announcement editor."""
import tkinter as tk
from tkinter import ttk


class BulletinComponent:
    def __init__(self, app, client=None):
        self.app, self.client = app, client
        self.module = None
        self.closed = False

    def setup(self, parent):
        self.parent = parent
        self.status = ttk.Label(parent, text='')
        self.host = tk.Frame(parent)
        self.host.pack(fill='both', expand=True)
        parent.bind('<Destroy>', lambda event: self.close() if event.widget is parent else None, add='+')

    def on_show(self):
        if self.closed:
            return
        if self.client is None:
            from controlled.client import get_client
            self.client = get_client()
        identity = (self.client.token, self.client.username)
        if self.module is not None and self.module.bridge.identity != identity:
            self.module.close(); self.module = None
        if self.module is not None:
            return
        try:
            from modules.bulletin.desktop import BulletinDesktop
            self.module = BulletinDesktop(self.host, self.client, getattr(self.app, 'output_dir', ''))
            self.status.pack_forget()
        except (ImportError, RuntimeError, OSError, tk.TclError):
            self.status.configure(text='喜报内嵌组件或资源不可用，请更新完整客户端后重试。')
            self.status.pack(fill='x', padx=16, pady=12)

    def close(self):
        if self.closed:
            return
        self.closed = True
        if self.module is not None:
            self.module.close(); self.module = None
