"""Thin native host. Customer workflow and presentation live in the isolated web module."""
import queue
import tkinter as tk
from tkinter import ttk

from ui import feedback


class MarketingTabComponent:
    def __init__(self, app, client=None):
        self.app, self.client = app, client
        self.module = None
        self.closed = False
        self.pending = queue.Queue()

    def setup(self, parent):
        self.parent = parent
        self.status = ttk.Label(parent, text='')
        self.host = tk.Frame(parent)
        self.host.pack(fill='both', expand=True)
        parent.bind('<Destroy>', lambda event: self.close() if event.widget is parent else None, add='+')
        self.poll_id = parent.after(100, self.poll)

    def on_show(self):
        if self.closed:
            return
        if self.client is None:
            from controlled.client import get_client
            self.client = get_client()
        identity = (self.client.token, self.client.username)
        if self.module is not None and self.module.bridge.identity != identity:
            self.module.close()
            self.module = None
        if self.module is not None:
            return
        if not self.app._ensure_output_dir_selected():
            self.status.configure(text='请先选择本地文件位置，再打开新客开发。')
            self.status.pack(fill='x', padx=16, pady=12)
            return
        try:
            from modules.marketing.desktop import MarketingDesktopModule
            self.module = MarketingDesktopModule(self.host, self.client,
                directory_provider=lambda: self.app.output_dir,
                open_email=lambda draft, session: self.pending.put((draft, session)),
                email_available='邮件生成器' in getattr(self.app, '_wb_titles', []))
            self.status.pack_forget()
        except (ImportError, RuntimeError, OSError, tk.TclError):
            self.status.configure(text='新客开发内嵌组件或资源不可用，请更新完整客户端后重新打开。')
            self.status.pack(fill='x', padx=16, pady=12)

    def poll(self):
        if self.closed:
            return
        try:
            draft, identity = self.pending.get_nowait()
        except queue.Empty:
            pass
        else:
            if self.module is not None and identity == (self.client.token, self.client.username):
                if '邮件生成器' not in getattr(self.app, '_wb_titles', []):
                    feedback.showwarning('权限不足', '当前账号未开放邮件生成器。', parent=self.parent)
                else:
                    email = self.app.email_component
                    replace = email.module is None or feedback.askyesno('替换当前邮件',
                        '本次营销正文将替换邮件生成器当前编辑内容，是否继续？', parent=self.parent)
                    if replace:
                        self.app._show_workbench_page(self.app._wb_titles.index('邮件生成器'))
                        email.apply_marketing(draft)
        self.poll_id = self.parent.after(100, self.poll)

    def close(self):
        if self.closed:
            return
        self.closed = True
        try:
            self.parent.after_cancel(self.poll_id)
        except (AttributeError, tk.TclError):
            pass
        if self.module is not None:
            self.module.close()
            self.module = None
