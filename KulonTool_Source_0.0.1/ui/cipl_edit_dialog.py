"""Small synchronous editor for a single CI/PL draft field."""
import tkinter as tk
from ui import components as ttk, feedback


def edit_value(parent, title, value, save):
    dialog = ttk.Toplevel(parent)
    dialog.title('修改 ' + title)
    dialog.transient(parent)
    dialog.resizable(False, False)
    body = ttk.Frame(dialog, padding=20)
    body.pack(fill='both', expand=True)
    ttk.Label(body, text=title, font=('Microsoft YaHei UI', 11, 'bold')).pack(anchor='w', pady=(0, 10))
    entry = ttk.Entry(body, width=48)
    entry.pack(fill='x')
    entry.insert(0, str(value))
    entry.select_range(0, 'end')
    ttk.Label(body, text='仅修改本次 CI & PL；不修改原 PI 或服务器历史。',
              style='Muted.TLabel').pack(anchor='w', pady=10)
    buttons = ttk.Frame(body)
    buttons.pack(fill='x')

    def confirm(event=None):
        try:
            if save(entry.get()) is False:
                return
        except ValueError as exc:
            feedback.showwarning('无法保存修改', str(exc), parent=dialog)
            return
        dialog.destroy()

    ttk.Button(buttons, text='取消', command=dialog.destroy).pack(side='right')
    ttk.Button(buttons, text='保存修改', command=confirm).pack(side='right', padx=8)
    dialog.bind('<Return>', confirm)
    dialog.bind('<Escape>', lambda e: dialog.destroy())
    dialog.grab_set()
    dialog.after(50, entry.focus_force)
    return dialog
