# -*- coding: utf-8 -*-
"""
应用图标加载与管理。
- 支持 .ico 和 .png 两种格式（优先 .ico，更适合 Windows 标题栏）
- 同时设置窗口标题栏图标和任务栏图标
- 提供 PNG → ICO 自动转换（首次启动且只有 PNG 时）
"""
import os
import tkinter as tk
from typing import Optional

from config import APP_ICON_ICO, APP_ICON_PNG, ASSETS_DIR, ICON_LOGO_DIR


def ensure_assets_dir():
    """确保 assets 与图标子目录存在"""
    os.makedirs(ASSETS_DIR, exist_ok=True)
    os.makedirs(ICON_LOGO_DIR, exist_ok=True)


def set_app_user_model_id(app_id: str = "KULON.Tool.1.0"):
    """Windows 专用：设置 AppUserModelID，让任务栏把进程识别为独立应用，
    而不是与 python.exe 共用图标。必须在创建窗口前调用。"""
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
    except Exception:
        pass


def auto_convert_png_to_ico() -> bool:
    """
    若 ICO 文件不存在但 PNG 存在，则自动从 PNG 生成 ICO。
    返回 True 表示 ICO 文件可用。
    """
    if os.path.isfile(APP_ICON_ICO):
        return True
    if not os.path.isfile(APP_ICON_PNG):
        return False
    try:
        from PIL import Image
        with Image.open(APP_ICON_PNG) as img:
            # 多尺寸 ICO 提升 Windows 显示效果
            sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
            img.save(APP_ICON_ICO, format="ICO", sizes=sizes)
        return True
    except Exception as e:
        print(f"[icon] PNG→ICO 转换失败: {e}")
        return False


def apply_window_icon(root: tk.Tk) -> Optional[object]:
    """
    给窗口设置图标。返回 PhotoImage 引用以防止 GC。
    """
    ensure_assets_dir()
    auto_convert_png_to_ico()

    # 1. 设置 ICO（窗口标题栏 + 任务栏）
    if os.path.isfile(APP_ICON_ICO):
        try:
            root.iconbitmap(APP_ICON_ICO)
        except Exception:
            pass

    # 2. 同时设置 PNG 为 iconphoto（兼容深色标题栏 + 跨平台）
    if os.path.isfile(APP_ICON_PNG):
        try:
            from PIL import Image, ImageTk
            with Image.open(APP_ICON_PNG) as img:
                img = img.convert("RGBA")
                photo = ImageTk.PhotoImage(img)
                root.iconphoto(True, photo)
                return photo
        except Exception as e:
            print(f"[icon] 加载 PNG 图标失败: {e}")
    return None


def load_logo_image(max_size=(40, 40)):
    """
    加载 Logo 图片（用于在 UI 中显示，比如左上角）。
    返回 customtkinter 的 CTkImage 或 None。
    """
    if not os.path.isfile(APP_ICON_PNG):
        return None
    try:
        import customtkinter as ctk
        from PIL import Image
        with Image.open(APP_ICON_PNG) as img:
            img_rgba = img.convert("RGBA")
            # 等比缩放
            iw, ih = img_rgba.size
            ratio = min(max_size[0] / iw, max_size[1] / ih)
            target = (max(1, int(iw * ratio)), max(1, int(ih * ratio)))
            return ctk.CTkImage(light_image=img_rgba, dark_image=img_rgba, size=target)
    except Exception as e:
        print(f"[icon] 加载 Logo 失败: {e}")
        return None
