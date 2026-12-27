"""Keep dense forms reachable on smaller windows without changing field order."""
from tkinter import ttk


def bind_form_canvas(canvas, frame, window):
    bar = ttk.Scrollbar(canvas.master, orient='horizontal', command=canvas.xview)
    canvas.configure(xscrollcommand=bar.set)
    visible = False

    def resize(event=None):
        nonlocal visible
        available = canvas.winfo_width()
        required = frame.winfo_reqwidth()
        overflow = required > available + 4
        if overflow and not visible:
            if canvas.winfo_manager()=='grid':
                position=canvas.grid_info()
                bar.grid(row=int(position['row'])+1,column=int(position['column']),sticky='ew')
            else:
                bar.pack(side='bottom',fill='x',before=canvas)
            visible = True
        elif not overflow and visible:
            if bar.winfo_manager()=='grid':bar.grid_remove()
            else:bar.pack_forget()
            canvas.xview_moveto(0)
            visible = False
        canvas.itemconfigure(window,width=max(available,required))
        canvas.configure(scrollregion=canvas.bbox('all'))
    frame.bind('<Configure>',resize)
    canvas.bind('<Configure>',resize)
    return bar
