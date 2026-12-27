"""Lazy email workbench page sharing the existing authenticated client."""
from pathlib import Path
import hashlib
import tkinter as tk
from tkinter import ttk

from modules.email.desktop import EmailDesktopModule
from modules.email.node_renderer import NodeEmailRenderer
from modules.email.domain import EmailError


class EmailTabComponent:
    def __init__(self, app):
        self.app = app
        self.module = None

    def setup(self, parent):
        self.parent = parent
        toolbar = ttk.Frame(parent)
        toolbar.pack(fill='x')
        ttk.Label(toolbar, text='邮件生成器').pack(side='left', padx=12, pady=6)
        ttk.Button(toolbar, text='重新打开', command=self.reopen).pack(side='right', padx=8)
        self.status = ttk.Label(parent, text='')
        self.status.pack(fill='x', padx=12)
        self.host = tk.Frame(parent)
        self.host.pack(fill='both', expand=True)

    def on_show(self):
        if self.module is not None:
            return
        from controlled.client import client_mode, get_client
        from config import RESOURCE_BASE_DIR, LOCAL_USER_DIR
        import customtkinter as ctk
        if not client_mode():
            self.status.configure(text='邮件生成器需要使用服务器客户端登录。')
            return
        client = get_client()
        if not client.token:
            self.status.configure(text='请先登录后重新打开邮件生成器。')
            return
        identity = hashlib.sha256(client.username.encode('utf-8')).hexdigest()[:16]
        downloads = Path(self.app.output_dir or Path(LOCAL_USER_DIR) / 'EmailExports') / identity
        try:
            renderer = NodeEmailRenderer(Path(RESOURCE_BASE_DIR) / 'runtime' / 'email' / 'node.exe')
            self.module = EmailDesktopModule(self.host, client, downloads, renderer=renderer,
                                            theme='light' if ctk.get_appearance_mode() == 'Light' else 'dark')
            self.status.configure(text=f'导出目录：{downloads}')
        except (EmailError, OSError, ImportError):
            self.status.configure(text='邮件组件或资源不可用，请更新完整客户端后重新打开。')

    def reopen(self):
        self.close()
        for child in self.host.winfo_children():
            child.destroy()
        self.on_show()

    @staticmethod
    def english_market(draft):
        """Translate the CRM country label before it reaches the English email.

        Both workflows hand over through this component, so drafts that were already
        stored with a Chinese country (卡塔尔 / 安哥拉) also render in English without
        being regenerated.
        """
        draft = dict(draft or {})
        try:
            from modules.marketing.search_terms import country_en
            market = country_en(draft.get('market'))
        except Exception:
            market = draft.get('market')
        if market:
            draft['market'] = market
        return draft

    def apply_marketing(self, draft, attempt=0):
        import json
        draft = self.english_market(draft)
        self.on_show()
        if self.module is None:
            return
        if attempt >= 100:
            self.status.configure(text='邮件编辑器尚未就绪，请重新打开后重试。')
            return
        def receive(raw):
            if json.loads(raw) is not True:
                self.app.root.after(250, lambda: self.apply_marketing(draft, attempt+1))
                return
            payload = json.dumps(draft, ensure_ascii=True)
            self.module._view.eval_js('globalThis.kulonMarketingApplied="";globalThis.kulonMarketing.apply('+payload+').catch(()=>{globalThis.kulonMarketingApplied="ERROR"})')
            self.status.configure(text='正在带入营销正文，产品沿用模板…')
            self._check_marketing_applied(draft['company'], notes=draft.get('content_notes') or ())
        if not self.module._view.ready:
            self.app.root.after(250, lambda: self.apply_marketing(draft, attempt+1))
            return
        self.module._view.eval_js_with_callback('Boolean(globalThis.kulonMarketing?.ready())', receive,
            on_error=lambda _: self.app.root.after(250, lambda: self.apply_marketing(draft, attempt+1)))

    def _check_marketing_applied(self, company, attempt=0, notes=()):
        import json
        if self.module is None:
            return
        def receive(raw):
            value = json.loads(raw)
            if value == company:
                self.status.configure(text='已带入营销正文；产品沿用模板。请核对后再复制或导出，尚未发送。')
                if notes:
                    # The draft opened as asked; this only names what to fix before sending.
                    self.app.root.after(300, lambda: self._show_notes(notes))
            elif value == 'ERROR' or attempt >= 100:
                self.status.configure(text='营销正文带入失败，请返回客户洞察后重试。')
            else:
                self.app.root.after(250, lambda: self._check_marketing_applied(company, attempt+1, notes))
        self.module._view.eval_js_with_callback('globalThis.kulonMarketingApplied || ""', receive)

    def _show_notes(self, notes):
        from ui import feedback as messagebox
        messagebox.showwarning('草稿已带入，发送前请核对',
                               '\n'.join('· ' + str(note) for note in notes),
                               parent=self.parent)

    def close(self):
        if self.module is not None:
            self.module.close()
            self.module = None
