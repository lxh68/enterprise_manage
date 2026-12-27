# -*- coding: utf-8 -*-
"""Bring an already-running KulonTool window to the foreground on Windows.

This is used only after the single-instance mutex reports an existing process.
It deliberately matches the application's own window titles and never injects
input or changes another application's state.
"""
from __future__ import annotations

import ctypes
import os

_WINDOW_TITLE_PREFIXES = ("KULON Tool", "Kulon Tool")
_SW_RESTORE = 9


def activate_existing_window(api=None):
    """Restore and activate the existing KulonTool window; return success."""
    if os.name != "nt":
        return False
    if api is None:
        api = ctypes.windll.user32

    from ctypes import wintypes

    EnumWindowsProc = ctypes.WINFUNCTYPE(
        wintypes.BOOL, wintypes.HWND, wintypes.LPARAM
    )
    matches = []

    def collect(hwnd, _lparam):
        try:
            length = api.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            buffer = ctypes.create_unicode_buffer(length + 1)
            api.GetWindowTextW(hwnd, buffer, length + 1)
            title = buffer.value or ""
        except Exception:
            return True
        if any(title.casefold().startswith(prefix.casefold())
               for prefix in _WINDOW_TITLE_PREFIXES):
            matches.append(hwnd)
        return True

    try:
        api.EnumWindows(EnumWindowsProc(collect), 0)
    except Exception:
        return False

    for hwnd in matches:
        try:
            api.ShowWindow(hwnd, _SW_RESTORE)
            api.BringWindowToTop(hwnd)
            api.SetForegroundWindow(hwnd)
            return True
        except Exception:
            continue
    return False
