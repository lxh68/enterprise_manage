"""Non-modal global reminder. All Tk work stays on the UI thread."""
import threading
import tkinter as tk
from tkinter import ttk

from core.permissions import PermissionChecker, TAB_MARKETING


class AcquisitionReminder:
    def __init__(self, app, client_provider=None):
        self.app, self.root = app, app.root
        if client_provider is None:
            from controlled.client import get_client
            client_provider = get_client
        self.client_provider = client_provider
        self.closed, self.running = False, False
        self.timer, self.dialog = None, None
        self.root.bind('<Destroy>', lambda e: self.close() if e.widget is self.root else None, add='+')
        self.schedule(3)

    @staticmethod
    def identity(client):
        return (client.url, client.username, client.token)

    def eligible_client(self):
        client = self.client_provider()
        user = client.user or {}
        if (not client.token or user.get('role') != 'salesperson' or user.get('must_change_password')
                or not PermissionChecker(user).can(TAB_MARKETING)):
            return None
        return client

    def current(self, identity):
        if self.closed:
            return False
        try:
            client = self.eligible_client()
            return client is not None and self.identity(client) == identity
        except (RuntimeError, ValueError, AttributeError):
            return False

    def schedule(self, seconds=60):
        if self.closed:
            return
        if self.timer is not None:
            self.root.after_cancel(self.timer)
        self.timer = self.root.after(max(1000, min(60000, int(seconds)*1000)), self.poll)

    def poll(self):
        self.timer = None
        if self.closed or self.running:
            return
        try:
            client = self.eligible_client()
        except (RuntimeError, ValueError, AttributeError):
            client = None
        if client is None:
            self.dismiss(); self.schedule(); return
        identity = self.identity(client)
        self.running = True
        def finished(result):
            self.running = False
            if not self.current(identity):
                self.dismiss(); self.schedule(); return
            if result.get('used_today'):
                self.dismiss()
            if result.get('due') and result.get('lease'):
                if self.show_message(result.get('message') or '亲，今天你开发客户了吗？'):
                    self.acknowledge(client, identity, result)
            self.schedule(result.get('next_check_seconds', 60))
        def worker():
            try:
                result = client.call('marketing.reminder_check', {})
            except Exception:
                result = {}
            self.app._post_to_ui(lambda: finished(result))
        threading.Thread(target=worker, daemon=True, name='kulon-acquisition-reminder').start()

    def acknowledge(self, client, identity, result):
        def worker():
            if not self.current(identity):
                return
            try:
                value = client.call('marketing.reminder_ack', {'day':result['day'], 'lease':result['lease']})
                if value.get('used_today'):
                    self.app._post_to_ui(lambda: self.dismiss() if self.current(identity) else None)
            except Exception:
                pass  # The server lease expires; a failed acknowledgement is not permanent dismissal.
        threading.Thread(target=worker, daemon=True, name='kulon-reminder-ack').start()

    def show_message(self, message):
        try:
            if self.dialog is not None and self.dialog.winfo_exists():
                self.dialog.lift()
                return True
            dialog = self.dialog = tk.Toplevel(self.root)
            dialog.title('新客开发提醒')
            dialog.resizable(False, False)
            # No transient relationship: the reminder must remain visible when
            # the application root is withdrawn into the system tray.
            dialog.attributes('-topmost', True)
            body = ttk.Frame(dialog, padding=22); body.pack(fill='both', expand=True)
            ttk.Label(body, text=message, font=('Microsoft YaHei UI', 13, 'bold'), wraplength=390).pack(anchor='w')
            ttk.Label(body, text='今天启动一次获客任务后，将停止当天提醒。',
                      wraplength=390, style='Muted.TLabel').pack(anchor='w', pady=(12, 18))
            buttons = ttk.Frame(body); buttons.pack(fill='x')
            ttk.Button(buttons, text='去新客开发', command=self.open_marketing).pack(side='left')
            ttk.Button(buttons, text='稍后提醒', command=self.dismiss).pack(side='right')
            dialog.protocol('WM_DELETE_WINDOW', self.dismiss)
            dialog.update_idletasks()
            width, height = max(440,dialog.winfo_reqwidth()), dialog.winfo_reqheight()
            x = max(0,dialog.winfo_screenwidth()-width-30)
            y = max(0,dialog.winfo_screenheight()-height-90)
            dialog.geometry(f'{width}x{height}+{x}+{y}')
            dialog.lift()
            return True
        except (tk.TclError, RuntimeError):
            self.dismiss()
            return False

    def open_marketing(self):
        try:
            if not self.eligible_client():
                return
            titles = getattr(self.app, '_wb_titles', [])
            if '新客开发' not in titles:
                return
            self.app._restore_from_tray()
            workbench = self.app._tab_frames.get('工作台')
            if workbench is not None:
                self.app.notebook.tab(workbench, state='normal')
                self.app.notebook.select(workbench)
            self.app._show_workbench_page(titles.index('新客开发'))
        finally:
            self.dismiss()

    def dismiss(self):
        dialog, self.dialog = self.dialog, None
        if dialog is not None:
            try:dialog.destroy()
            except (tk.TclError, RuntimeError):pass

    def close(self):
        self.closed = True
        if self.timer is not None:
            try:self.root.after_cancel(self.timer)
            except (tk.TclError, RuntimeError):pass
            self.timer = None
        self.dismiss()
