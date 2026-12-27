# -*- coding: utf-8 -*-
"""Small native Windows notification-area controller for KulonTool."""

from __future__ import annotations

import os
import threading
from typing import Callable, Optional
from utils.app_logger import get_logger

log = get_logger('tray')


class SystemTray:
    """Own a notification-area icon without blocking Tk's main loop.

    The Windows message pump runs on a daemon thread.  Menu actions are
    marshalled back to Tk through the callbacks supplied by ``InvoiceApp``.
    On non-Windows platforms, or when pywin32 is unavailable, ``start``
    returns ``False`` so the caller can use the normal window fallback.
    """

    def __init__(
        self,
        icon_path: str,
        *,
        on_restore: Callable[[], None],
        on_exit: Callable[[], None],
        tooltip: str = "KulonTool",
    ):
        self.icon_path = os.path.abspath(str(icon_path or ""))
        self.on_restore = on_restore
        self.on_exit = on_exit
        self.tooltip = str(tooltip or "KulonTool")[:127]
        self._thread: Optional[threading.Thread] = None
        self._ready = threading.Event()
        self._stop_requested = threading.Event()
        self._lifecycle_lock = threading.RLock()
        self._started = False
        self._hwnd = None
        self._win32 = None

    @property
    def started(self) -> bool:
        return (not self._stop_requested.is_set() and self._started
                and self._thread is not None and self._thread.is_alive())

    def start(self, timeout: float = 2.0) -> bool:
        with self._lifecycle_lock:
            if self.started:
                return True
            # A timed-out/stopping worker must finish before another can reuse
            # the events and native handles on this controller.
            if self._thread is not None and self._thread.is_alive():
                return False
            if os.name != "nt" or not os.path.isfile(self.icon_path):
                return False
            self._ready.clear()
            self._stop_requested.clear()
            self._thread = threading.Thread(target=self._run, name="kulontool-system-tray", daemon=True)
            try:
                self._thread.start()
            except RuntimeError:
                log.exception('Unable to start tray worker')
                self._stop_requested.set()
                self._thread = None
                return False
            if not self._ready.wait(max(0.0, float(timeout))) or not self.started:
                self.stop(timeout=0)
                return False
            return True

    def stop(self, timeout: float = 1.5) -> None:
        with self._lifecycle_lock:
            self._stop_requested.set()
            self._started = False
            hwnd, native = self._hwnd, self._win32
            if hwnd is not None and native is not None:
                try:
                    native[0].PostMessage(hwnd, native[1].WM_CLOSE, 0, 0)
                except Exception:
                    log.debug('Tray close message failed', exc_info=True)
            thread = self._thread
            if thread is not None and thread is not threading.current_thread():
                thread.join(max(0.0, float(timeout)))
            if thread is None or not thread.is_alive():
                self._thread = None

    def _dispatch(self, callback: Callable[[], None]) -> None:
        if self._stop_requested.is_set():
            return
        try:
            callback()
        except Exception:
            # Tk owns the UI callback and is responsible for logging failures.
            pass

    def _run(self) -> None:
        try:
            import win32api
            import win32con
            import win32gui
        except Exception:
            log.warning('Tray backend unavailable; window fallback required')
            self._ready.set()
            return

        if self._stop_requested.is_set():
            self._ready.set()
            return
        self._win32 = (win32gui, win32con, win32api)
        callback_message = win32con.WM_USER + 101
        taskbar_created = None
        menu_restore = 1001
        menu_exit = 1002
        class_name = f"KulonToolTray_{os.getpid()}_{id(self)}"
        hwnd = hicon = atom = None
        icon_added = False

        def remove_icon(window):
            nonlocal icon_added
            if icon_added:
                try:
                    win32gui.Shell_NotifyIcon(win32gui.NIM_DELETE, (window, 0))
                except Exception:
                    log.debug('Tray icon deletion failed', exc_info=True)
                icon_added = False

        def wnd_proc(hwnd, message, wparam, lparam):
            if taskbar_created is not None and message == taskbar_created:
                # Explorer discarded notification icons. Restore Tk rather
                # than leave a hidden window with no working restore icon.
                self._dispatch(self.on_restore)
                self._started = False
                win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
                return 0
            if message == callback_message:
                if lparam in (win32con.WM_LBUTTONUP, win32con.WM_LBUTTONDBLCLK):
                    self._dispatch(self.on_restore)
                elif lparam == win32con.WM_RBUTTONUP:
                    self._show_menu(hwnd, win32gui, win32con, menu_restore, menu_exit)
                return 0
            if message == win32con.WM_COMMAND:
                command = int(wparam) & 0xFFFF
                if command == menu_restore:
                    self._dispatch(self.on_restore)
                elif command == menu_exit:
                    self._dispatch(self.on_exit)
                return 0
            if message == win32con.WM_DESTROY:
                remove_icon(hwnd)
                win32gui.PostQuitMessage(0)
                return 0
            return win32gui.DefWindowProc(hwnd, message, wparam, lparam)

        try:
            taskbar_created = win32gui.RegisterWindowMessage('TaskbarCreated')
            if not taskbar_created:
                raise OSError('Cannot monitor notification-area restart')
            wnd_class = win32gui.WNDCLASS()
            wnd_class.hInstance = win32api.GetModuleHandle(None)
            wnd_class.lpszClassName = class_name
            wnd_class.lpfnWndProc = wnd_proc
            atom = win32gui.RegisterClass(wnd_class)
            if self._stop_requested.is_set():
                return
            hwnd = win32gui.CreateWindowEx(
                0,
                atom,
                class_name,
                0,
                0,
                0,
                0,
                0,
                0,
                0,
                wnd_class.hInstance,
                None,
            )
            self._hwnd = hwnd
            if self._stop_requested.is_set():
                return
            hicon = win32gui.LoadImage(
                0,
                self.icon_path,
                win32con.IMAGE_ICON,
                16,
                16,
                win32con.LR_LOADFROMFILE,
            )
            if not hwnd or not hicon:
                raise OSError('Native tray window/icon creation failed')
            if self._stop_requested.is_set():
                return
            flags = win32gui.NIF_ICON | win32gui.NIF_MESSAGE | win32gui.NIF_TIP
            win32gui.Shell_NotifyIcon(
                win32gui.NIM_ADD,
                (hwnd, 0, flags, callback_message, hicon, self.tooltip),
            )
            icon_added = True
            if self._stop_requested.is_set():
                return
            self._started = True
            self._ready.set()
            win32gui.PumpMessages()
        except Exception:
            log.exception('Tray initialization or message pump failed')
        finally:
            self._started = False
            self._hwnd = None
            remove_icon(hwnd)
            if hwnd:
                try:
                    win32gui.DestroyWindow(hwnd)
                except Exception:
                    pass  # WM_CLOSE may already have destroyed it.
            if hicon:
                try:
                    win32gui.DestroyIcon(hicon)
                except Exception:
                    log.debug('Tray icon resource cleanup failed', exc_info=True)
            if atom:
                try:
                    win32gui.UnregisterClass(class_name, win32api.GetModuleHandle(None))
                except Exception:
                    log.debug('Tray window class cleanup failed', exc_info=True)
            self._win32 = None
            self._ready.set()

    @staticmethod
    def _show_menu(hwnd, win32gui, win32con, menu_restore: int, menu_exit: int) -> None:
        menu = win32gui.CreatePopupMenu()
        try:
            win32gui.AppendMenu(menu, win32con.MF_STRING, menu_restore, "打开 KulonTool")
            win32gui.AppendMenu(menu, win32con.MF_STRING, menu_exit, "退出 KulonTool")
            _x, _y = win32gui.GetCursorPos()
            win32gui.SetForegroundWindow(hwnd)
            win32gui.TrackPopupMenu(menu, win32con.TPM_RIGHTBUTTON, _x, _y, 0, hwnd, None)
            win32gui.PostMessage(hwnd, win32con.WM_NULL, 0, 0)
        finally:
            win32gui.DestroyMenu(menu)
