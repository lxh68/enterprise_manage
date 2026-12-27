# -*- coding: utf-8 -*-
"""Local account login window for the delivery edition.

Authentication is deliberately limited to the isolated delivery
``users.json``. No cloud auth, login audit or remote business session is
contacted by this module.
"""
import json
import os
import tkinter as tk
from ui import feedback as messagebox

import customtkinter as ctk

from config import DATA_DIR, LOCAL_USER_DIR, is_shared_data_available
from core.auth import (
    ADMIN_USERNAME,
    admin_setup_status,
    ACCOUNT_STORE_WARNING,
    authenticate,
    ensure_default_admins,
)
from ui.input_undo import install_global_undo
from utils.icon_loader import apply_window_icon
from utils.windows_credentials import delete_password, load_password, store_password


SHARED_DATA_REQUIRED_MESSAGE = (
    "共享数据目录不可用，请先登录云图并确认 T 盘已连接后重试。"
)
_LOGIN_PREFS_FILE = os.path.join(LOCAL_USER_DIR, "login_prefs.json")
_LEGACY_LOGIN_PREFS_FILE = os.path.join(DATA_DIR, "login_prefs.json")


def _load_login_prefs():
    prefs = {}
    source = _LOGIN_PREFS_FILE
    try:
        with open(source, "r", encoding="utf-8") as handle:
            loaded = json.load(handle)
        prefs = loaded if isinstance(loaded, dict) else {}
    except Exception:
        try:
            with open(_LEGACY_LOGIN_PREFS_FILE, "r", encoding="utf-8") as handle:
                loaded = json.load(handle)
            prefs = loaded if isinstance(loaded, dict) else {}
            source = _LEGACY_LOGIN_PREFS_FILE
        except Exception:
            return {}

    username = str(prefs.get("username") or "").strip()
    if username:
        prefs["username"] = username
    had_plaintext_password = "password" in prefs
    plaintext = str(prefs.pop("password", "") or "")
    if plaintext and username:
        store_password(username, plaintext)
        prefs["remember_password"] = True
    if username and prefs.get("remember_password"):
        password = load_password(username)
        if password:
            prefs["password"] = password
        else:
            prefs["remember_password"] = False
            prefs["auto_login"] = False
    if source != _LOGIN_PREFS_FILE or had_plaintext_password:
        _save_login_prefs(prefs)
        if source != _LOGIN_PREFS_FILE:
            try:
                os.remove(source)
            except OSError:
                pass
    return prefs


def _save_login_prefs(prefs):
    raw = prefs if isinstance(prefs, dict) else {}
    username = str(raw.get("username") or "").strip()
    password = str(raw.get("password") or "")
    remember = bool(raw.get("remember_password") or raw.get("auto_login"))
    auto = bool(raw.get("auto_login") and remember)
    if username and remember and password:
        if not store_password(username, password):
            remember = auto = False
    elif username and not remember:
        delete_password(username)
    safe = {"username": username} if username else {}
    if remember:
        safe["remember_password"] = True
    if auto:
        safe["auto_login"] = True
    try:
        os.makedirs(LOCAL_USER_DIR, exist_ok=True)
        with open(_LOGIN_PREFS_FILE, "w", encoding="utf-8") as handle:
            json.dump(safe, handle, ensure_ascii=False, indent=2)
    except OSError:
        pass


def _show_login_warning(message):
    win = ctk.CTk()
    install_global_undo(win)
    win.withdraw()
    try:
        win._icon_photo = apply_window_icon(win)
    except Exception:
        pass
    messagebox.showwarning("KulonTool", message, parent=win)
    win.destroy()


def _show_data_directory_warning():
    if os.environ.get('KULONTOOL_CONTROLLED_ROLE') == 'client':
        _show_login_warning('测试数据服务未启动或管理员尚未初始化。请先启动同目录的测试服务控制台；不会读取公司共享盘。')
        return
    _show_login_warning(SHARED_DATA_REQUIRED_MESSAGE)


def _auto_login_countdown(user, seconds=3):
    display = user.get("display_name") or user.get("username", "?")
    result = {"confirmed": True}
    remaining = [seconds]
    win = ctk.CTk()
    install_global_undo(win)
    win.title("自动登录")
    win.geometry("380x200")
    win.resizable(False, False)
    try:
        win._icon_photo = apply_window_icon(win)
    except Exception:
        pass
    frame = ctk.CTkFrame(win)
    frame.pack(fill="both", expand=True, padx=20, pady=20)
    ctk.CTkLabel(frame, text=f"即将以「{display}」自动登录", font=ctk.CTkFont(size=15, weight="bold")).pack(pady=(10, 4))
    countdown = tk.StringVar(value=f"{seconds} 秒后自动进入...")
    ctk.CTkLabel(frame, textvariable=countdown).pack(pady=(0, 12))

    def cancel():
        result["confirmed"] = False
        win.destroy()

    ctk.CTkButton(frame, text="切换账号", width=120, command=cancel).pack()

    def tick():
        remaining[0] -= 1
        if remaining[0] <= 0:
            win.destroy()
        else:
            countdown.set(f"{remaining[0]} 秒后自动进入...")
            win.after(1000, tick)

    win.protocol("WM_DELETE_WINDOW", cancel)
    win.after(1000, tick)
    win.mainloop()
    return result["confirmed"]


