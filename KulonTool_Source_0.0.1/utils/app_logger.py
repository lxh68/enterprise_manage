# -*- coding: utf-8 -*-
"""统一日志设施（桌面端）。

此前桌面端无日志，关键路径用 `except: pass` 静默吞异常，出问题毫无线索
（查图片 bug 时被迫临时加 print）。本模块提供一个进程级 logger，关键路径的
except 至少 `log.exception(...)` 记一行，便于事后排查。

设计要点：
- 日志写到 %LOCALAPPDATA%\\KulonToolDelivery\\logs\\，与完整版隔离。
- 轮转（2MB×3），防止无限增长。
- **日志自身绝不拖垮 app**：配置失败时退化为控制台/空处理器，不抛异常。
- `get_logger()` 幂等：多次调用只配置一次。
"""
import faulthandler
import logging
import os
from logging.handlers import RotatingFileHandler

_LOGGER_NAME = "kulontool"
_configured = False
_fatal_log_handle = None


def _log_dir():
    # 延迟 import，避免与 config 的循环依赖（config 也可能用到日志）
    try:
        from config import LOCAL_USER_DIR
        base = LOCAL_USER_DIR
    except Exception:
        base = os.path.join(
            os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
            "KulonToolDelivery",
        )
    return os.path.join(base, "logs")


def _configure():
    global _configured
    if _configured:
        return
    logger = logging.getLogger(_LOGGER_NAME)
    logger.setLevel(logging.INFO)
    logger.propagate = False

    fmt = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # 文件处理器（失败不影响 app）
    try:
        d = _log_dir()
        os.makedirs(d, exist_ok=True)
        fh = RotatingFileHandler(
            os.path.join(d, "kulontool.log"),
            maxBytes=2 * 1024 * 1024, backupCount=3, encoding="utf-8",
        )
        fh.setFormatter(fmt)
        logger.addHandler(fh)
    except Exception:
        pass

    # 控制台处理器（开发期可见；打包后 console=False 时无害）
    try:
        sh = logging.StreamHandler()
        sh.setFormatter(fmt)
        logger.addHandler(sh)
    except Exception:
        pass

    # 兜底：一个 handler 都没配上时挂 NullHandler，避免 "No handlers" 警告
    if not logger.handlers:
        logger.addHandler(logging.NullHandler())

    _configured = True


def get_logger(name=None):
    """返回进程级 logger。name 作为子 logger 名（便于定位来源），不传则用根名。"""
    _configure()
    base = logging.getLogger(_LOGGER_NAME)
    if name:
        child = base.getChild(str(name))
        child.setLevel(logging.INFO)
        return child
    return base


def enable_fatal_logging():
    """Persist native/Python fatal traces without making startup depend on it."""
    global _fatal_log_handle
    if _fatal_log_handle is not None:
        return getattr(_fatal_log_handle, "name", "")
    try:
        directory = _log_dir()
        os.makedirs(directory, exist_ok=True)
        path = os.path.join(directory, "fatal.log")
        handle = open(path, "ab", buffering=0)
        faulthandler.enable(file=handle, all_threads=True)
        _fatal_log_handle = handle
        return path
    except Exception:
        return ""
