# -*- coding: utf-8 -*-
from types import MethodType, SimpleNamespace

import pytest

from ui import main_window


def _app(tmp_path, monkeypatch):
    app = SimpleNamespace(root=SimpleNamespace(), output_dir="")
    app._choose_output_directory = MethodType(main_window.InvoiceApp._choose_output_directory, app)
    app._ensure_output_dir_selected = MethodType(main_window.InvoiceApp._ensure_output_dir_selected, app)
    app.change_output_dir_action = MethodType(main_window.InvoiceApp.change_output_dir_action, app)
    app._set_output_dir = lambda directory: directory
    monkeypatch.setattr(main_window.messagebox, "showerror", lambda *args, **kwargs: None)
    return app


def test_directory_dialog_success_passes_parent_and_initialdir(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    app.output_dir = str(tmp_path)
    seen = {}

    def askdirectory(**kwargs):
        seen.update(kwargs)
        return str(tmp_path / "output")

    monkeypatch.setattr(main_window.filedialog, "askdirectory", askdirectory)
    assert app._choose_output_directory("选择目录") == str(tmp_path / "output")
    assert seen["parent"] is app.root
    assert seen["initialdir"] == str(tmp_path)


def test_directory_dialog_cancel_is_safe(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    monkeypatch.setattr(main_window.filedialog, "askdirectory", lambda **kwargs: "")
    assert app.change_output_dir_action() is None
    assert app._ensure_output_dir_selected() is False


def test_directory_dialog_com_failure_is_caught(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    errors = []
    monkeypatch.setattr(main_window.messagebox, "showerror", lambda *args, **kwargs: errors.append(args))

    def fail(**kwargs):
        raise OSError("COM call failed: 0x8001010d")

    monkeypatch.setattr(main_window.filedialog, "askdirectory", fail)
    assert app.change_output_dir_action() is None
    assert len(errors) == 1
    assert "程序不会关闭" in errors[0][1]


def test_existing_output_directory_skips_dialog(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    app.output_dir = str(tmp_path)
    monkeypatch.setattr(main_window.filedialog, "askdirectory", lambda **kwargs: pytest.fail("不应弹窗"))
    assert app._ensure_output_dir_selected() is True