def show_login_window(*, initial_credentials=None):
    """Show the local login window and return the authenticated user."""
    if not is_shared_data_available():
        _show_data_directory_warning()
        return None
    if not ensure_default_admins():
        _show_login_warning(ACCOUNT_STORE_WARNING)
        return None
    setup_status = admin_setup_status()
    if setup_status == "error":
        _show_login_warning(ACCOUNT_STORE_WARNING)
        return None
    if setup_status == "pending":
        from ui.password_dialogs import setup_admin_password_dialog

        bootstrap_root = ctk.CTk()
        install_global_undo(bootstrap_root)
        bootstrap_root.withdraw()
        try:
            bootstrap_root._icon_photo = apply_window_icon(bootstrap_root)
        except Exception:
            pass
        initialized = setup_admin_password_dialog(bootstrap_root)
        bootstrap_root.destroy()
        if not initialized:
            return None
        # A machine may still hold credentials from an older installation.
        # Never let them participate in the first login after bootstrap.
        delete_password(ADMIN_USERNAME)
        _save_login_prefs({})

    if initial_credentials is None:
        prefs = _load_login_prefs()
    else:
        name, secret = initial_credentials
        prefs = {"username": name, "password": secret}
    if prefs.get("auto_login") and prefs.get("username") and prefs.get("password"):
        user, _message = authenticate(prefs["username"], prefs["password"])
        if user is not None and _auto_login_countdown(user):
            user["_login_password"] = prefs["password"]
            return user
        prefs["auto_login"] = False
        _save_login_prefs(prefs)

    win = ctk.CTk()
    install_global_undo(win)
    win.title("KULON Tool - 登录")
    win.geometry("460x440")
    win.resizable(False, False)
    win.update_idletasks()
    win.geometry(f"460x440+{(win.winfo_screenwidth()-460)//2}+{(win.winfo_screenheight()-440)//2}")
    try:
        win._icon_photo = apply_window_icon(win)
    except Exception:
        pass

    result = {"user": None}
    title = ctk.CTkFrame(win, fg_color="transparent")
    title.pack(pady=(24, 8))
    ctk.CTkLabel(title, text="KULON Tool", font=ctk.CTkFont(size=24, weight="bold")).pack()
    ctk.CTkLabel(title, text="AI 驱动外贸协同提效", font=ctk.CTkFont(size=14, weight="bold")).pack(pady=(6, 0))

    form = ctk.CTkFrame(win)
    form.pack(padx=40, pady=10, fill="x")
    username = tk.StringVar(value=str(prefs.get("username") or ADMIN_USERNAME))
    password = tk.StringVar(value=str(prefs.get("password") or ""))
    ctk.CTkLabel(form, text="用户名").grid(row=0, column=0, sticky="w", padx=14, pady=(14, 4))
    user_entry = ctk.CTkEntry(
        form,
        textvariable=username,
        width=240,
    )
    user_entry.grid(row=1, column=0, padx=14, pady=(0, 8), sticky="ew")
    ctk.CTkLabel(form, text="密码").grid(row=2, column=0, sticky="w", padx=14, pady=(2, 4))
    pwd_entry = ctk.CTkEntry(form, textvariable=password, show="*", width=240)
    pwd_entry.grid(row=3, column=0, padx=14, pady=(0, 14), sticky="ew")
    form.grid_columnconfigure(0, weight=1)

    options = ctk.CTkFrame(form, fg_color="transparent")
    options.grid(row=4, column=0, sticky="w", padx=14, pady=(0, 10))
    remember = tk.BooleanVar(value=bool(prefs.get("username")))
    remember_password = tk.BooleanVar(value=bool(prefs.get("remember_password")))
    auto_login = tk.BooleanVar(value=bool(prefs.get("auto_login")))
    ctk.CTkCheckBox(options, text="记住账号", variable=remember).pack(side="left", padx=(0, 12))
    ctk.CTkCheckBox(options, text="记住密码", variable=remember_password).pack(side="left", padx=(0, 12))
    ctk.CTkCheckBox(options, text="自动登录", variable=auto_login).pack(side="left")

    error = tk.StringVar(value="")
    ctk.CTkLabel(win, text="", textvariable=error, text_color="#E74C3C").pack(pady=(0, 8))
    buttons = ctk.CTkFrame(win, fg_color="transparent")
    buttons.pack(pady=(2, 10))

    def do_login():
        name = username.get().strip()
        secret = password.get()
        if not name or not secret:
            error.set("请输入用户名和密码")
            return
        user, message = authenticate(name, secret)
        if user is None:
            error.set(f"❌ {message}")
            password.set("")
            pwd_entry.focus_set()
            return
        new_prefs = {}
        if remember.get() or remember_password.get() or auto_login.get():
            new_prefs["username"] = name
        if remember_password.get() or auto_login.get():
            new_prefs.update({"password": secret, "remember_password": True})
        if auto_login.get():
            new_prefs["auto_login"] = True
        _save_login_prefs(new_prefs)
        user["_login_password"] = secret
        result["user"] = user
        win.destroy()

    def cancel():
        if messagebox.askyesno("退出", "确定要退出吗？", parent=win):
            win.destroy()

    ctk.CTkButton(buttons, text="登录", width=160, command=do_login).pack()
    from ui.components import secondary_ctk_button
    secondary_ctk_button(buttons, text="退出", width=160, command=cancel).pack(pady=(8, 0))
    win.protocol("WM_DELETE_WINDOW", cancel)
    pwd_entry.focus_set()
    win.mainloop()
    return result["user"]
