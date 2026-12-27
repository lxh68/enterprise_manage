"""Shared ttk roles used by every desktop page and dialog."""
from tkinter import ttk, font
import customtkinter as ctk
from ui.design_tokens import FONT_BODY, FONT_SECTION, palette


def current_palette():
    from ui import theme_setup
    return palette(getattr(theme_setup, 'CURRENT_COLOR', 'kulon'), ctk.get_appearance_mode() == 'Dark')


def configure_styles(root):
    p = current_palette()
    style = ttk.Style(root)
    if style.theme_use() != 'clam' and 'clam' in style.theme_names():
        style.theme_use('clam')
    style.configure('.', background=p.background, foreground=p.text, fieldbackground=p.surface,
                    bordercolor=p.border, lightcolor=p.surface, darkcolor=p.surface,
                    troughcolor=p.disabled, focuscolor=p.primary, font=FONT_BODY)
    for name, bg in [('TFrame', p.background), ('Card.TFrame', p.surface)]:
        style.configure(name, background=bg)
    for name, bg in [('TLabel', p.background), ('Card.TLabel', p.surface)]:
        style.configure(name, background=bg, foreground=p.text)
    style.configure('Muted.TLabel', foreground=p.secondary)
    style.configure('ModuleSlogan.TLabel', background=p.primary_light, foreground=p.accent_text,
                    font=('Microsoft YaHei UI', 20, 'bold'))
    style.configure('ModuleHeroSlogan.TLabel', background=p.background, foreground=p.text,
                    font=('Microsoft YaHei UI', 20, 'bold'))
    style.configure('Empty.TLabel', background=p.surface, foreground=p.secondary, padding=12)
    style.configure('TLabelframe', background=p.surface, bordercolor=p.border, relief='solid', borderwidth=1)
    style.configure('TLabelframe.Label', background=p.surface, foreground=p.text, font=FONT_SECTION)
    for name, bg, fg, hover in [('TButton',p.primary,'#FFFFFF',p.hover),
                              ('Primary.TButton',p.primary,'#FFFFFF',p.hover),
                              ('Accent.TButton',p.primary,'#FFFFFF',p.hover),
                              ('Secondary.TButton',p.surface,p.text,p.primary_light),
                              ('Danger.TButton',p.danger,'#FFFFFF',p.danger_hover)]:
        style.configure(name, background=bg, foreground=fg, bordercolor=p.border if name.startswith('Secondary') else bg,
                        relief='solid', borderwidth=1, lightcolor=p.border if name.startswith('Secondary') else bg,
                        darkcolor=p.border if name.startswith('Secondary') else bg,
                        padding=(12,6), font=FONT_BODY, anchor='center')
        style.map(name, background=[('disabled',p.disabled),('active',hover)],
                  foreground=[('disabled',p.secondary)], bordercolor=[('focus',p.primary)])
    for name in ('TEntry', 'TCombobox', 'TSpinbox'):
        style.configure(name, fieldbackground=p.surface, background=p.surface, foreground=p.text,
                        bordercolor=p.border, lightcolor=p.border, darkcolor=p.border,
                        insertcolor=p.text, arrowcolor=p.secondary, padding=(6,4), relief='flat', borderwidth=1)
        style.map(name, fieldbackground=[('disabled',p.disabled),('readonly',p.disabled)],
                  foreground=[('disabled',p.secondary),('readonly',p.text)], bordercolor=[('focus',p.primary)])
    style.configure('Treeview', background=p.surface, fieldbackground=p.surface, foreground=p.text,
                    bordercolor=p.border, borderwidth=0, relief='flat', font=FONT_BODY,
                    rowheight=max(26, font.Font(root=root, font=FONT_BODY).metrics('linespace')+10))
    style.map('Treeview', background=[('selected',p.primary_light)], foreground=[('selected',p.text)])
    style.configure('Treeview.Heading', background=p.primary_light, foreground=p.accent_text,
                    font=FONT_SECTION, padding=(8,7), relief='flat', borderwidth=0)
    style.map('Treeview.Heading', background=[('active',p.primary_light)])
    style.configure('TableHeader.TLabel', background=p.primary_light, foreground=p.accent_text, padding=(6,6), font=FONT_SECTION)
    for name in ('TNotebook', 'Main.TNotebook'):
        style.configure(name, background=p.background, borderwidth=0, tabmargins=(8,4,8,4))
        style.configure(name+'.Tab', background=p.background, foreground=p.secondary,
                        font=FONT_SECTION, padding=(16,10), borderwidth=0)
        style.map(name+'.Tab', background=[('selected',p.primary_light),('active',p.surface)],
                  foreground=[('selected',p.primary),('active',p.text)],
                  padding=[('selected',(16,10)),('!selected',(16,10))],
                  expand=[('selected',(0,0,0,0))])
    # Only the three top-level entries use equal widths; keep dialog tabs compact.
    style.configure('Main.TNotebook.Tab', width=12, anchor='center')
    for name in ('TCheckbutton','TRadiobutton'):
        style.configure(name, background=p.surface, foreground=p.text, indicatorbackground=p.surface, focuscolor=p.surface)
        style.map(name, background=[('active',p.primary_light)], foreground=[('disabled',p.secondary)])
    from ui.theme_setup import _install_check_indicator
    _install_check_indicator(style,root,'Kulon.'+p.background.lstrip('#')+'.Checkbutton.indicator',box_unchecked=p.surface,
                             box_checked=p.primary,border_color=p.border,check_color='#FFFFFF')
    for name in ('TScrollbar','Vertical.TScrollbar','Horizontal.TScrollbar'):
        style.configure(name, background=p.border, troughcolor=p.background, borderwidth=0,
                        arrowcolor=p.secondary, relief='flat', arrowsize=12)
        style.map(name, background=[('active',p.secondary)])
    style.configure('TProgressbar', background=p.primary, troughcolor=p.disabled, borderwidth=0)
    style.configure('PackingWarn.TEntry', fieldbackground='#FFF1DE', foreground='#8B4B0D')
    for widget in ('Text','Listbox','TCombobox*Listbox','Menu'):
        for key,value in [('background',p.surface),('foreground',p.text),('selectBackground',p.primary_light),('selectForeground',p.text)]:
            root.option_add(f'*{widget}.{key}',value)
    root.option_add('*Font', FONT_BODY)
