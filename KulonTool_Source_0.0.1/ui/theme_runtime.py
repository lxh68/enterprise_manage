"""Recolor existing desktop widgets without rebuilding forms or touching business data."""
from copy import deepcopy
import tkinter as tk
from tkinter import ttk
import customtkinter as ctk
from ui import theme_setup


def apply_theme(app, mode, color):
    previous = deepcopy(ctk.ThemeManager.theme)
    accents = (theme_setup.COLOR_PRIMARY, theme_setup.COLOR_PRIMARY_HOVER,
               theme_setup.COLOR_HIGHLIGHT, theme_setup.COLOR_TABLE_HEADER)
    theme_setup.setup_appearance(mode, color)
    current = ctk.ThemeManager.theme
    replacement = (theme_setup.COLOR_PRIMARY, theme_setup.COLOR_PRIMARY_HOVER,
                   theme_setup.COLOR_HIGHLIGHT, theme_setup.COLOR_TABLE_HEADER)
    light = ctk.get_appearance_mode() == 'Light'
    (theme_setup.configure_ttk_light_style if light else theme_setup.configure_ttk_dark_style)(app.root)
    supported = ('fg_color', 'hover_color', 'border_color', 'text_color', 'button_color',
                 'button_hover_color', 'dropdown_fg_color', 'dropdown_hover_color',
                 'dropdown_text_color', 'progress_color', 'selected_color',
                 'segmented_button_selected_color', 'segmented_button_selected_hover_color')

    def same(a, b):
        return list(a) == list(b) if isinstance(a, (tuple, list)) and isinstance(b, (tuple, list)) else a == b

    def visit(widget):
        if getattr(widget,'_kulon_icon_kind',None):
            from ui.icons import nav_icon
            from ui.design_styles import current_palette
            widget.configure(image=nav_icon(app.root,widget._kulon_icon_kind,current_palette().accent_text,16))
        if isinstance(widget,ttk.Label) and getattr(widget,'_kulon_foreground_role',None):
            from ui.design_styles import current_palette
            widget.configure(foreground=getattr(current_palette(),widget._kulon_foreground_role))
        if isinstance(widget, ttk.Combobox):
            popup = str(widget) + '.popdown.f.l'
            if widget.tk.call('winfo', 'exists', popup):
                widget.tk.call(popup, 'configure', '-background', '#ffffff' if light else theme_setup.COLOR_BG_3,
                               '-foreground', '#1e293b' if light else theme_setup.COLOR_FG,
                               '-selectbackground', theme_setup.COLOR_PRIMARY, '-selectforeground', '#ffffff')
        # Public CTk configure APIs update their internal canvas/text widgets as well.
        theme_class = next((name for name in current if isinstance(getattr(ctk, name, None), type)
                            and isinstance(widget, getattr(ctk, name))), None)
        if theme_class:
            changes = {}
            for option in supported:
                try:
                    old = widget.cget(option)
                except (ValueError, tk.TclError):
                    continue
                defaults = previous.get(theme_class, {})
                if option in defaults and same(old, defaults[option]) and option in current[theme_class]:
                    changes[option] = current[theme_class][option]
                elif isinstance(old, str) and old in accents:
                    changes[option] = replacement[accents.index(old)]
                elif theme_class == 'CTkFrame' and option == 'fg_color' and same(old, ['gray86', 'gray17']):
                    changes[option] = current['CTkFrame']['fg_color']
            if getattr(widget,'_kulon_role',None)=='table_header':
                from ui.design_styles import current_palette
                changes.update(fg_color=current_palette().primary_light,text_color=current_palette().accent_text)
            if changes:
                widget.configure(**changes)
        elif not isinstance(widget.master, ctk.CTkBaseClass):
            background = '#f4f6fa' if light else theme_setup.COLOR_BG_2
            foreground = '#1e293b' if light else theme_setup.COLOR_FG
            if isinstance(widget, (tk.Frame, tk.Canvas, tk.Label)):
                widget.configure(background=background)
                if isinstance(widget, tk.Label):
                    widget.configure(foreground=foreground)
                if getattr(widget,'_kulon_role',None)=='table_header':
                    from ui.design_styles import current_palette
                    widget.configure(bg=current_palette().primary_light,fg=current_palette().accent_text)
            elif type(widget) in (tk.Text, tk.Listbox):
                widget.configure(background='#ffffff' if light else theme_setup.COLOR_BG_3,
                                 foreground=foreground, selectbackground=theme_setup.COLOR_PRIMARY,
                                 selectforeground='#ffffff')
        for child in widget.winfo_children():
            visit(child)
        if callable(getattr(widget, 'refresh_grid', None)):
            widget.refresh_grid()

    visit(app.root)
    app._configure_workbench_palette()
    app._paint_workbench_navigation()
    app.root.update_idletasks()
