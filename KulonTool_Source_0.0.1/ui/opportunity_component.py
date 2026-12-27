"""Thin native host for the external opportunity system webview."""
import tkinter as tk
from tkinter import ttk


class OpportunityComponent:
    def __init__(self, app, page, client=None):
        self.app, self.page, self.client = app, page, client
        self.module = None
        self.closed = False
        self.parent = None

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
        if self.module is not None and self.module.identity != identity:
            self.module.close()
            self.module = None
        if self.module is not None:
            return
        try:
            from modules.opportunity.desktop import OpportunityDesktopModule
            self.module = OpportunityDesktopModule(self.host, self.client, self.page)
            self.status.pack_forget()
        except Exception:
            self.status.configure(text='商机系统暂时无法打开，请稍后重试或联系维护人员。')
            self.status.pack(fill='x', padx=16, pady=12)

    def close(self):
        if self.closed:
            return
        self.closed = True
        if self.module is not None:
            self.module.close()
