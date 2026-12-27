"""Themed synchronous feedback with tkinter.messagebox-compatible return values."""
import tkinter as tk
from tkinter import messagebox as native
from ui import components as ttk
from ui.design_styles import current_palette
from ui.design_tokens import FONT_SECTION


def _show(kind, title, message, **options):
    parent = options.get('parent') or tk._default_root
    if parent is None:
        return getattr(native,kind)(title,message,**options)
    from ui.design_styles import configure_styles
    configure_styles(parent)
    choices = {'askyesno': [('是','yes'),('否','no')], 'askquestion':[('是','yes'),('否','no')],
               'askyesnocancel':[('是','yes'),('否','no'),('取消','cancel')],
               'askokcancel':[('确定','ok'),('取消','cancel')],
               'askretrycancel':[('重试','retry'),('取消','cancel')]}.get(kind,[('确定','ok')])
    cancel = 'cancel' if any(value=='cancel' for _,value in choices) else ('no' if len(choices)>1 else 'ok')
    result = {'value':cancel}
    window = tk.Toplevel(parent)
    window.title(title or 'KULON Tool')
    window.transient(parent.winfo_toplevel())
    window.resizable(True,True)
    window.configure(bg=current_palette().background)
    body=ttk.LabelFrame(window,text=title or 'KULON Tool',padding=16)
    body.pack(fill='both',expand=True,padx=16,pady=16)
    severity = '错误' if kind=='showerror' else '注意' if kind=='showwarning' else '确认' if kind.startswith('ask') else '提示'
    ttk.Label(body,text=severity,foreground=current_palette().danger if kind=='showerror' else current_palette().secondary).pack(anchor='w',pady=(0,8))
    text=str(message or '') + ('\n\n'+str(options['detail']) if options.get('detail') else '')
    area=ttk.Frame(body);area.pack(fill='both',expand=True)
    view=tk.Text(area,wrap='word',height=min(16,max(3,text.count('\n')+2)),width=64,
                 relief='flat',borderwidth=0,padx=4,pady=4,font=('Microsoft YaHei UI',10),
                 background=current_palette().surface,foreground=current_palette().text)
    view.insert('1.0',text);view.configure(state='disabled',takefocus=True)
    scrollbar=ttk.Scrollbar(area,command=view.yview);view.configure(yscrollcommand=scrollbar.set)
    view.pack(side='left',fill='both',expand=True);scrollbar.pack(side='right',fill='y')
    row=ttk.Frame(body);row.pack(fill='x',pady=(16,0))
    prior=parent.grab_current()
    def finish(value):
        result['value']=value
        window.destroy()
    buttons={}
    for label,value in reversed(choices):
        button=ttk.Button(row,text=label,role='Primary' if value==choices[0][1] else 'Secondary',command=lambda v=value:finish(v),width=10)
        button.pack(side='right',padx=(8,0));buttons[value]=button
    default=options.get('default',choices[0][1])
    def submit(event=None):
        focused=window.focus_get()
        (focused if focused in buttons.values() else buttons.get(default,next(iter(buttons.values())))).invoke()
        return 'break'
    window.bind('<Escape>',lambda event:finish(cancel))
    window.bind('<Return>',submit)
    window.protocol('WM_DELETE_WINDOW',lambda:finish(cancel))
    window.update_idletasks()
    width=min(window.winfo_reqwidth(),max(360,parent.winfo_screenwidth()-64))
    height=min(window.winfo_reqheight(),max(280,parent.winfo_screenheight()-100))
    window.geometry(f'{width}x{height}+{max(0,(parent.winfo_screenwidth()-width)//2)}+{max(0,(parent.winfo_screenheight()-height)//2)}')
    window.grab_set();buttons.get(default,next(iter(buttons.values()))).focus_set()
    try:
        parent.wait_window(window)
    finally:
        if prior is not None and prior.winfo_exists():prior.grab_set()
    value=result['value']
    if kind=='askquestion':return value
    if kind=='askyesnocancel':return None if value=='cancel' else value=='yes'
    if kind.startswith('ask'):return value in ('yes','ok','retry')
    return 'ok'


def showinfo(title=None,message=None,**options):return _show('showinfo',title,message,**options)
def showwarning(title=None,message=None,**options):return _show('showwarning',title,message,**options)
def showerror(title=None,message=None,**options):return _show('showerror',title,message,**options)
def askyesno(title=None,message=None,**options):return _show('askyesno',title,message,**options)
def askyesnocancel(title=None,message=None,**options):return _show('askyesnocancel',title,message,**options)
def askokcancel(title=None,message=None,**options):return _show('askokcancel',title,message,**options)
def askquestion(title=None,message=None,**options):return _show('askquestion',title,message,**options)
def askretrycancel(title=None,message=None,**options):return _show('askretrycancel',title,message,**options)
