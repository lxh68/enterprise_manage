"""ttk-compatible design components. Original variables, events and callbacks pass through."""
from tkinter import ttk as _ttk
import tkinter as tk


def _in_card(master):
    while master is not None:
        if isinstance(master, _ttk.LabelFrame):
            return True
        master = getattr(master, 'master', None)
    return False


class Button(_ttk.Button):
    def __init__(self, master=None, **kw):
        role = kw.pop('role', None)
        text = str(kw.get('text',''))
        if role is None:
            role = 'Danger' if text.startswith(('删除','清空','清除','恢复内置')) else (
                'Primary' if text.startswith(('生成','保存','登录','提交','发起','确认导入','添加新','刷新孚盟','从报价单导入','本地导入','识别并')) else 'Secondary')
        kw.setdefault('style',role+'.TButton')
        super().__init__(master, **kw)


class LabelFrame(_ttk.LabelFrame):
    def __init__(self, master=None, **kw):
        kw.setdefault('padding',12)
        super().__init__(master, **kw)
        if kw.get('text') and 'labelwidget' not in kw:
            from ui.icons import nav_icon
            from ui.design_styles import current_palette
            from ui.design_tokens import FONT_SECTION
            self._heading=_ttk.Label(self,text='  '+str(kw['text']),font=FONT_SECTION,style='Card.TLabel',
                                     image=nav_icon(self.winfo_toplevel(),'document',current_palette().accent_text,16),compound='left')
            self._heading._kulon_icon_kind='document'
            super().configure(labelwidget=self._heading)

    def configure(self,cnf=None,**kw):
        if 'text' in kw and hasattr(self,'_heading'):self._heading.configure(text='  '+str(kw['text']))
        return super().configure(cnf,**kw)

    config=configure


class Frame(_ttk.Frame):
    def __init__(self, master=None, **kw):
        if _in_card(master):
            kw.setdefault('style','Card.TFrame')
        super().__init__(master, **kw)


class Label(_ttk.Label):
    def __init__(self, master=None, **kw):
        from ui.design_styles import current_palette
        from ui.design_tokens import FONT_FAMILY
        color=kw.get('foreground')
        self._kulon_foreground_role = 'secondary' if color in ('gray','grey','#666666') else 'text' if color=='#2c3e50' else 'accent_text' if color in ('#2f4a63','#1f538d') else None
        if self._kulon_foreground_role:
            kw['foreground']=getattr(current_palette(),self._kulon_foreground_role)
        if isinstance(kw.get('font'),tuple):kw['font']=(FONT_FAMILY,*kw['font'][1:])
        if _in_card(master):
            kw.setdefault('style','Card.TLabel')
        super().__init__(master, **kw)


# Preserve the ttk API (including type checks) for all components not specialized here.
def __getattr__(name):
    return getattr(_ttk, name)


CardFrame = LabelFrame


def secondary_ctk_button(master,**kw):
    import customtkinter as ctk
    from ui import theme_setup
    from ui.design_tokens import palette
    color=getattr(theme_setup,'CURRENT_COLOR','kulon')
    light,dark=palette(color),palette(color,True)
    defaults=dict(fg_color=(light.surface,dark.surface),text_color=(light.text,dark.text),
                  hover_color=(light.primary_light,dark.primary_light),border_color=(light.border,dark.border),border_width=1)
    defaults.update(kw)
    return ctk.CTkButton(master,**defaults)


class Entry(_ttk.Entry):
    def __init__(self,master=None,**kw):
        kw.setdefault('width',16)
        super().__init__(master,**kw)


class Combobox(_ttk.Combobox):
    def __init__(self,master=None,**kw):
        kw.setdefault('width',16)
        super().__init__(master,**kw)


class Treeview(_ttk.Treeview):
    def __init__(self,master=None,**kw):
        super().__init__(master,**kw)
        self._empty=_ttk.Label(self,text='暂无数据',style='Empty.TLabel')
        self.bind('<Configure>',lambda event:self._update_empty(),add='+')
        self.after_idle(self._update_empty)

    def _update_empty(self):
        if not self.winfo_exists():return
        if self.get_children():self._empty.place_forget()
        else:self._empty.place(relx=.5,rely=.55,anchor='center')

    def insert(self,*args,**kw):
        result=super().insert(*args,**kw)
        self._update_empty()
        return result

    def delete(self,*items):
        result=super().delete(*items)
        self._update_empty()
        return result


class Canvas(tk.Canvas):
    def __init__(self,master=None,**kw):
        from ui.design_styles import current_palette
        kw.setdefault('background',current_palette().background)
        super().__init__(master,**kw)


class Toplevel(tk.Toplevel):
    def __init__(self,master=None,**kw):
        from ui.design_styles import current_palette
        kw.setdefault('background',current_palette().background)
        super().__init__(master,**kw)


class TableHeaderLabel(tk.Label):
    def __init__(self,master=None,**kw):
        from ui.design_styles import current_palette
        from ui.design_tokens import FONT_SECTION
        kw.update(bg=current_palette().primary_light,fg=current_palette().accent_text,font=FONT_SECTION)
        self._kulon_role='table_header'
        super().__init__(master,**kw)
