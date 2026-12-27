import sys
import ctypes
import threading
import traceback

# 日志必须先于 tkinter、customtkinter 和所有界面模块初始化。
# 否则启动早期 import 失败时，fatal.log / kulontool.log 仍是空文件。
from utils.app_logger import enable_fatal_logging, get_logger
from utils.window_activation import activate_existing_window
from version import APP_VERSION

log = get_logger("main")
enable_fatal_logging()
log.info("应用启动：version=%s python=%s", APP_VERSION, sys.version.split()[0])

import tkinter as tk
import customtkinter as ctk
from ui.theme_setup import setup_appearance, configure_ttk_dark_style, configure_ttk_light_style
from ui.main_window import InvoiceApp
from ui.login_window import show_login_window
from utils.data_handler import load_json_data
from utils.icon_loader import apply_window_icon, set_app_user_model_id
from config import CONFIG_FILE, DEFAULT_CONFIG, load_user_settings

log.info("应用模块加载完成")

# 必须在创建任何 tk/customtkinter 窗口之前调用，让 Windows 任务栏识别为独立应用
set_app_user_model_id("KULON.Tool")

# 单实例互斥锁：同一台电脑只允许运行一个 KulonTool
import os
_MUTEX_NAME = (r"Local\KulonTool_ControlledTest_Client_v1" if os.environ.get('KULONTOOL_CONTROLLED_ROLE') == 'client'
               else r"Global\KulonTool_SingleInstance_v0.0.1")
_local_dev_instance = os.environ.get('KULONTOOL_LOCAL_DEV_INSTANCE')
if (os.environ.get('KULONTOOL_CONTROLLED_ROLE') == 'client'
        and os.environ.get('KULONTOOL_CLIENT_EDITION') == 'test'
        and _local_dev_instance in ('logistics', 'logistics-sales', 'logistics-buyer')):
    _MUTEX_NAME = r'Local\KulonTool_ControlledTest_Client_Logistics'
    if _local_dev_instance in ('logistics-sales', 'logistics-buyer'):
        if os.environ.get('KULONTOOL_SERVICE_URL') != 'http://127.0.0.1:18767':
            raise ValueError('物流角色客户端只连接本机物流联调服务')
        _MUTEX_NAME += '_' + _local_dev_instance.removeprefix('logistics-')
if os.environ.get('KULONTOOL_CONTROLLED_ROLE') == 'client' and os.environ.get('KULONTOOL_CLIENT_EDITION') == 'server':
    from controlled.client_settings import scope
    _MUTEX_NAME = r'Local\KulonTool_ServerClient_v1_' + scope(os.environ['KULONTOOL_SERVICE_URL'])
_single_instance_mutex = ctypes.windll.kernel32.CreateMutexW(None, False, _MUTEX_NAME)
if ctypes.windll.kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
    try:
        activated = activate_existing_window()
    except Exception:
        log.exception('Activating the existing KulonTool window failed')
        activated = False
    if activated:
        log.info('检测到已有实例，已恢复原窗口并退出本次启动')
        sys.exit(0)
    ctypes.windll.user32.MessageBoxW(
        0,
        "KulonTool 已在后台运行。\n\n"
        "若看不到主窗口，请在 Windows 右下角系统托盘找到 KulonTool 图标，\n"
        "右键选择「打开 KulonTool」恢复，或选择「退出 KulonTool」彻底关闭。",
        "KULON Tool",
        0x30,
    )
    sys.exit(0)


def _install_global_exception_hooks(root):
    """覆盖 Tk、主线程和后台线程异常处理器，确保未捕获异常写入日志。"""
    def _tk_exception(exc_type, exc_value, exc_tb):
        log.error("未捕获异常(Tkinter回调):\n%s",
                  "".join(traceback.format_exception(exc_type, exc_value, exc_tb)))

    def _global_exception(exc_type, exc_value, exc_tb):
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_tb)
            return
        log.error("未捕获异常(主线程):\n%s",
                  "".join(traceback.format_exception(exc_type, exc_value, exc_tb)))

    def _thread_exception(args):
        if args.exc_type is SystemExit:
            return
        log.error(
            "未捕获异常(后台线程 %s):\n%s",
            getattr(args.thread, "name", "unknown"),
            "".join(traceback.format_exception(
                args.exc_type, args.exc_value, args.exc_traceback
            )),
        )

    root.report_callback_exception = _tk_exception
    sys.excepthook = _global_exception
    if hasattr(threading, "excepthook"):
        threading.excepthook = _thread_exception


def _load_theme_settings():
    """优先从本地 user_settings.json 读取主题；回退到共享 config.json。"""
    user_st = load_user_settings()
    theme = user_st.get("theme_settings")
    if not theme:
        cfg = load_json_data(CONFIG_FILE, DEFAULT_CONFIG)
        theme = cfg.get("theme_settings") or {}
    mode = theme.get("appearance_mode", "dark")
    color = theme.get("color_theme", "kulon")
    if mode not in ("light", "dark", "system"):
        mode = "dark"
    from ui.theme_setup import THEME_OPTIONS
    if color not in {value for _, value in THEME_OPTIONS}:
        color = "kulon"
    return mode, color


def _run_main_app(current_user):
    """启动主应用窗口，返回 (是否重新登录, 是否原地重启)"""
    mode, color = _load_theme_settings()
    setup_appearance(mode=mode, color_theme=color)
    root = ctk.CTk()
    if ctk.get_appearance_mode() == "Light":
        configure_ttk_light_style(root)
    else:
        configure_ttk_dark_style(root)
    root._app_icon_photo = apply_window_icon(root)
    username = str((current_user or {}).get("username") or "").strip()
    display_name = str((current_user or {}).get("display_name") or username).strip()
    try:
        app = InvoiceApp(root, current_user=current_user)
        _install_global_exception_hooks(root)
        root.mainloop()
    except BaseException:
        raise
    return getattr(app, "_request_relogin", False), getattr(app, "_request_restart", False)


def main(*, initial_credentials=None):
    # 主流程：登录 → 启动主窗口 → 用户点"登出"回到登录；保存主题/Tab 偏好后“原地重启”则
    # 复用当前用户重建主窗口（同一进程内，避免与单实例锁冲突）。
    current_user = None
    while True:
        # 1. 先加载主题，让登录窗口风格也跟随
        mode, color = _load_theme_settings()
        setup_appearance(mode=mode, color_theme=color)
        # 2. 需要登录时弹登录窗口；“原地重启”时复用当前用户，跳过登录
        if current_user is None:
            current_user = show_login_window(initial_credentials=initial_credentials)
            initial_credentials = None
            if current_user is None:
                sys.exit(0)

        if os.environ.get('KULONTOOL_CONTROLLED_ROLE') == 'client' and current_user.get('must_change_password'):
            from controlled.password_gate import complete_password_change
            if not complete_password_change(current_user):
                sys.exit(0)
            current_user = None
            continue

        # 3. 启动主应用
        relogin, restart = _run_main_app(current_user)
        if relogin:
            if os.environ.get('KULONTOOL_CONTROLLED_ROLE') == 'client':
                from controlled.client import get_client
                get_client().logout()
            current_user = None  # 回到登录窗口
            continue
        if restart:
            continue  # 复用当前用户重建主窗口（重新读取主题/Tab 偏好）
        break  # 正常关闭，退出


if __name__ == "__main__":
    main()
