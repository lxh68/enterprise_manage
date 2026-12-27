"""Persona presentation only; dictionaries and validation live in marketing.profiles."""
from copy import deepcopy
import tkinter as tk
import customtkinter as ctk
from modules.marketing.profiles import OPTIONS, TITLES, display_values, parse_signals, normalize_profile
from ui.marketing_preview_controls import SmoothScrollFrame

GREEN = '#16815F'


class MultiSelectDialog(ctk.CTkToplevel):
    def __init__(self, owner, key, selected, on_save):
        super().__init__(owner)
        self.title(TITLES[key] + ' · 多选')
        self.geometry('760x560')
        self.minsize(640, 440)
        self.transient(owner)
        self.key, self.on_save = key, on_save
        self.variables = {code: tk.BooleanVar(value=code in selected) for code, _ in OPTIONS[key]}
        self.search = ctk.CTkEntry(self, placeholder_text='搜索名称或代码…', height=40)
        self.search.pack(fill='x', padx=22, pady=(22, 10))
        self.search.bind('<KeyRelease>', lambda _: self.render())
        self.count = ctk.CTkLabel(self, text='')
        self.count.pack(anchor='w', padx=24)
        self.options = SmoothScrollFrame(self, fg_color='white')
        self.options.pack(fill='both', expand=True, padx=22, pady=10)
        self.checks = []
        columns = 3 if key == 'countries' else 1
        for i in range(columns):
            self.options.grid_columnconfigure(i, weight=1)
        for code, title in OPTIONS[key]:
            check = ctk.CTkCheckBox(self.options, text=f'{title}  ({code})' if key == 'countries' else title,
                                   variable=self.variables[code], command=self.update_count,
                                   fg_color=GREEN, font=('Microsoft YaHei UI', 12))
            self.checks.append((code, title, check))
        footer = ctk.CTkFrame(self, fg_color='transparent')
        footer.pack(fill='x', padx=22, pady=(0, 18))
        ctk.CTkButton(footer, text='清空选择', width=100, fg_color='#73847B', command=self.clear).pack(side='left')
        ctk.CTkButton(footer, text='确认选择', width=120, fg_color=GREEN, command=self.save).pack(side='right')
        ctk.CTkButton(footer, text='取消', width=80, fg_color='#73847B', command=self.close).pack(side='right', padx=8)
        self.protocol('WM_DELETE_WINDOW', self.close)
        self.render()
        self.after(120, self.grab_set)

    def update_count(self):
        self.count.configure(text=f'已选 {sum(v.get() for v in self.variables.values())} 项 · 未选择表示不限')

    def render(self):
        query = self.search.get().strip().lower()
        index, columns = 0, 3 if self.key == 'countries' else 1
        for code, title, check in self.checks:
            check.grid_forget()
            if query in (code + ' ' + title).lower():
                check.grid(row=index // columns, column=index % columns, sticky='w', padx=12, pady=10)
                index += 1
        self.update_count()

    def clear(self):
        for variable in self.variables.values():
            variable.set(False)
        self.update_count()

    def save(self):
        self.on_save([code for code, variable in self.variables.items() if variable.get()])
        self.close()

    def close(self):
        self.grab_release()
        owner = self.master
        self.destroy()
        if owner.winfo_exists():
            owner.grab_set()


class ProfileEditor(ctk.CTkToplevel):
    def __init__(self, owner, profile, on_save, scope=None):
        super().__init__(owner)
        self.title('编辑客户画像 · 14 个业务字段')
        self.geometry('850x740')
        self.minsize(740, 620)
        self.transient(owner)
        self.profile, self.on_save = scope.automatic_profile(profile) if scope else deepcopy(profile), on_save
        self.scope = scope
        self.fields, self.multi_buttons = {}, {}
        ctk.CTkLabel(self, text='定义你的理想客户', font=('Microsoft YaHei UI', 24, 'bold')).pack(anchor='w', padx=28, pady=(22, 4))
        ctk.CTkLabel(self, text='14 个业务字段 · 多选留空表示不限 · 仅保存在本次本地演示会话', text_color='#73847B').pack(anchor='w', padx=28)
        self.form = SmoothScrollFrame(self, fg_color='#F4F7F5', corner_radius=14)
        self.form.pack(fill='both', expand=True, padx=22, pady=(18, 8))
        self.sections = []
        market = self.section('01', '客户与市场', '定义企业所在市场及基本特征')
        self.entry(market, 'name', '画像名称')
        self.multi(market, 'industries')
        left, right = self.columns(market)
        self.multi(left, 'regions')
        self.multi(right, 'countries')
        left, right = self.columns(market)
        self.multi(left, 'company_types')
        self.choice(right, 'company_size', '企业规模', OPTIONS['company_size'])
        product = self.section('02', '产品与联系人', '选择产品方向、应用和目标联系人')
        for key in ('product_lines', 'applications', 'contact_roles'):
            self.multi(product, key)
        rules = self.section('03', 'AI 筛选规则', '内置业务条件接受交叉关联；“辅助线索”不用于排除。自定义必须条件保持有效。')
        for key, title in (('required_signals', 'AI 业务条件（含辅助线索）'), ('exclude_signals', 'AI 排除条件（需要明确证据）')):
            self.heading(rules, title)
            box = ctk.CTkTextbox(rules, height=125, border_width=1, border_color='#E3EBE6', corner_radius=8,
                                 font=('Microsoft YaHei UI', 13), fg_color='#FAFCFB')
            box.insert('1.0', '\n'.join(profile[key]))
            box.pack(fill='x', padx=16, pady=(0, 4))
            self.fields[key] = box
        settings = self.section('04', '运行设置', '控制发现节奏与画像状态')
        left, right = self.columns(settings)
        self.entry(left, 'daily_quota', '每日发现配额（家）')
        self.choice(right, 'priority', '优先级', [(v, v) for v in ('高', '中', '低')])
        variable = tk.BooleanVar(value=profile['is_enabled'])
        self.fields['is_enabled'] = variable
        ctk.CTkSwitch(settings, text='启用画像（关闭即暂停）', variable=variable, progress_color=GREEN,
                       font=('Microsoft YaHei UI', 12)).pack(anchor='w', padx=16, pady=(18, 4))
        self.feedback = ctk.CTkLabel(self, text='', text_color='#B44B38')
        self.feedback.pack(fill='x', padx=24)
        footer = ctk.CTkFrame(self, fg_color='transparent')
        footer.pack(fill='x', padx=28, pady=(4, 20))
        ctk.CTkLabel(footer, text='创建：' + self.date_label(profile.get('created_at')) + '\n更新：' + self.date_label(profile.get('updated_at')), justify='left', text_color='#73847B', font=('Microsoft YaHei UI', 11)).pack(side='left')
        ctk.CTkButton(footer, text='保存画像', fg_color=GREEN, height=40, command=self.save).pack(side='right')
        ctk.CTkButton(footer, text='取消', fg_color='white', text_color='#73847B', border_width=1,
                       border_color='#E3EBE6', width=80, height=40, command=self.destroy).pack(side='right', padx=10)
        self.after(150, self.grab_set)

    @staticmethod
    def date_label(value):
        return value[:16].replace('T', ' ') if value else '保存后自动记录'

    def section(self, number, title, subtitle):
        panel = ctk.CTkFrame(self.form, fg_color='white', corner_radius=12, border_width=1, border_color='#E3EBE6')
        panel.pack(fill='x', padx=3, pady=(0, 12), ipady=14)
        heading = ctk.CTkFrame(panel, fg_color='transparent')
        heading.pack(fill='x', padx=16, pady=(14, 2))
        ctk.CTkLabel(heading, text=number, width=30, height=28, corner_radius=7,
                     fg_color='#EAF3EE', text_color=GREEN, font=('Microsoft YaHei UI', 12, 'bold')).pack(side='left')
        ctk.CTkLabel(heading, text=title, font=('Microsoft YaHei UI', 16, 'bold'), text_color='#18382E').pack(side='left', padx=10)
        ctk.CTkLabel(panel, text=subtitle, text_color='#73847B', font=('Microsoft YaHei UI', 11)).pack(anchor='w', padx=16, pady=(0, 2))
        self.sections.append(panel)
        return panel

    def columns(self, parent):
        row = ctk.CTkFrame(parent, fg_color='transparent')
        row.pack(fill='x')
        row.grid_columnconfigure((0, 1), weight=1, uniform='fields')
        left = ctk.CTkFrame(row, fg_color='transparent')
        right = ctk.CTkFrame(row, fg_color='transparent')
        left.grid(row=0, column=0, sticky='nsew')
        right.grid(row=0, column=1, sticky='nsew')
        return left, right

    def heading(self, form, title):
        ctk.CTkLabel(form, text=title, anchor='w', font=('Microsoft YaHei UI', 12, 'bold')).pack(fill='x', padx=16, pady=(14, 6))

    def entry(self, form, key, title):
        self.heading(form, title)
        variable = tk.StringVar(value=str(self.profile[key]))
        self.fields[key] = variable
        ctk.CTkEntry(form, textvariable=variable, height=38, border_width=1, border_color='#E3EBE6', fg_color='#FAFCFB').pack(fill='x', padx=16)

    def choice(self, form, key, title, options):
        self.heading(form, title)
        labels = dict(options)
        variable = tk.StringVar(value=labels[self.profile[key]])
        self.fields[key] = (variable, {label: code for code, label in options})
        ctk.CTkOptionMenu(form, variable=variable, values=list(labels.values()), fg_color='#EAF3EE', text_color='#18382E', button_color=GREEN, height=38, dynamic_resizing=False).pack(fill='x', padx=16)

    def multi(self, form, key):
        self.heading(form, TITLES[key])
        button = ctk.CTkButton(form, text='', command=lambda: self.select_multi(key), fg_color='#F1F6F3', hover_color='#E6F0E9', text_color='#18382E', anchor='w', height=42)
        button.pack(fill='x', padx=16)
        self.multi_buttons[key] = button
        self.update_multi(key)

    def update_multi(self, key):
        selected = display_values(key, self.profile[key])
        text = '、'.join(selected) if selected else '不限'
        limit = 16 if key in ('regions', 'countries', 'company_types') else 38
        if len(text) > limit:
            text = text[:limit-1] + '…'
        self.multi_buttons[key].configure(text=f'{text}  ·  {len(selected)} 项  ＋')

    def select_multi(self, key):
        def selected(codes):
            self.profile[key] = codes
            self.update_multi(key)
        self.selector = MultiSelectDialog(self, key, self.profile[key], selected)

    def save(self):
        result = deepcopy(self.profile)
        for key, field in self.fields.items():
            if isinstance(field, tuple):
                result[key] = field[1][field[0].get()]
            elif key in ('required_signals', 'exclude_signals'):
                result[key] = parse_signals(field.get('1.0', 'end-1c'))
            else:
                result[key] = field.get()
        try:
            quota = result['daily_quota'].strip()
            if not quota.isascii() or not quota.isdigit():
                raise ValueError('每日发现配额必须为正整数。')
            result['daily_quota'] = int(quota)
            self.on_save(normalize_profile(result))
        except ValueError as error:
            self.feedback.configure(text=str(error))
            return
        self.destroy()
