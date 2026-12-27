"""Treeview API with theme-aware cell dividers and alternating row fills."""
import tkinter as tk
from ui.components import Treeview
from ui.design_styles import current_palette
from ui.design_tokens import FONT_SECTION


class GridTreeview(Treeview):
    def __init__(self, master=None, **kwargs):
        self._grid_lines = []
        self._grid_pending = None
        super().__init__(master, **kwargs)
        for event in ('<Configure>', '<ButtonRelease-1>', '<MouseWheel>', '<KeyRelease>'):
            self.bind(event, lambda e: self.refresh_grid(), add='+')
        self.refresh_grid()

    def refresh_grid(self):
        if self._grid_pending is None:
            self._grid_pending = self.after_idle(self._draw_grid)

    def _draw_grid(self):
        self._grid_pending = None
        if not self.winfo_exists():
            return
        p = current_palette()
        self.tag_configure('grid_even', background=p.surface)
        self.tag_configure('grid_odd', background=p.background)
        self.tag_configure('grid_total', background=p.primary_light, foreground=p.accent_text, font=FONT_SECTION)
        segments = []
        visible = []
        for index, item in enumerate(self.get_children()):
            values = self.item(item, 'values')
            tag = 'grid_total' if values and values[0] == 'TOTAL' else ('grid_odd' if index % 2 else 'grid_even')
            self.item(item, tags=(tag,))
            bbox = self.bbox(item)
            if bbox:
                visible.append(item)
                x, y, width, height = bbox
                segments.append((x, y + height - 1, min(width, self.winfo_width()), 1))
        if visible:
            first = visible[0]
            heading_bottom = self.bbox(first)[1]
            bottom = min(self.winfo_height(), self.bbox(visible[-1])[1] + self.bbox(visible[-1])[3])
            segments.append((0, heading_bottom-1, self.winfo_width(), 1))
            for index in range(len(self['columns'])):
                bbox = self.bbox(first, '#' + str(index + 1))
                if bbox:
                    x, _, width, _ = bbox
                    segments.append((x+width-1, 0, 1, bottom))
        while len(self._grid_lines) < len(segments):
            self._grid_lines.append(tk.Frame(self, borderwidth=0, takefocus=False))
        for line, segment in zip(self._grid_lines, segments):
            line.configure(background=p.border)
            line.place(x=segment[0], y=segment[1], width=segment[2], height=segment[3])
            line.lift()
        for line in self._grid_lines[len(segments):]:
            line.place_forget()

    def insert(self, *args, **kwargs):
        result = super().insert(*args, **kwargs)
        self.refresh_grid()
        return result

    def delete(self, *items):
        result = super().delete(*items)
        self.refresh_grid()
        return result

    def yview(self, *args):
        result = super().yview(*args)
        self.refresh_grid()
        return result

    def xview(self, *args):
        result = super().xview(*args)
        self.refresh_grid()
        return result
