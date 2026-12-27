"""Personal desktop preferences UI; never writes company configuration."""
import os
from ui import feedback as messagebox
from ui import components as ttk

from config import load_user_settings, save_user_settings
from ui.theme_setup import THEME_OPTIONS


class PersonalPreferences:
    MODE_OPTIONS = [('深色', 'dark'), ('浅色', 'light'), ('跟随系统', 'system')]

    def __init__(self, app, parent):
        self.app = app
        output = ttk.LabelFrame(parent, text='文件保存位置（本机个人设置）', padding=12)
        output.pack(fill='x', pady=(0, 15))
        output.columnconfigure(0, weight=1)
        ttk.Label(output, text='报价单、PI、CI/PL统一保存到此目录，支持本机、T盘及网络共享文件夹；更改位置不会移动已有文件。', wraplength=650).grid(row=0, column=0, columnspan=2, sticky='w', pady=(0, 8))
        ttk.Entry(output, textvariable=app.output_dir_var, state='readonly').grid(row=1, column=0, sticky='ew', padx=(0, 8))
        ttk.Button(output, text='选择保存位置', command=app.change_output_dir_action).grid(row=1, column=1)

        theme = ttk.LabelFrame(parent, text='界面主题（本机个人设置）', padding=12)
        theme.pack(fill='x', pady=(0, 15))
        theme.columnconfigure(1, weight=1)
        theme.columnconfigure(3, weight=1)
        ttk.Label(theme, text='外观模式：').grid(row=0, column=0, sticky='w', padx=(0, 6))
        self.mode = ttk.Combobox(theme, state='readonly', width=12, values=[label for label, _ in self.MODE_OPTIONS])
        self.mode.grid(row=0, column=1, sticky='ew')
        ttk.Label(theme, text='主题颜色：').grid(row=0, column=2, sticky='w', padx=(16, 6))
        self.color = ttk.Combobox(theme, state='readonly', width=14, values=[label for label, _ in THEME_OPTIONS])
        self.color.grid(row=0, column=3, sticky='ew')
        current = (app._user_settings or {}).get('theme_settings') or app.config_data.get('theme_settings') or {}
        app._set_combo_by_value(self.mode, self.MODE_OPTIONS, current.get('appearance_mode', 'dark'))
        app._set_combo_by_value(self.color, THEME_OPTIONS, current.get('color_theme', 'kulon'))
        self.status = ttk.Label(theme, text='选择后立即生效并记住，当前填写内容会保留。', wraplength=650)
        self.status.grid(row=1, column=0, columnspan=4, sticky='w', pady=8)
        self.mode.bind('<<ComboboxSelected>>', lambda event: self.save_theme())
        self.color.bind('<<ComboboxSelected>>', lambda event: self.save_theme())

    def save_theme(self):
        selected = {
            'appearance_mode': self.app._get_value_from_combo(self.mode, self.MODE_OPTIONS),
            'color_theme': self.app._get_value_from_combo(self.color, THEME_OPTIONS),
        }
        settings = load_user_settings()
        settings['theme_settings'] = selected
        if not save_user_settings(settings):
            messagebox.showerror('主题保存失败', '无法写入本机个人设置，请检查目录权限。', parent=self.app.root)
            return
        self.app._user_settings = settings
        self.app.config_data['theme_settings'] = selected
        from ui.theme_runtime import apply_theme
        apply_theme(self.app, selected['appearance_mode'], selected['color_theme'])
        self.status.configure(text='主题已应用并保存。当前填写内容已保留。')


def validate_output_directory(directory):
    """Accept an existing folder, including mapped drives and network shares."""
    directory = os.path.abspath(directory)
    if not os.path.isdir(directory):
        raise ValueError('请选择已存在的文件夹。')
    return directory
