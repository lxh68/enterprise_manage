"""Thread-safe acquisition UI. Network/business work is injected through service."""
from copy import deepcopy
import queue
import threading
import time
import customtkinter as ctk
from ui import feedback
from ui.marketing_demo_component import MarketingDemoComponent, label, GREEN, MUTED, TEXT
from modules.marketing.providers import ProviderError
from modules.marketing.rules import conditions, RULE_VERSION
from modules.marketing.discovery import CHANNELS


# Verified with the configured AI gateway using both schema and plain JSON
# requests; DeepSeek models answer through the official DeepSeek API.
# Keep the server's broader allowlist for existing saved tasks.
AVAILABLE_MODELS = ('gpt-6.1-sol', 'gpt-5.6-sol', 'deepseek-flash', 'deepseek-v4-pro')


class AcquisitionDialog(ctk.CTkToplevel):
    def __init__(self, owner, component):
        super().__init__(owner)
        self.component = component
        self.title('获客任务 · 多渠道搜索与预算')
        self.geometry('780x650')
        self.minsize(720, 580)
        self.transient(owner)
        label(self, '开始一批真实客户搜索', 22, True).pack(anchor='w', padx=25, pady=(22, 7))
        label(self, '仅保存到本地；会调用 Serper / AI 产生用量，不会发送邮件。', 12, color=MUTED).pack(anchor='w', padx=25)
        form = ctk.CTkFrame(self, fg_color='white', corner_radius=12)
        form.pack(fill='x', padx=24, pady=14)
        self.inputs = {}
        for title, key, values, initial in (
            ('本批新增企业上限', 'batch', ['1', '3', '5', '10', '20'], '3'),
            ('搜索请求上限', 'searches', ['1', '2', '3', '5', '8'], '3'),
            ('分析模型', 'model', list(AVAILABLE_MODELS),
             component.service.model if component.service.model in AVAILABLE_MODELS else AVAILABLE_MODELS[0])):
            row = ctk.CTkFrame(form, fg_color='transparent')
            row.pack(fill='x', padx=16, pady=8)
            label(row, title, 12).pack(side='left')
            widget = ctk.CTkOptionMenu(row, values=values, width=230, fg_color='#EAF3EE', text_color=TEXT,
                                      button_color=GREEN, command=lambda _: self.refresh_plan())
            widget.set(initial)
            widget.pack(side='right')
            self.inputs[key] = widget
        self.ai_plan = ctk.CTkCheckBox(form, text='AI 优化官网搜索词（额外 1 次 AI 请求，保留其他渠道）', fg_color=GREEN)
        self.ai_plan.pack(anchor='w', padx=16, pady=(8, 15))
        self.log = ctk.CTkTextbox(self, height=230, font=('Microsoft YaHei UI', 12), wrap='word')
        self.log.pack(fill='both', expand=True, padx=24, pady=(0, 10))
        self.note = label(self, '来源页仅提供线索；每次搜索最多读取 2 个来源页、各提取 5 个官网；官网补查也计入搜索预算。', 11, color=MUTED, wraplength=640, justify='left')
        self.note.pack(anchor='w', padx=25)
        actions = ctk.CTkFrame(self, fg_color='transparent')
        actions.pack(fill='x', padx=24, pady=18)
        self.start_button = ctk.CTkButton(actions, text='执行搜索', fg_color=GREEN, height=38, command=self.start)
        self.start_button.pack(side='right')
        self.stop_button = ctk.CTkButton(actions, text='停止任务', fg_color='#926644', height=38, command=component.stop_task, state='disabled')
        self.stop_button.pack(side='right', padx=9)
        self.resume_button = ctk.CTkButton(actions, text='继续上次任务', fg_color='#507568', height=38,
            width=120, command=self.resume)
        self.resume_button.pack(side='left', padx=(0, 8))
        ctk.CTkButton(actions, text='关闭', fg_color='#7A8982', height=38, width=80, command=self.withdraw).pack(side='left')
        self.protocol('WM_DELETE_WINDOW', self.withdraw)
        self.refresh_plan()

    def settings(self):
        return {'batch': int(self.inputs['batch'].get()), 'searches': int(self.inputs['searches'].get()),
                'model': self.inputs['model'].get(), 'ai_plan': bool(self.ai_plan.get())}

    def refresh_plan(self):
        if len(self.inputs) < 3:
            return
        plan = self.component.service.plan(self.component.profile(), int(self.inputs['searches'].get()))
        text = '多渠道搜索计划 · 已搜索记录会影响渠道轮换与翻页\n\n'
        text += '\n\n'.join(f"{i+1}. [{p['gl']} · {CHANNELS.get(p.get('channel', 'website'), '企业官网')} · 第 {p.get('page', 1)} 页]\n{p['q']}" for i, p in enumerate(plan))
        text += '\n\n渠道累计效果（新增为待分析候选，不代表已匹配）\n'
        for row in self.component.service.channel_stats().values():
            text += f"{row['label']}：请求 {row['requests']} · 新增 {row['added']} · 重复 {row['duplicates']} · 读取失败 {row['read_failures']} · 分析推荐 {row['recommended']}\n"
        self.log.configure(state='normal')
        self.log.delete('1.0', 'end')
        self.log.insert('1.0', text)
        self.log.configure(state='disabled')

    def append(self, text):
        self.log.configure(state='normal')
        self.log.insert('end', '\n'+text)
        self.log.see('end')
        self.log.configure(state='disabled')

    def running(self, active):
        self.start_button.configure(state='disabled' if active else 'normal')
        self.stop_button.configure(state='normal' if active else 'disabled')
        for widget in self.inputs.values():
            widget.configure(state='disabled' if active else 'normal')
        self.ai_plan.configure(state='disabled' if active else 'normal')
        self.resume_button.configure(state='disabled' if active else 'normal')

    def start(self):
        self.component.start_discovery(self.settings())

    def resume(self):
        task = self.component.service.resumable(self.component.profile())
        if not task:
            self.append('没有可继续的失败、停止或中断任务。')
            return
        self.append('继续上次任务：沿用原画像、计划和预算；保留已获取的企业。')
        self.component.start_discovery({**task['settings'], 'resume_id': task['id']})


