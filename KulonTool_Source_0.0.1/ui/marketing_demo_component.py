"""Marketing UI prototype. All discovery/analysis data comes from the injected service."""
from copy import deepcopy
import tkinter as tk
import tkinter.font as tkfont
from modules.marketing.profiles import DEFAULT_PROFILE, TITLES, MULTI_FIELDS, display_values
from ui.marketing_profile_editor import ProfileEditor
import customtkinter as ctk
from ui.marketing_preview_controls import SmoothScrollFrame, LeadCards

GREEN = '#16815F'
TEXT = '#18382E'
MUTED = '#7A8982'
BG = '#F4F7F5'
LINE = '#E3EBE6'


def label(parent, text, size=13, bold=False, color=TEXT, **kwargs):
    return ctk.CTkLabel(parent, text=text, text_color=color, font=('Microsoft YaHei UI', size, 'bold' if bold else 'normal'), **kwargs)


class MarketingDemoComponent:
    def __init__(self, parent, service, on_marketing):
        self.parent, self.service, self.on_marketing = parent, service, on_marketing
        self.rows = []
        self.selected = None
        self.busy = False
        self._report_identity = None
        self._report_labels = []
        self._stage = 0
        parent.configure(fg_color=BG)
        parent.grid_columnconfigure(0, weight=1)
        parent.grid_rowconfigure(3, weight=1)
        top = ctk.CTkFrame(parent, fg_color='transparent')
        top.grid(row=0, column=0, sticky='ew', padx=24, pady=(20, 6))
        title = ctk.CTkFrame(top, fg_color='transparent')
        title.pack(side='left')
        label(title, '工作台  /  新客开发', 11, color=MUTED, anchor='w').pack(anchor='w', pady=(0, 4))
        label(title, '找到对的客户，开启有针对性的沟通', 23, True).pack(anchor='w')
        self.stepper = ctk.CTkFrame(top, fg_color='white', corner_radius=10, border_width=1, border_color=LINE)
        self.stepper.pack(side='right', padx=(15, 0), pady=(15, 0))
        self.steps = []
        for i, text in enumerate(('设置画像', '寻找客户', '分析客户', '首次营销')):
            item = label(self.stepper, f'{i+1}  {text}', 11, color=MUTED)
            item.pack(side='left', padx=12, pady=12)
            self.steps.append(item)
        self.set_stage(0)
        label(parent, '将客户画像、分析依据与营销邮件放在同一条工作流里。', 12, color=MUTED).grid(row=1, column=0, sticky='w', padx=25, pady=(2, 16))
        metrics = ctk.CTkFrame(parent, fg_color='transparent')
        metrics.grid(row=2, column=0, sticky='ew', padx=24, pady=(0, 15))
        self.metrics = []
        for i, (title, caption) in enumerate((('候选客户', '已发现官网，待判断' if getattr(self.service, 'live', False) else '符合当前画像'), ('已完成分析', '客户洞察已就绪'), ('待首次营销', '确认后可进入邮件生成器'))):
            metrics.grid_columnconfigure(i, weight=1)
            box = ctk.CTkFrame(metrics, fg_color='white', corner_radius=12, border_width=1, border_color=LINE)
            box.grid(row=0, column=i, sticky='ew', padx=(0 if i == 0 else 8, 0))
            texts = ctk.CTkFrame(box, fg_color='transparent')
            texts.pack(side='left', padx=18, pady=12)
            label(texts, title, 13, True).pack(anchor='w')
            label(texts, caption, 10, color=MUTED).pack(anchor='w', pady=(2, 0))
            value = label(box, '0', 29, True, GREEN)
            value.pack(side='right', padx=20)
            self.metrics.append(value)
        body = ctk.CTkFrame(parent, fg_color='transparent')
        body.grid(row=3, column=0, sticky='nsew', padx=24, pady=(0, 10))
        body.grid_rowconfigure(0, weight=1)
        body.grid_columnconfigure(1, weight=9, minsize=345)
        body.grid_columnconfigure(2, weight=11, minsize=385)
        self.cards = []
        self._profile(body)
        self._results(body)
        self._analysis(body)
        self.status = label(parent, '●  就绪  ·  设置画像，开始发现潜在客户。', 11, color=MUTED, anchor='w')
        self.status.grid(row=4, column=0, sticky='ew', padx=25, pady=(0, 12))

    def _card(self, parent, column, width=None):
        card = ctk.CTkFrame(parent, fg_color='white', corner_radius=14, border_width=1, border_color=LINE, **({'width': width} if width else {}))
        card.grid(row=0, column=column, sticky='nsew', padx=(0, 12) if column < 2 else 0)
        self.cards.append(card)
        return card

    def _profile(self, body):
        card = self._card(body, 0, 270)
        card.grid_propagate(False)
        card.grid_columnconfigure(0, weight=1)
        card.grid_rowconfigure(1, weight=1)
        label(card, '客户画像', 16, True).grid(row=0, column=0, sticky='w', padx=18, pady=(20, 10))
        form = SmoothScrollFrame(card, fg_color='white', corner_radius=0)
        form.grid(row=1, column=0, sticky='nsew', padx=8)
        self.profile_choice = ctk.CTkOptionMenu(form, values=list(self.service.profiles), command=self.load_profile, fg_color='#EAF3EE', button_color=GREEN, text_color=TEXT, height=38, corner_radius=8, dynamic_resizing=False)
        self.profile_choice.pack(fill='x', padx=4, pady=(4, 8))
        self.current_profile = deepcopy(next(iter(self.service.profiles.values())))
        self.profile_summary = ctk.CTkFrame(form, fg_color='transparent')
        self.profile_summary.pack(fill='x', padx=4, pady=(4, 8))
        self.summary_details_open = False
        self.refresh_profile_summary()
        actions = ctk.CTkFrame(card, fg_color='transparent')
        actions.grid(row=2, column=0, sticky='ew', padx=15, pady=14)
        actions.grid_columnconfigure((0, 1), weight=1)
        ctk.CTkButton(actions, text='编辑画像', fg_color='white', border_width=1, border_color=LINE, text_color=GREEN, hover_color='#EEF5F0', command=self.save_profile, height=33, corner_radius=8).grid(row=0, column=0, sticky='ew', padx=(0, 5))
        ctk.CTkButton(actions, text='＋ 新建', fg_color='white', border_width=1, border_color=LINE, text_color=MUTED, hover_color='#EEF5F0', command=self.new_profile, height=33, corner_radius=8).grid(row=0, column=1, sticky='ew')
        self.discover_button = ctk.CTkButton(actions, text='开始获客  →', fg_color=GREEN, hover_color='#116B4B', command=self.discover, height=42, corner_radius=9, font=('Microsoft YaHei UI', 14, 'bold'))
        self.discover_button.grid(row=1, column=0, columnspan=2, sticky='ew', pady=(10, 0))

    def _results(self, body):
        card = self._card(body, 1)
        card.grid_rowconfigure(2, weight=1)
        card.grid_columnconfigure(0, weight=1)
        head = ctk.CTkFrame(card, fg_color='transparent')
        head.grid(row=0, column=0, sticky='ew', padx=17, pady=(17, 10))
        label(head, '潜在客户', 16, True).pack(side='left')
        self.result_count = label(head, '等待获客', 11, color=MUTED)
        self.result_count.pack(side='right')
        self.filter = ctk.CTkSegmentedButton(card, values=['全部', '待分析', '已分析'], command=lambda _: self.render_rows(), selected_color='white', selected_hover_color='#FFFFFF', text_color=TEXT, unselected_color='#F0F4F1', unselected_hover_color='#E5EDE7', fg_color='#F0F4F1', height=34, corner_radius=8, border_width=3)
        self.filter.set('全部')
        self.filter.grid(row=1, column=0, sticky='ew', padx=17, pady=(0, 12))
        self.table = LeadCards(card)
        self.table.grid(row=2, column=0, sticky='nsew', padx=11)
        self.table.bind('<<TreeviewSelect>>', self.select_lead)
        self.table.bind('<Double-1>', lambda _: self.analyze())
        self.lead_info = label(card, '选择客户后查看联系人与匹配信息', 11, color=MUTED, justify='left', anchor='w', wraplength=340, height=82)
        self.lead_info.grid(row=3, column=0, sticky='ew', padx=20, pady=(12, 15))
        self.progress = ctk.CTkProgressBar(card, height=3, mode='indeterminate', progress_color=GREEN, fg_color='#EDF3EF')
        self.progress.grid(row=4, column=0, sticky='ew', padx=18, pady=(0, 12))
        self.progress.set(0)
        self.analyze_button = ctk.CTkButton(card, text='分析客户', command=self.analyze, state='disabled', fg_color=GREEN, hover_color='#116B4B', height=42, corner_radius=9, font=('Microsoft YaHei UI', 14, 'bold'))
        self.analyze_button.grid(row=5, column=0, sticky='ew', padx=18, pady=(0, 18))

    def _analysis(self, body):
        card = self._card(body, 2)
        card.grid_rowconfigure(1, weight=1)
        card.grid_columnconfigure(0, weight=1)
        head = ctk.CTkFrame(card, fg_color='transparent')
        head.grid(row=0, column=0, sticky='ew', padx=20, pady=(18, 12))
        label(head, '客户洞察', 16, True).pack(side='left')
        label(head, 'AI 分析 · 官网证据' if getattr(self.service, 'live', False) else 'AI 分析 · 演示', 10, color=GREEN, fg_color='#EDF7F1', corner_radius=6, width=95, height=25).pack(side='right')
        self.report = SmoothScrollFrame(card, fg_color='white', corner_radius=0)
        self.report.grid(row=1, column=0, sticky='nsew', padx=10)
        self.report.grid_columnconfigure(0, weight=1)
        self._empty_report('让每次沟通都有依据', '选择一位客户并完成分析，\n查看业务洞察与推荐的营销方向。')
        self.report.bind('<Configure>', self._resize_report, add='+')
        self.marketing_button = ctk.CTkButton(card, text='首次营销  →', command=self.first_marketing, state='disabled', fg_color=GREEN, hover_color='#116B4B', height=44, corner_radius=9, font=('Microsoft YaHei UI', 14, 'bold'))
        self.marketing_button.grid(row=2, column=0, sticky='ew', padx=18, pady=(10, 5))
        label(card, '自动带入客户、推荐模板、产品和邮件内容', 11, color=MUTED).grid(row=3, column=0, pady=(0, 14))

    def set_stage(self, stage):
        self._stage = stage
        if hasattr(self, 'steps'):
            for index, widget in enumerate(self.steps):
                widget.configure(text_color=GREEN if index <= stage else '#A4AFA9', font=('Microsoft YaHei UI', 11, 'bold' if index == stage else 'normal'))

    def _report_text(self, parent, text, size=12, bold=False, color=MUTED, **kwargs):
        widget = label(parent, text, size, bold, color, wraplength=320, justify='left', anchor='w', **kwargs)
        self._report_labels.append(widget)
        return widget

    def _resize_report(self, _event=None):
        width = max(230, self.report.winfo_width()-48)
        for widget in self._report_labels:
            if widget.winfo_exists() and int(widget.cget('wraplength')) != width:
                widget.configure(wraplength=width)

    def _empty_report(self, title, message):
        panel = ctk.CTkFrame(self.report, fg_color='#F7FAF8', corner_radius=12)
        panel.pack(fill='x', padx=5, pady=(16, 8))
        label(panel, '✧', 36, color='#9ABBA8').pack(pady=(40, 5))
        self._report_text(panel, title, 16, True, TEXT).pack(fill='x', padx=20, pady=(4, 12))
        self._report_text(panel, message, 12).pack(fill='x', padx=20, pady=(0, 35))

    def _report_section(self, title, text, color='#F7F9F7', title_color=TEXT):
        panel = ctk.CTkFrame(self.report, fg_color=color, corner_radius=10)
        panel.pack(fill='x', padx=5, pady=(0, 10))
        label(panel, title, 12, True, title_color).pack(anchor='w', padx=15, pady=(13, 6))
        self._report_text(panel, text, 12).pack(fill='x', padx=15, pady=(0, 14))

    def refresh_profile_summary(self):
        for child in self.profile_summary.winfo_children():
            child.destroy()
        p = self.current_profile
        if getattr(self.service, 'scope', None):
            account = self.service.scope.account_provider()
            label(self.profile_summary, '账号区域：'+str(account.get('region') or '全区域')+' · 国家自动选择', 10, color=GREEN).pack(anchor='w', pady=(0, 8))
        status = ctk.CTkFrame(self.profile_summary, fg_color='transparent')
        status.pack(fill='x', pady=(2, 9))
        for text, color, background in (
                ('● 启用' if p['is_enabled'] else '● 暂停', GREEN if p['is_enabled'] else MUTED, '#EAF5EE'),
                (p['priority']+'优先级', '#A7772C', '#FFF4DF')):
            label(status, text, 10, color=color, fg_color=background, corner_radius=6, height=24, width=70).pack(side='left', padx=(0, 6))
        quota = ctk.CTkFrame(self.profile_summary, fg_color='#F3F7F4', corner_radius=9)
        quota.pack(fill='x', pady=(0, 10))
        label(quota, '每日发现配额', 11, color=MUTED, height=18).pack(side='left', padx=12, pady=10)
        label(quota, str(p['daily_quota'])+' 家', 15, True, GREEN, height=20).pack(side='right', padx=12)

        def section(title):
            panel = ctk.CTkFrame(self.profile_summary, fg_color='white', corner_radius=9,
                                 border_width=1, border_color=LINE)
            panel.pack(fill='x', pady=(0, 9))
            label(panel, title, 12, True, height=18).pack(anchor='w', padx=12, pady=(10, 5))
            return panel

        market = section('目标客户')
        self.summary_tags(market, '市场', display_values('regions', p['regions']) + display_values('countries', p['countries']))
        self.summary_tags(market, '行业', display_values('industries', p['industries']))
        self.summary_tags(market, '企业', display_values('company_types', p['company_types']) + display_values('company_size', [p['company_size']]))
        product = section('产品匹配')
        self.summary_tags(product, '产品线', display_values('product_lines', p['product_lines']))
        self.summary_tags(product, '应用', display_values('applications', p['applications']))
        self.summary_tags(product, '联系人', display_values('contact_roles', p['contact_roles']))
        rules = section('AI 筛选条件')
        label(rules, f"业务条件 {len(p['required_signals'])} 条  ·  排除 {len(p['exclude_signals'])} 条", 11, color=MUTED, height=18).pack(anchor='w', padx=12, pady=(0, 5))
        def toggle():
            self.summary_details_open = not self.summary_details_open
            self.refresh_profile_summary()
        ctk.CTkButton(rules, text='收起规则  −' if self.summary_details_open else '查看规则  ＋',
                       fg_color='#F2F7F4', hover_color='#EAF3EE', text_color=GREEN, height=28,
                       command=toggle, font=('Microsoft YaHei UI', 11)).pack(fill='x', padx=10, pady=(0, 10))
        if self.summary_details_open:
            for title, key in (('业务关联与辅助条件', 'required_signals'), ('明确排除条件', 'exclude_signals')):
                label(rules, title, 11, True, GREEN).pack(anchor='w', padx=12)
                label(rules, '\n'.join('• '+value for value in p[key]) or '未设置', 11,
                      color=MUTED, wraplength=190, justify='left', anchor='w').pack(fill='x', padx=12, pady=(3, 10))

    def summary_tags(self, parent, title, values):
        label(parent, title, 10, color=MUTED, height=14).pack(anchor='w', padx=12, pady=(3, 2))
        holder = ctk.CTkFrame(parent, fg_color='transparent')
        holder.pack(fill='x', padx=10, pady=(0, 6))
        font = tkfont.Font(family='Microsoft YaHei UI', size=8)
        values = values or ['不限']
        shown = values[:4] + ([f'+{len(values)-4} 项'] if len(values) > 4 else [])
        line, used = None, 0
        for text in shown:
            text = text if len(text) <= 12 else text[:11]+'…'
            width = min(190, font.measure(text)+16)
            if line is None or used+width > 194:
                line = ctk.CTkFrame(holder, fg_color='transparent')
                line.pack(fill='x', pady=2)
                used = 0
            label(line, text, 11, color='#446458', fg_color='#F0F5F2', corner_radius=5,
                  width=width, height=24).pack(side='left', padx=(0, 4))
            used += width+4

    def profile(self):
        return deepcopy(self.current_profile)

    def load_profile(self, name):
        self.current_profile = deepcopy(self.service.profiles[name])
        self.refresh_profile_summary()

    def open_profile_editor(self, profile, original_name):
        if hasattr(self, 'editor') and self.editor.winfo_exists():
            self.editor.lift()
            return
        def saved(result):
            names = self.service.save_profile(result, original_name)
            self.profile_choice.configure(values=names)
            self.profile_choice.set(result['name'])
            self.load_profile(result['name'])
            self.status.configure(text='画像保存成功，已写入本地获客数据库。' if getattr(self.service, 'live', False) else '画像保存成功，仅保存在本次本地演示会话。', text_color=GREEN)
        self.editor = ProfileEditor(self.parent.winfo_toplevel(), profile, saved, scope=getattr(self.service, 'scope', None))

    def new_profile(self):
        profile = deepcopy(DEFAULT_PROFILE)
        number = 1
        while f'新客户画像 {number}' in self.service.profiles:
            number += 1
        profile['name'] = f'新客户画像 {number}'
        self.open_profile_editor(profile, None)

    def save_profile(self):
        self.open_profile_editor(self.profile(), self.current_profile['name'])

    def discover(self):
        if self.busy:
            return
        try:
            rows = self.service.discover(self.profile())
        except ValueError as error:
            self.status.configure(text=str(error), text_color='#B44B38')
            return
        self.busy = True
        self.set_stage(1)
        self.discover_button.configure(text='正在匹配演示客户…', state='disabled')
        self.analyze_button.configure(state='disabled')
        self.marketing_button.configure(state='disabled')
        self.progress.start()
        def complete():
            self.rows = rows
            self.busy = False
            self.discover_button.configure(text='再次获客  →', state='normal')
            self.progress.stop(); self.progress.set(0)
            self.filter.set('全部')
            self.render_rows()
            self.update_metrics()
            self.result_count.configure(text=f'{len(rows)} 位候选客户')
            self.status.configure(text=f'演示匹配完成，共 {len(rows)} 家。按市场、行业、企业类型和规模筛选固定样例；其他条件仅保存，未真实搜索或 AI 判断。', text_color=MUTED)
            if rows:
                self.table.selection_set(rows[0]['id'])
                self.select_lead()
            else:
                self.selected = None
                self.lead_info.configure(text='演示样例中暂无符合条件的客户。\n可编辑画像并清空市场、行业等筛选继续体验。')
        self.parent.after(750, complete)

    def update_metrics(self):
        analyzed = sum(row['id'] in self.service.analyses for row in self.rows)
        for widget, value in zip(self.metrics, (len(self.rows), analyzed, analyzed)):
            widget.configure(text=str(value))

    def render_rows(self):
        prior = self.selected
        self.table.delete(*self.table.get_children())
        for row in self.rows:
            status = '已分析' if row['id'] in self.service.analyses else '待分析'
            if self.filter.get() not in ('全部', status):
                continue
            live = getattr(self.service, 'live', False)
            displayed_status = self.service.analyses.get(row['id'], {}).get('decision', {}).get('grade', status) if live else status
            displayed_score = '—' if live and row['id'] not in self.service.analyses else str(row['score'])
            self.table.insert('', 'end', iid=row['id'], values=(row['name'], row['country'], displayed_score, displayed_status))
        if prior in self.table.get_children():
            self.table.selection_set(prior)
            self.select_lead()
        elif self.table.get_children():
            self.table.selection_set(self.table.get_children()[0])
            self.select_lead()
        else:
            self.selected = None
            self.analyze_button.configure(state='disabled')
            self.marketing_button.configure(state='disabled')
            self.show_report(None)

    def select_lead(self, _event=None):
        selection = self.table.selection()
        if not selection:
            return
        self.selected = selection[0]
        lead = self.service.leads[self.selected]
        self.lead_info.configure(text=f'{lead["customer_type"]}  ·  {lead["size"]}\n{lead["website"]}\n{lead["contact"]}  /  {lead["role"]}\n{lead["duplicate"]}  ·  {lead["owner"]}')
        self.analyze_button.configure(state='disabled' if self.busy else 'normal')
        self.marketing_button.configure(state='normal' if not self.busy and self.selected in self.service.analyses else 'disabled')
        self.set_stage(2 if self.selected in self.service.analyses else 1)
        self.show_report(self.service.analyses.get(self.selected))

    def analyze(self):
        if self.busy or not self.selected:
            return
        identity = self.selected
        self.busy = True
        self.progress.start()
        self.analyze_button.configure(state='disabled', text='正在整理客户洞察…')
        self.marketing_button.configure(state='disabled')
        self.discover_button.configure(state='disabled')
        def complete():
            self.service.analyze(identity)
            self.busy = False
            self.progress.stop(); self.progress.set(0)
            self.analyze_button.configure(text='重新分析客户')
            self.discover_button.configure(state='normal')
            self.render_rows(); self.update_metrics(); self.select_lead()
            self.status.configure(text='演示分析已完成。可检查右侧建议，再点击“首次营销”联动现有邮件生成器。', text_color=GREEN)
        self.parent.after(950, complete)

    def show_report(self, result):
        marker = (self.selected, id(result) if result else None)
        if marker == self._report_identity:
            return
        self._report_identity = marker
        self._report_labels = []
        self.report._stop_scroll()
        for child in self.report.winfo_children():
            child.destroy()
        if not result:
            name = self.service.leads[self.selected]['name'] if self.selected else '发现客户，再开启沟通'
            self._empty_report(name, '点击“分析客户”，了解业务场景、\n可能的应用需求和推荐的沟通切入点。')
            self.report._parent_canvas.yview_moveto(0)
            return
        lead, strategy = result['lead'], result['strategy']
        if getattr(self.service, 'live', False):
            strategy = dict(strategy, models=[], product_policy='template_default')
        hero = ctk.CTkFrame(self.report, fg_color='white', corner_radius=0)
        hero.pack(fill='x', padx=7, pady=(5, 14))
        self._report_text(hero, lead['name'], 19, True, TEXT).pack(fill='x', pady=(0, 5))
        label(hero, lead['country']+'  ·  '+lead['customer_type']+'  ·  首次接触', 11, color=MUTED).pack(anchor='w')
        excluded = result.get('decision', {}).get('grade') == '排除'
        score_color = '#B44B38' if excluded else GREEN
        score = ctk.CTkFrame(hero, fg_color='#FFF0EC' if excluded else '#EDF7F1', corner_radius=8)
        score.pack(fill='x', pady=(14, 0))
        label(score, '已排除 · 匹配度' if excluded else '画像匹配度', 12, True, score_color).pack(side='left', padx=13, pady=12)
        label(score, str(lead['score'])+' / 100', 16, True, score_color).pack(side='right', padx=13)
        self._report_section('画像判断结论' if getattr(self.service, 'live', False) else '为什么值得关注', result['fit'])
        if getattr(self.service, 'live', False):
            from modules.marketing.discovery import CHANNELS
            source = self.service.leads.get(self.selected, {}).get('discovery_source', {})
            self._report_section('发现来源 · 线索不等同于业务事实',
                '渠道：'+CHANNELS.get(source.get('channel', 'website'), '企业官网')+'\n来源页面：'+
                str(source.get('source_url') or source.get('url') or lead.get('url', '未记录'))+'\n'+
                '后续匹配结论以读取到的企业官网证据为依据。')
        self._report_section('官网事实 · 已核对引用' if getattr(self.service, 'live', False) else '已知信息  ·  演示资料', '\n'.join('• '+item for item in result['facts']))
        from modules.marketing.report_details import contact_details, email_advice
        self._report_section('联系方式 · 官网公开资料' if getattr(self.service, 'live', False) else '联系方式 · 演示资料',
            contact_details(self.service.leads.get(self.selected, lead), live=getattr(self.service, 'live', False)))
        self._report_section('潜在需求  ·  待确认', '\n'.join('• '+item for item in result['inferences']), '#FFF8EB', '#96702C')
        self._report_section('建议从这里开启沟通', strategy['reason'], '#EFF7F2', GREEN)
        proposal = ctk.CTkFrame(self.report, fg_color='#F4F7F5', corner_radius=10)
        proposal.pack(fill='x', padx=5, pady=(0, 10))
        label(proposal, '推荐邮件方案', 12, True).pack(anchor='w', padx=15, pady=(13, 5))
        self._report_text(proposal, '使用模板：'+strategy['template'], 14, True, GREEN).pack(fill='x', padx=15, pady=(0, 5))
        self._report_text(proposal, '点击“首次营销”后，邮件生成器将自动选择此模板。', 11).pack(fill='x', padx=15, pady=(0, 10))
        self._report_text(proposal, '邮件正文编写建议', 12, True).pack(fill='x', padx=15, pady=(0, 5))
        self._report_text(proposal, email_advice(dict(result, strategy=strategy)), 12).pack(fill='x', padx=15, pady=(0, 10))
        chips = ctk.CTkFrame(proposal, fg_color='transparent')
        chips.pack(fill='x', padx=12)
        for index, model in enumerate(strategy['models']):
            chip = label(chips, model, 11, color=TEXT, fg_color='white', corner_radius=6, height=27)
            chip.grid(row=index//2, column=index%2, sticky='w', padx=3, pady=3)
        self._report_text(proposal, '产品沿用你维护的模板，营销模块只生成针对性正文。' if strategy.get('product_policy') == 'template_default' else '推荐型号需进一步确认具体规格。', 11).pack(fill='x', padx=15, pady=(8, 13))
        evidence = ctk.CTkFrame(self.report, fg_color='white', corner_radius=0)
        source = self._report_text(evidence, result['evidence'], 11)
        source.pack(fill='x', padx=12, pady=10)
        def toggle_source():
            if evidence.winfo_manager():
                evidence.pack_forget()
                source_button.configure(text='查看来源与核实说明  ＋')
            else:
                evidence.pack(fill='x', padx=5)
                source_button.configure(text='收起来源与核实说明  −')
        source_button = ctk.CTkButton(self.report, text='查看来源与核实说明  ＋', command=toggle_source, fg_color='white', hover_color='#F3F7F4', text_color=MUTED, anchor='w', height=34)
        source_button.pack(fill='x', padx=5, pady=(0, 10))
        self._resize_report()
        self.report._parent_canvas.yview_moveto(0)

    def first_marketing(self):
        if self.selected and self.selected in self.service.analyses:
            self.set_stage(3)
            self.on_marketing(self.service.first_marketing(self.selected))
