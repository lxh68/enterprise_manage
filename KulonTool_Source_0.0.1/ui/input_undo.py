"""Application-wide Ctrl+Z support for Tk input widgets.

Tk's :class:`Text` widget has an undo stack, while ``Entry`` and ttk's entry
widgets do not.  This module installs interpreter-wide class bindings so
widgets created by the main window, dialogs, and dynamically-created table
rows all get the same behavior without each component having to remember to
bind Ctrl+Z.
"""

from __future__ import annotations

import tkinter as tk
from typing import Any


_MARKER = "::kulontool_input_undo_installed"
_ENTRY_STATE: dict[str, tuple[Any, list[str]]] = {}


def _widget_key(widget: Any) -> str:
    try:
        return str(widget)
    except Exception:
        return ""


def _read_entry(widget: Any) -> str | None:
    try:
        return str(widget.get())
    except (AttributeError, RuntimeError, tk.TclError):
        return None


def _entry_focus_in(event):
    widget = event.widget
    value = _read_entry(widget)
    if value is None:
        return
    key = _widget_key(widget)
    if key:
        state = _ENTRY_STATE.get(key)
        previous = getattr(widget, "_kulon_undo_last", None)
        if state is None or state[0] is not widget or previous != value:
            # A programmatic .set() changes the current value without a
            # key-release event; treat that as a new editing baseline.
            _ENTRY_STATE[key] = (widget, [])
        try:
            setattr(widget, "_kulon_undo_last", value)
        except Exception:
            pass


def _entry_changed(event):
    widget = event.widget
    value = _read_entry(widget)
    if value is None:
        return
    key = _widget_key(widget)
    if not key:
        return
    state = _ENTRY_STATE.get(key)
    if state is None or state[0] is not widget:
        _ENTRY_STATE[key] = (widget, [])
        return
    _widget, history = state
    previous = getattr(widget, "_kulon_undo_last", None)
    if previous is None:
        # Tk widgets do not allow arbitrary Python attributes in all builds;
        # initialize the snapshot in the side table instead.
        previous = value
    if value != previous:
        history.append(str(previous))
        # Keep the stack bounded; a single input should not grow memory for an
        # accidental key-hold or a long pasted value.
        del history[:-100]
    _ENTRY_STATE[key] = (widget, history)
    try:
        setattr(widget, "_kulon_undo_last", value)
    except Exception:
        pass


def _entry_undo(event):
    widget = event.widget
    key = _widget_key(widget)
    state = _ENTRY_STATE.get(key)
    if state is None or state[0] is not widget:
        return "break"
    _widget, history = state
    if not history:
        return "break"
    value = history.pop()
    try:
        state_name = str(widget.cget("state"))
    except Exception:
        state_name = "normal"
    if state_name == "disabled":
        return "break"
    if state_name == "readonly":
        try:
            widget_class = str(widget.winfo_class())
        except Exception:
            widget_class = ""
        # A readonly ttk.Combobox represents a selectable input.  Readonly
        # entries used for calculated/display-only values must stay immutable.
        if widget_class != "TCombobox":
            return "break"
    try:
        if state_name == "readonly":
            widget.configure(state="normal")
        widget.delete(0, tk.END)
        widget.insert(0, value)
        if state_name == "readonly":
            widget.configure(state="readonly")
        setattr(widget, "_kulon_undo_last", value)
    except (AttributeError, RuntimeError, tk.TclError):
        return "break"
    return "break"


def _entry_select_all(event):
    """Select the complete value in an Entry/Combobox editor."""
    widget = event.widget
    try:
        state_name = str(widget.cget("state"))
    except Exception:
        state_name = "normal"
    if state_name == "disabled":
        return "break"
    try:
        # ttk.Combobox and CTkEntry's internal Entry both expose this method.
        widget.selection_range(0, tk.END)
        widget.icursor(tk.END)
    except (AttributeError, RuntimeError, tk.TclError):
        try:
            widget.select_range(0, tk.END)
            widget.icursor(tk.END)
        except (AttributeError, RuntimeError, tk.TclError):
            pass
    return "break"


def _text_focus_in(event):
    widget = event.widget
    try:
        # Existing Text widgets remain editable/read-only as configured; undo
        # options can be enabled even while a widget is disabled.
        widget.configure(undo=True, autoseparators=True, maxundo=100)
    except (AttributeError, RuntimeError, tk.TclError):
        pass


def _text_undo(event):
    widget = event.widget
    try:
        widget.edit("undo")
    except (AttributeError, RuntimeError, tk.TclError):
        pass
    return "break"


def _text_select_all(event):
    widget = event.widget
    try:
        widget.tag_add("sel", "1.0", "end-1c")
        widget.mark_set("insert", "end-1c")
        widget.see("insert")
    except (AttributeError, RuntimeError, tk.TclError):
        pass
    return "break"


def install_global_undo(root: Any) -> None:
    """Install Ctrl+Z class bindings once per Tcl interpreter.

    ``bind_class`` is interpreter-wide, which also covers child Toplevel
    dialogs.  The Tcl marker prevents a login-window install followed by the
    main-window install from registering duplicate callbacks.
    """
    if root is None:
        return
    try:
        installed = root.tk.call("info", "exists", _MARKER)
    except Exception:
        return
    if installed:
        return

    # Entry-like widgets have no native undo stack.  Their focus/release
    # snapshots support typing, paste, cut, and readonly combobox choices.
    for class_name in ("Entry", "TEntry", "TCombobox", "Spinbox", "TSpinbox"):
        try:
            root.bind_class(class_name, "<FocusIn>", _entry_focus_in, add="+")
            root.bind_class(class_name, "<KeyRelease>", _entry_changed, add="+")
            root.bind_class(class_name, "<<ComboboxSelected>>", _entry_changed, add="+")
            root.bind_class(class_name, "<<Paste>>", _entry_changed, add="+")
            root.bind_class(class_name, "<<Cut>>", _entry_changed, add="+")
            root.bind_class(class_name, "<<Clear>>", _entry_changed, add="+")
            root.bind_class(class_name, "<Control-Key-z>", _entry_undo, add="+")
            root.bind_class(class_name, "<Control-Key-Z>", _entry_undo, add="+")
            root.bind_class(class_name, "<Control-Key-a>", _entry_select_all, add="+")
            root.bind_class(class_name, "<Control-Key-A>", _entry_select_all, add="+")
        except (AttributeError, RuntimeError, tk.TclError):
            continue

    # Text and CTkTextbox's internal tk.Text both use the native undo stack.
    try:
        root.bind_class("Text", "<FocusIn>", _text_focus_in, add="+")
        root.bind_class("Text", "<Control-Key-z>", _text_undo, add="+")
        root.bind_class("Text", "<Control-Key-Z>", _text_undo, add="+")
        root.bind_class("Text", "<Control-Key-a>", _text_select_all, add="+")
        root.bind_class("Text", "<Control-Key-A>", _text_select_all, add="+")
    except (AttributeError, RuntimeError, tk.TclError):
        pass
    try:
        root.tk.call("set", _MARKER, "1")
    except Exception:
        pass