class LiveMarketingComponent(MarketingDemoComponent):
    def _analysis(self, body):
        super()._analysis(body)
        heading = self.cards[2].grid_slaves(row=0, column=0)[0]
        for widget in heading.winfo_children():
            if isinstance(widget, ctk.CTkLabel) and str(widget.cget('text')).startswith('AI 分析'):
                widget.pack_forget()
        self.analysis_model_choice = ctk.CTkOptionMenu(heading, values=list(AVAILABLE_MODELS), width=180, height=28,
            fg_color='#EAF3EE', button_color=GREEN, text_color=TEXT)
        self.analysis_model_choice.set(self.service.model if self.service.model in AVAILABLE_MODELS else AVAILABLE_MODELS[0])
        self.analysis_model_choice.pack(side='right')

    def __init__(self, parent, service, on_marketing):
        self.events = queue.Queue()
        self.operation = None
        self.dialog = None
        self.closed = False
        super().__init__(parent, service, on_marketing)
        self.rows = list(service.leads.values())
        self.render_rows()
        self.update_metrics()
        self.result_count.configure(text=f'{len(self.rows)} 家本地候选企业')
        self.status.configure(text='真实获客 · 本地保存 · 生产客户归属未接入 · 首次使用请小批量验证。')
        if getattr(service, 'remote', False):
            self.status.configure(text='账号区域自动选国 · 后台核查孚盟 · 客户统计表保存在个人设置目录。')
        self.grade_choice = ctk.CTkOptionMenu(self.cards[1], values=['全部判断', '优先推荐', '一般推荐', '待核实', '排除'],
            command=lambda _: self.render_rows(), width=110, height=26, fg_color='#EEF5F0', button_color=GREEN, text_color=TEXT)
        self.grade_choice.place(relx=1, x=-18, y=15, anchor='ne')
        self.result_count.configure(text='')
        self.review_button = ctk.CTkButton(self.cards[2], text='确认资料与客户归属', command=self.review,
            height=32, fg_color='#EAF3EE', text_color=GREEN, hover_color='#DCECDF')
        self.review_button.grid(row=3, column=0, sticky='ew', padx=18, pady=(0, 12))
        parent.after(100, self.poll)

    def open_profile_editor(self, profile, original_name):
        if self.busy:
            self.status.configure(text='任务运行中，请完成或停止后再修改画像。')
            return
        super().open_profile_editor(profile, original_name)
        self.editor.title('编辑客户画像 · 本地持久保存')
        for child in self.editor.winfo_children():
            if isinstance(child, ctk.CTkLabel) and '本次本地演示会话' in str(child.cget('text')):
                child.configure(text='14 个业务字段 · 多选留空表示不限 · 保存到本地获客数据库')
        for section in self.editor.sections:
            for child in section.winfo_children():
                if isinstance(child, ctk.CTkLabel) and '当前演示只保存条件' in str(child.cget('text')):
                    child.configure(text='每行一条；AI 将逐条判断，并附上可核对的官网原文')

    def load_profile(self, name):
        super().load_profile(name)
        if hasattr(self, 'status'):
            self.status.configure(text='画像已从本地数据库载入。')

    def discover(self):
        if self.busy:
            if self.operation == 'discover':
                self.stop_task()
            return
        if self.dialog and self.dialog.winfo_exists():
            self.dialog.deiconify()
            self.dialog.refresh_plan()
            self.dialog.lift()
        else:
            self.dialog = AcquisitionDialog(self.parent.winfo_toplevel(), self)

    def launch(self, operation, work):
        if self.busy:
            return
        self.busy, self.operation = True, operation
        self.started_at, self.last_elapsed = time.monotonic(), 0
        self.progress.start()
        self.analyze_button.configure(state='disabled')
        self.marketing_button.configure(state='disabled')
        self.analysis_model_choice.configure(state='disabled')
        self.discover_button.configure(text='停止获客' if operation == 'discover' else '任务执行中…',
                                       state='normal' if operation == 'discover' else 'disabled')
        if hasattr(self, 'review_button'):
            self.review_button.configure(state='disabled')
        def run():
            try:
                result = work()
                self.events.put(('done', operation, result))
            except Exception as error:
                safe = str(error) if isinstance(error, (ProviderError, ValueError)) else '任务执行失败，已保存已有结果，请重试。'
                self.events.put(('error', operation, safe))
        threading.Thread(target=run, name='kulon-marketing-'+operation, daemon=True).start()

    def start_discovery(self, settings):
        if self.busy:
            return
        snapshot = deepcopy(self.profile())
        if not snapshot['is_enabled']:
            self.dialog.append('该画像已暂停，请启用后再执行。')
            return
        self.dialog.running(True)
        self.dialog.append('开始任务；停止会等待当前请求结束。')
        self.launch('discover', lambda: self.service.discover(snapshot, settings,
            lambda text, added, calls: self.events.put(('progress', text, (added, calls)))))

    def stop_task(self):
        if self.operation == 'discover':
            self.service.stop()
            self.status.configure(text='正在停止，等待当前网络请求结束；已保存结果会保留。')
            if self.dialog:
                self.dialog.append('已请求停止。')

    def analyze(self):
        if not self.busy and self.selected:
            identity = self.selected
            self.service.leads[identity]['analysis_model'] = self.analysis_model_choice.get()
            self.status.configure(text='正在根据官网证据逐条分析画像条件…')
            self.launch('analyze', lambda: self.service.analyze(identity,
                lambda text: self.events.put(('analysis_progress', text, None))))

    def first_marketing(self):
        if not self.busy and self.selected:
            identity = self.selected
            if not self.service.can_market(identity):
                self.status.configure(text='请先点击“确认资料与客户归属”，再生成首次营销草稿。')
                return
            self.status.configure(text='正在基于已核实事实生成首次营销草稿…')
            self.launch('draft', lambda: self.service.first_marketing(identity))

    def review(self):
        if self.busy or not self.selected:
            return
        if self.selected not in self.service.analyses:
            self.status.configure(text='请先完成客户分析。')
            return
        prompt = '后台将再次核查孚盟客户库；已有、疑似重复或无法核查时不放行。\n请确认官网依据及客户资料。草稿不会自动发送。' if getattr(self.service, 'remote', False) else '尚未自动核查生产客户库和负责人。\n请确认你已人工检查客户归属、重复情况及分析依据。\n允许为当前企业生成首次营销草稿？草稿不会自动发送。'
        if feedback.askyesno('确认客户资料', prompt, parent=self.parent.winfo_toplevel()):
            if getattr(self.service, 'remote', False):
                identity = self.selected
                self.launch('review', lambda: self.service.confirm_candidate(identity))
                return
            try:
                self.service.confirm_candidate(self.selected)
            except ValueError as error:
                self.status.configure(text=str(error))
                return
            self.select_lead()
            self.update_metrics()
            self.status.configure(text='人工确认已记录，可以生成首次营销草稿。', text_color=GREEN)

    def select_lead(self, event=None):
        super().select_lead(event)
        if self.selected:
            stale = self.selected in self.service.analyses and not self.service.analysis_is_current(self.selected)
            if not self.busy:
                saved_model = self.service.leads[self.selected].get('analysis_model', self.service.model)
                self.analysis_model_choice.set(saved_model if saved_model in AVAILABLE_MODELS else AVAILABLE_MODELS[0])
            ready = not self.busy and self.service.can_market(self.selected)
            excluded = self.service.analyses.get(self.selected, {}).get('decision', {}).get('grade') == '排除'
            groups = (sum(not r.get('requires_registry', False) for r in conditions(self.service.leads[self.selected]['profile']))+4)//5
            self.analyze_button.configure(text=f'{"按新规则重新分析" if stale else "分析客户"} · {groups} 组 / 截断自动拆分')
            self.marketing_button.configure(state='normal' if ready else 'disabled',
                text='规则已更新 · 请重新分析' if stale else '已排除 · 暂不生成邮件' if excluded else '首次营销  →', fg_color=GREEN if ready else '#EEF2EF')
            if hasattr(self, 'review_button'):
                self.review_button.configure(state='normal' if not self.busy and not stale and not excluded and self.selected in self.service.analyses else 'disabled',
                    text='规则已更新，请先重新分析' if stale else '该企业不符合画像' if excluded else '已人工确认 · 可重新确认' if self.service.leads[self.selected].get('reviewed') else '确认资料与客户归属')

    def render_rows(self):
        all_rows = self.rows
        if hasattr(self, 'grade_choice') and self.grade_choice.get() != '全部判断':
            self.rows = [r for r in all_rows if self.service.analyses.get(r['id'], {}).get('decision', {}).get('grade') == self.grade_choice.get()]
        try:
            super().render_rows()
        finally:
            self.rows = all_rows

    def update_metrics(self):
        analyzed = sum(row['id'] in self.service.analyses for row in self.rows)
        ready = sum(self.service.can_market(row['id']) for row in self.rows)
        for widget, value in zip(self.metrics, (len(self.rows), analyzed, ready)):
            widget.configure(text=str(value))

    def show_report(self, result):
        if result and result.get('rules_version') != RULE_VERSION:
            marker = (self.selected, id(result))
            if getattr(self, '_stale_source_marker', None) != marker:
                self._stale_source_marker = marker
                self._stale_display = dict(result, fit='【旧规则结果】请按新规则重新分析，历史结论暂不作为营销依据。\n'+result['fit'])
            result = self._stale_display
        super().show_report(result)

    def poll(self):
        if self.closed or not self.parent.winfo_exists():
            return
        try:
            while True:
                kind, operation, payload = self.events.get_nowait()
                if kind == 'analysis_progress':
                    self.analysis_phase = operation
                    self.status.configure(text=operation, text_color=MUTED)
                    continue
                if kind == 'progress':
                    self.status.configure(text=f'{operation[:120]} · 新增 {payload[0]} 家 / 搜索 {payload[1]} 次', text_color=MUTED)
                    if self.dialog and self.dialog.winfo_exists():
                        self.dialog.append(operation)
                    continue
                self.busy, self.operation = False, None
                self.progress.stop()
                self.progress.set(0)
                self.discover_button.configure(state='normal', text='开始获客  →')
                self.analysis_model_choice.configure(state='normal')
                if self.dialog and self.dialog.winfo_exists():
                    self.dialog.running(False)
                self.service.reload()
                self.rows = list(self.service.leads.values())
                self._report_identity = None
                self.render_rows()
                self.update_metrics()
                if kind == 'error':
                    self.status.configure(text=payload, text_color='#B44B38')
                    if self.dialog and self.dialog.winfo_exists():
                        self.dialog.append('失败：'+payload+' 已有结果保留，可重试。')
                elif operation == 'draft':
                    self.status.configure(text='首次营销草稿已生成，正在带入邮件生成器。', text_color=GREEN)
                    self.on_marketing(payload)
                else:
                    self.status.configure(text='任务完成；结果已保存到本地。可查看分析依据后确认客户。', text_color=GREEN)
                    if operation == 'discover' and self.dialog and self.dialog.winfo_exists():
                        self.dialog.append('任务结束，结果已保存。')
                if getattr(self.service, 'remote', False):
                    note = self.service.report_error or ('客户统计表：'+str(self.service.report_path))
                    self.status.configure(text=str(self.status.cget('text'))+'  '+note,
                        text_color='#B44B38' if self.service.report_error else GREEN)
        except queue.Empty:
            pass
        if self.busy and self.operation in ('analyze', 'draft'):
            elapsed = int(time.monotonic()-self.started_at)
            if elapsed >= self.last_elapsed+5:
                self.last_elapsed = elapsed
                phase = getattr(self, 'analysis_phase', '正在逐条分析官网证据') if self.operation == 'analyze' else '正在生成首次营销草稿'
                self.status.configure(text=f'{phase} · 已等待 {elapsed} 秒 · 不会自动重复调用', text_color=MUTED)
        self.parent.after(100, self.poll)

    def close(self):
        self.closed = True
        try:
            self.service.stop()
        except (OSError, ValueError):
            pass
