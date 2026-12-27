"""Presentation-only controls for the local marketing review window."""
import tkinter as tk
import customtkinter as ctk

ACCENT = '#16815F'
INK = '#18382E'
SUBTLE = '#7A8982'


class SmoothScrollFrame(ctk.CTkScrollableFrame):
    def __init__(self, *args, **kwargs):
        self._scroll_job = None
        self._scroll_target = None
        kwargs.setdefault('scrollbar_button_color', '#D8E2DB')
        kwargs.setdefault('scrollbar_button_hover_color', '#AFC5B8')
        super().__init__(*args, **kwargs)
        self._scrollbar.configure(command=self._direct_scroll)
        self.bind('<Unmap>', lambda _: self._stop_scroll(), add='+')

    def _stop_scroll(self):
        if self._scroll_job is not None:
            try:
                self.after_cancel(self._scroll_job)
            except tk.TclError:
                pass
        self._scroll_job = None
        self._scroll_target = None

    def _direct_scroll(self, *args):
        self._stop_scroll()
        self._parent_canvas.yview(*args)

    def check_if_master_is_canvas(self, widget):
        while widget is not None and not isinstance(widget, str):
            if widget is self._parent_canvas:
                return True
            widget = getattr(widget, 'master', None)
        return False

    def _mouse_wheel_all(self, event):
        if not self.check_if_master_is_canvas(event.widget) or not self.winfo_ismapped():
            return
        canvas = self._parent_canvas
        bounds = canvas.bbox('all')
        if not bounds or bounds[3] <= canvas.winfo_height():
            return
        height = bounds[3]
        current = canvas.yview()[0] * height
        base = current if self._scroll_target is None else self._scroll_target
        self._scroll_target = max(0, min(height-canvas.winfo_height(), base-event.delta/120*76))
        if self._scroll_job is None:
            self._scroll_tick()

    def _scroll_tick(self):
        self._scroll_job = None
        if self._scroll_target is None or not self.winfo_exists():
            return
        canvas = self._parent_canvas
        height = max(1, canvas.bbox('all')[3])
        current = canvas.yview()[0] * height
        difference = self._scroll_target-current
        if abs(difference) < 1.5:
            canvas.yview_moveto(self._scroll_target/height)
            self._scroll_target = None
            return
        canvas.yview_moveto((current+difference*0.32)/height)
        self._scroll_job = self.after(12, self._scroll_tick)

    def destroy(self):
        self._stop_scroll()
        super().destroy()


class LeadCards(SmoothScrollFrame):
    """A selectable lead list; keeps existing cards when their status changes."""
    def __init__(self, parent):
        self._callbacks, self._pool, self._order = {}, {}, []
        self._selected = None
        super().__init__(parent, fg_color='#FFFFFF', corner_radius=0)
        self.grid_columnconfigure(0, weight=1)
        self.empty = ctk.CTkFrame(self, fg_color='#F7FAF8', corner_radius=12)
        self.empty.grid(row=0, column=0, sticky='ew', pady=8, padx=3)
        ctk.CTkLabel(self.empty, text='◎', text_color='#91B4A0', font=('Segoe UI', 38)).pack(pady=(40, 5))
        ctk.CTkLabel(self.empty, text='发现下一位潜在客户', text_color=INK, font=('Microsoft YaHei UI', 15, 'bold')).pack(pady=5)
        ctk.CTkLabel(self.empty, text='设置画像并开始获客\n匹配结果会展示在这里', text_color=SUBTLE, font=('Microsoft YaHei UI', 12)).pack(pady=(0, 40))

    def bind(self, sequence=None, command=None, add=None, **kwargs):
        if sequence in ('<<TreeviewSelect>>', '<Double-1>'):
            self._callbacks[sequence] = command
            return
        return super().bind(sequence, command, add=add, **kwargs)

    def get_children(self):
        return tuple(self._order)

    def selection(self):
        return (self._selected,) if self._selected in self._order else ()

    def delete(self, *identities):
        for identity in identities:
            if identity in self._pool:
                self._pool[identity]['frame'].grid_remove()
            if identity in self._order:
                self._order.remove(identity)
        if not self._order:
            self.empty.grid()

    def insert(self, _parent, _position, iid, values):
        company, country, score, status = values
        self.empty.grid_remove()
        if iid not in self._pool:
            card = ctk.CTkFrame(self, fg_color='#FFFFFF', corner_radius=12, border_width=1, border_color='#E8EEE9', cursor='hand2')
            card.grid_columnconfigure(1, weight=1)
            icon = ctk.CTkLabel(card, text=company[:1], width=38, height=40, fg_color='#EAF3ED', corner_radius=10, text_color=ACCENT, font=('Segoe UI', 18, 'bold'))
            icon.grid(row=0, column=0, rowspan=2, padx=(12, 10), pady=16)
            title = ctk.CTkLabel(card, text=company, text_color=INK, anchor='w', font=('Segoe UI', 13, 'bold'))
            title.grid(row=0, column=1, sticky='ew', pady=(16, 0))
            subtitle = ctk.CTkLabel(card, text='', text_color=SUBTLE, anchor='w', font=('Microsoft YaHei UI', 11))
            subtitle.grid(row=1, column=1, sticky='w', pady=(2, 15))
            rank = ctk.CTkLabel(card, text='', width=52, text_color=ACCENT, font=('Segoe UI', 17, 'bold'))
            rank.grid(row=0, column=2, rowspan=2, padx=(4, 12))
            for widget in (card, icon, title, subtitle, rank):
                widget.bind('<Button-1>', lambda _e, identity=iid: self.selection_set(identity))
                widget.bind('<Double-1>', lambda e: self._callbacks.get('<Double-1>', lambda _: None)(e))
                widget.bind('<Enter>', lambda _e, identity=iid: self._paint(identity, True))
                widget.bind('<Leave>', lambda _e, identity=iid: self._paint(identity, False))
            self._pool[iid] = {'frame': card, 'title': title, 'subtitle': subtitle, 'rank': rank}
        row = self._pool[iid]
        row['subtitle'].configure(text=country+'  ·  '+status,
            text_color='#B44B38' if status == '排除' else '#96702C' if status == '待核实' else '#7A8982')
        row['rank'].configure(text=str(score))
        row['frame'].grid(row=len(self._order), column=0, sticky='ew', padx=3, pady=(0, 9))
        self._order.append(iid)
        self._paint(iid)

    def _paint(self, identity, hover=False):
        active = identity == self._selected
        self._pool[identity]['frame'].configure(fg_color='#EDF7F1' if active else '#F7FAF8' if hover else '#FFFFFF',
                                                border_color='#8DBCA3' if active else '#E8EEE9')

    def selection_set(self, identity):
        if identity not in self._order:
            return
        changed = self._selected != identity
        self._selected = identity
        for key in self._order:
            self._paint(key)
        if changed and '<<TreeviewSelect>>' in self._callbacks:
            self.after_idle(lambda: self._callbacks['<<TreeviewSelect>>'](None))
