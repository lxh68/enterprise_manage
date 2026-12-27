# -*- coding: utf-8 -*-
"""
密码相关对话框：
1. setup_admin_password_dialog  - 首次启动设置 Admin 密码
2. force_change_password_dialog - 登录后强制改密码（兼容旧流程）
3. change_own_password_dialog   - 用户自助修改密码
"""
import os
import customtkinter as ctk
import tkinter as tk
from ui import feedback as messagebox

from core.auth import (
    ADMIN_USERNAME,
    change_password,
    change_own_password,
    initialize_admin_password,
)
from config import APP_ICON_ICO


def sanitize_password_error(message, operation=""):
    """Keep local password errors readable without a cloud auth helper."""
    return str(message or "密码操作失败")


def _center_on_screen(dlg, w, h):
    """把对话框放到屏幕中心（避免依赖父窗口坐标导致跑屏外）"""
    dlg.update_idletasks()
    sw = dlg.winfo_screenwidth()
    sh = dlg.winfo_screenheight()
    x = max(0, (sw - w) // 2)
    y = max(0, (sh - h) // 2)
    dlg.geometry(f"{w}x{h}+{x}+{y}")


def _apply_dialog_icon(dlg):
    """给 Toplevel 对话框设置标题栏图标（继承主程序的 KULON 图标）"""
    try:
        if os.path.isfile(APP_ICON_ICO):
            # CTkToplevel 需要延迟设置 iconbitmap（窗口完全初始化后）
            dlg.after(200, lambda: dlg.iconbitmap(APP_ICON_ICO))
    except Exception:
        pass


def setup_admin_password_dialog(parent_root):
    """Collect and persist the first Admin password.

    No preset or temporary password exists.  Returning ``False`` means the
    user chose to exit before completing initialization.
    """
    dlg = ctk.CTkToplevel(parent_root)
    dlg.title("首次使用 - 设置 Admin 密码")
    dlg.resizable(False, False)
    # The bootstrap parent is intentionally hidden.  On Windows, assigning a
    # withdrawn owner can also hide its transient child.
    try:
        if parent_root.state() != "withdrawn":
            dlg.transient(parent_root)
    except (AttributeError, tk.TclError):
        pass
    _center_on_screen(dlg, 440, 390)
    _apply_dialog_icon(dlg)
    dlg.lift()
    dlg.focus_force()
    dlg.after(50, lambda: dlg.grab_set())

    ctk.CTkLabel(
        dlg,
        text="设置 Admin 密码",
        font=ctk.CTkFont(size=18, weight="bold"),
    ).pack(pady=(22, 4))
    ctk.CTkLabel(
        dlg,
        text="首次启动没有默认密码，请先为唯一管理员账号设置密码。",
        font=ctk.CTkFont(size=11),
        text_color="gray",
        wraplength=360,
    ).pack(pady=(0, 14))

    frm = ctk.CTkFrame(dlg)
    frm.pack(padx=34, pady=4, fill="x")
    ctk.CTkLabel(frm, text="用户名").grid(
        row=0, column=0, sticky="w", padx=14, pady=(12, 2)
    )
    ctk.CTkLabel(
        frm,
        text=ADMIN_USERNAME,
        font=ctk.CTkFont(weight="bold"),
    ).grid(row=1, column=0, sticky="w", padx=14, pady=(0, 8))
    ctk.CTkLabel(frm, text="新密码（至少 6 位）").grid(
        row=2, column=0, sticky="w", padx=14, pady=(2, 2)
    )
    new_var = tk.StringVar()
    new_entry = ctk.CTkEntry(frm, textvariable=new_var, show="*", width=260)
    new_entry.grid(row=3, column=0, padx=14, pady=(0, 8), sticky="ew")
    ctk.CTkLabel(frm, text="确认新密码").grid(
        row=4, column=0, sticky="w", padx=14, pady=(2, 2)
    )
    confirm_var = tk.StringVar()
    confirm_entry = ctk.CTkEntry(frm, textvariable=confirm_var, show="*", width=260)
    confirm_entry.grid(row=5, column=0, padx=14, pady=(0, 12), sticky="ew")
    frm.grid_columnconfigure(0, weight=1)

    error_var = tk.StringVar()
    ctk.CTkLabel(
        dlg,
        textvariable=error_var,
        text_color="#E74C3C",
        font=ctk.CTkFont(size=11),
    ).pack(pady=(4, 4))
    result = {"ok": False}

    def do_submit():
        new = new_var.get()
        confirm = confirm_var.get()
        if not new or len(new) < 6:
            error_var.set("新密码长度至少 6 位")
            return
        if new != confirm:
            error_var.set("两次输入的密码不一致")
            confirm_var.set("")
            confirm_entry.focus_set()
            return
        ok, message = initialize_admin_password(new)
        if not ok:
            error_var.set(sanitize_password_error(message, operation="admin_setup"))
            return
        result["ok"] = True
        messagebox.showinfo(
            "设置成功",
            "Admin 密码已设置，请使用新密码登录。",
            parent=dlg,
        )
        dlg.destroy()

    def cancel():
        if messagebox.askyesno(
            "退出应用",
            "尚未设置 Admin 密码，确定退出吗？",
            parent=dlg,
        ):
            dlg.destroy()

    ctk.CTkButton(dlg, text="保存密码", width=180, command=do_submit).pack(pady=(4, 8))
    dlg.protocol("WM_DELETE_WINDOW", cancel)
    new_entry.bind("<Return>", lambda _event: confirm_entry.focus_set())
    confirm_entry.bind("<Return>", lambda _event: do_submit())
    dlg.after(50, lambda: new_entry.focus_set())
    parent_root.wait_window(dlg)
    return result["ok"]


def force_change_password_dialog(
    parent_root,
    username,
    display_name,
    old_password="",
    on_changed=None,
):
    """
    首次登录强制改密码。
    返回 True 表示修改成功，False 表示用户关闭对话框（应当退出）。
    
    用 Toplevel 而不是 CTk，因为这是在主程序运行时弹的，不能再起 mainloop。
    """
    dlg = ctk.CTkToplevel(parent_root)
    dlg.title("首次登录 - 修改密码")
    dlg.resizable(False, False)
    dlg.transient(parent_root)

    # 屏幕居中定位（高度 380，避免底部按钮被截）
    _center_on_screen(dlg, 420, 380)
    _apply_dialog_icon(dlg)
    # 把对话框提到最前
    dlg.lift()
    dlg.focus_force()
    dlg.after(50, lambda: dlg.grab_set())

    ctk.CTkLabel(dlg, text=f"欢迎，{display_name or username}！",
                 font=ctk.CTkFont(size=16, weight="bold")).pack(pady=(18, 4))
    ctk.CTkLabel(dlg, text="请设置一个新密码后继续。",
                 font=ctk.CTkFont(size=11), text_color="gray").pack(pady=(0, 14))

    frm = ctk.CTkFrame(dlg)
    frm.pack(padx=30, pady=4, fill="x")

    ctk.CTkLabel(frm, text="新密码（至少 6 位）:").grid(row=0, column=0, sticky="w", padx=12, pady=(10, 2))
    new_var = tk.StringVar()
    new_entry = ctk.CTkEntry(frm, textvariable=new_var, show="*", width=240)
    new_entry.grid(row=1, column=0, padx=12, pady=(0, 8), sticky="ew")

    ctk.CTkLabel(frm, text="再次输入新密码:").grid(row=2, column=0, sticky="w", padx=12, pady=(2, 2))
    confirm_var = tk.StringVar()
    confirm_entry = ctk.CTkEntry(frm, textvariable=confirm_var, show="*", width=240)
    confirm_entry.grid(row=3, column=0, padx=12, pady=(0, 12), sticky="ew")

    frm.grid_columnconfigure(0, weight=1)

    error_var = tk.StringVar()
    ctk.CTkLabel(dlg, textvariable=error_var, text_color="#E74C3C",
                 font=ctk.CTkFont(size=11)).pack(pady=(2, 4))

    result = {"ok": False}

    def do_submit():
        new = new_var.get()
        confirm = confirm_var.get()
        if not new or len(new) < 6:
            error_var.set("❌ 新密码长度至少 6 位")
            return
        if new != confirm:
            error_var.set("❌ 两次输入不一致")
            confirm_var.set("")
            confirm_entry.focus_set()
            return
        if old_password and new == old_password:
            error_var.set("❌ 新密码不能与当前密码相同")
            return

        if old_password:
            ok, msg = change_own_password(username, old_password, new)
        else:
            ok, msg = change_password(username, new)
        if not ok:
            error_var.set(
                f"❌ {sanitize_password_error(msg, operation='forced_password_change')}"
            )
            return

        result["ok"] = True
        if callable(on_changed):
            on_changed(new)
        messagebox.showinfo(
            "修改成功",
            "密码已修改，程序将返回登录界面，请使用新密码登录。",
            parent=dlg,
        )
        dlg.destroy()

    btn = ctk.CTkButton(dlg, text="修改密码并继续", width=200, command=do_submit)
    btn.pack(pady=(4, 6))

    # 禁止关闭（强制改密码）
    def block_close():
        if messagebox.askyesno("退出应用", "未修改密码将退出应用，确定吗？", parent=dlg):
            result["ok"] = False
            dlg.destroy()

    dlg.protocol("WM_DELETE_WINDOW", block_close)

    new_entry.bind("<Return>", lambda e: confirm_entry.focus_set())
    confirm_entry.bind("<Return>", lambda e: do_submit())
    dlg.after(50, lambda: new_entry.focus_set())

    parent_root.wait_window(dlg)
    return result["ok"]


def change_own_password_dialog(parent_root, username, display_name, on_changed=None):
    """
    用户自助改密码对话框（需先输入旧密码）。
    返回 True 表示成功。
    """
    dlg = ctk.CTkToplevel(parent_root)
    dlg.title("修改密码")
    dlg.resizable(False, False)
    dlg.transient(parent_root)

    # 屏幕居中定位（高度 420，避免底部按钮被截）
    _center_on_screen(dlg, 420, 420)
    _apply_dialog_icon(dlg)
    dlg.lift()
    dlg.focus_force()
    dlg.after(50, lambda: dlg.grab_set())

    ctk.CTkLabel(dlg, text=f"修改密码 - {display_name or username}",
                 font=ctk.CTkFont(size=14, weight="bold")).pack(pady=(18, 12))

    frm = ctk.CTkFrame(dlg)
    frm.pack(padx=30, pady=4, fill="x")

    ctk.CTkLabel(frm, text="当前密码:").grid(row=0, column=0, sticky="w", padx=12, pady=(10, 2))
    old_var = tk.StringVar()
    old_entry = ctk.CTkEntry(frm, textvariable=old_var, show="*", width=240)
    old_entry.grid(row=1, column=0, padx=12, pady=(0, 6), sticky="ew")

    ctk.CTkLabel(frm, text="新密码（至少 6 位）:").grid(row=2, column=0, sticky="w", padx=12, pady=(2, 2))
    new_var = tk.StringVar()
    new_entry = ctk.CTkEntry(frm, textvariable=new_var, show="*", width=240)
    new_entry.grid(row=3, column=0, padx=12, pady=(0, 6), sticky="ew")

    ctk.CTkLabel(frm, text="再次输入新密码:").grid(row=4, column=0, sticky="w", padx=12, pady=(2, 2))
    confirm_var = tk.StringVar()
    confirm_entry = ctk.CTkEntry(frm, textvariable=confirm_var, show="*", width=240)
    confirm_entry.grid(row=5, column=0, padx=12, pady=(0, 12), sticky="ew")

    frm.grid_columnconfigure(0, weight=1)

    error_var = tk.StringVar()
    ctk.CTkLabel(dlg, textvariable=error_var, text_color="#E74C3C",
                 font=ctk.CTkFont(size=11)).pack(pady=(2, 4))

    result = {"ok": False}

    def do_submit():
        old = old_var.get()
        new = new_var.get()
        confirm = confirm_var.get()
        if not old:
            error_var.set("❌ 请输入当前密码")
            return
        if not new or len(new) < 6:
            error_var.set("❌ 新密码长度至少 6 位")
            return
        if new != confirm:
            error_var.set("❌ 两次新密码输入不一致")
            return
        if new == old:
            error_var.set("❌ 新密码不能与旧密码相同")
            return

        ok, msg = change_own_password(username, old, new)
        if not ok:
            error_var.set(
                f"❌ {sanitize_password_error(msg, operation='self_password_change')}"
            )
            return

        result["ok"] = True
        if callable(on_changed):
            on_changed(new)
        messagebox.showinfo(
            "成功",
            "密码已修改，程序将返回登录界面，请使用新密码登录。",
            parent=dlg,
        )
        dlg.destroy()

    btns = ctk.CTkFrame(dlg, fg_color="transparent")
    btns.pack(pady=(2, 8))
    ctk.CTkButton(btns, text="确认修改", width=140, command=do_submit).pack(side="left", padx=4)
    ctk.CTkButton(btns, text="取消", width=80, fg_color="gray",
                   command=dlg.destroy).pack(side="left", padx=4)

    old_entry.bind("<Return>", lambda e: new_entry.focus_set())
    new_entry.bind("<Return>", lambda e: confirm_entry.focus_set())
    confirm_entry.bind("<Return>", lambda e: do_submit())
    dlg.after(50, lambda: old_entry.focus_set())

    parent_root.wait_window(dlg)
    return result["ok"]
