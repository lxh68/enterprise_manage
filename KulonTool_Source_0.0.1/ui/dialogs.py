from ui.components import Canvas, Toplevel
import tkinter as tk
from ui import feedback as messagebox
from ui import components as ttk
from utils.app_logger import get_logger
from utils.data_handler import save_json_data

log = get_logger("dialogs")


def fit_toplevel_to_screen(window, width=None, height=None, *, margin=40,
                           min_width=360, min_height=220, resizable=True):
    """Size and center a dialog within the current screen's usable area.

    Fixed-height dialogs previously used the full requested height even when
    Windows taskbars/scaling left less space, placing the action buttons below
    the visible desktop. A constrained height plus scrollable content keeps
    the buttons reachable without requiring the user to resize the window.
    """
    try:
        window.update_idletasks()
        screen_w = int(window.winfo_screenwidth())
        screen_h = int(window.winfo_screenheight())
        max_w = max(320, screen_w - margin * 2)
        max_h = max(240, screen_h - margin * 2)
        requested_w = int(width or window.winfo_reqwidth() or min_width)
        requested_h = int(height or window.winfo_reqheight() or min_height)
        target_w = min(max(requested_w, min_width), max_w)
        target_h = min(max(requested_h, min_height), max_h)
        # Keep the minimum below the screen cap on small meeting-room displays.
        window.minsize(min(target_w, max_w), min(target_h, max_h))
        if resizable:
            window.resizable(True, True)
        x = max(0, (screen_w - target_w) // 2)
        y = max(0, (screen_h - target_h) // 2)
        window.geometry(f"{target_w}x{target_h}+{x}+{y}")
    except (AttributeError, RuntimeError, tk.TclError, TypeError, ValueError):
        # Dialog construction should remain usable under headless test doubles.
        return window
    return window

def open_add_client_window(root, clients_data, clients_file, update_callback,
                           current_user_region="", **_ignored):
    """Compatibility entry point: Fumamx owns the read-only customer master."""
    messagebox.showinfo(
        "客户资料只读",
        "请在孚盟维护客户，再点击“刷新孚盟客户”。离线缓存不能在本软件中新增或修改。\n"
        "临时买家资料可直接填入单据，仅随单据保存。",
        parent=root,
    )


def open_add_bank_window(root, banks_data, config_data, config_file, update_callback):
    add_bank_win = Toplevel(root)
    add_bank_win.title("添加新银行信息")
    add_bank_win.grab_set()

    labels = ["银行名称:", "受益人:", "Account No:", "银行地址:", "Swift Code:", "币种代码 (如 USD, RMB):", "币种符号 (如 $, ￥):"]
    entries = {}

    for i, text in enumerate(labels):
        ttk.Label(add_bank_win, text=text).grid(row=i, column=0, sticky=tk.W, padx=5, pady=2)
        entry = ttk.Entry(add_bank_win)
        entry.grid(row=i, column=1, sticky=(tk.W, tk.E), padx=5, pady=2)
        entries[text.replace(":", "").split('(')[0].strip()] = entry

    def save_new_bank():
        new_bank = {
            "bank_name": entries["银行名称"].get(),
            "beneficiary": entries["受益人"].get(),
            "account_no": entries["Account No"].get(),
            "bank_address": entries["银行地址"].get(),
            "swift_code": entries["Swift Code"].get(),
            "currency_code": entries["币种代码"].get().upper(),
            "currency_symbol": entries["币种符号"].get()
        }
        if not new_bank["bank_name"] or not new_bank["currency_code"]:
            messagebox.showerror("错误", "银行名称和币种代码不能为空！", parent=add_bank_win)
            return
        
        display_name = new_bank['bank_name'] + f" ({new_bank['currency_code']})"
        if any((bank['bank_name'] + f" ({bank['currency_code']})") == display_name for bank in banks_data['banks']):
            messagebox.showerror("错误", "该银行信息（名称+币种）已存在！", parent=add_bank_win)
            return

        banks_data['banks'].append(new_bank)
        config_data['banks'] = banks_data['banks']
        save_json_data(config_file, config_data)
        update_callback()
        messagebox.showinfo("成功", "新银行信息已添加！", parent=add_bank_win)
        add_bank_win.destroy()

    ttk.Button(add_bank_win, text="保存", command=save_new_bank).grid(row=len(labels), column=0, columnspan=2, pady=5)
    fit_toplevel_to_screen(add_bank_win, width=560, height=360, min_height=320)

def prompt_for_packing(root, product_name, normalize_func, initial_value=""):
    result = {"value": None}
    win = Toplevel(root)
    win.title("录入 Packing")
    win.grab_set()
    win.resizable(False, False)

    ttk.Label(win, text=f"型号: {product_name}").grid(row=0, column=0, columnspan=2, sticky=tk.W, padx=10, pady=(10, 4))
    ttk.Label(win, text="Packing（示例: 0.6Kg;20pcs/13Kg/1.1CUFT）:").grid(row=1, column=0, columnspan=2, sticky=tk.W, padx=10, pady=(0, 4))

    entry = ttk.Entry(win, width=45)
    entry.grid(row=2, column=0, columnspan=2, sticky=(tk.W, tk.E), padx=10, pady=(0, 8))
    if initial_value:
        entry.insert(0, initial_value)

    def on_save():
        normalized = normalize_func(entry.get())
        if not normalized:
            messagebox.showerror("格式错误", "请按格式输入：0.6Kg;20pcs/13Kg/1.1CUFT")
            return
        result["value"] = normalized
        win.destroy()

    def on_cancel():
        win.destroy()

    ttk.Button(win, text="保存", command=on_save).grid(row=3, column=0, sticky=tk.E, padx=10, pady=(0, 10))
    ttk.Button(win, text="取消", command=on_cancel).grid(row=3, column=1, sticky=tk.W, padx=10, pady=(0, 10))
    fit_toplevel_to_screen(win, width=560, height=210, min_height=190, resizable=False)

    entry.focus_set()
    root.wait_window(win)
    return result["value"]
