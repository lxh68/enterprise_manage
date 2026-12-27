"""Local marketing UI review. No AI API, real prospect search or production connection."""
import argparse
import json
import os
from pathlib import Path
import sys
import tkinter as tk
from types import SimpleNamespace

SOURCE = Path(__file__).resolve().parents[1]
REPOSITORY = SOURCE.parent
WORK = REPOSITORY / 'docs/handover-audit/stage3-workspace/marketing-ui-20261029'
sys.path.insert(0, str(SOURCE))
runtime = REPOSITORY / 'docs/handover-audit/stage3-workspace/email-webview-probe/Lib/site-packages'
sys.path.insert(0, str(runtime))
WORK.mkdir(parents=True, exist_ok=True)
os.environ.update(LOCALAPPDATA=str(WORK / 'local'), APPDATA=str(WORK / 'roaming'),
                  KULONTOOL_DATA_DIR=str(WORK / 'data'), KULONTOOL_BUSINESS_ROOT=str(WORK / 'files'),
                  KULONTOOL_SHARED_ROOT=str(WORK / 'unused'), KULONTOOL_FUMAMX_CONFIG_FILE=str(WORK / 'unused.json'))

import customtkinter as ctk
from ui import feedback
from ui.theme_setup import setup_appearance, configure_ttk_light_style
from ui.marketing_demo_component import MarketingDemoComponent, GREEN, BG, label
from modules.marketing.demo import DemoMarketingService
from modules.marketing.demo_email_host import create_demo_email


class MarketingPreview:
    def __init__(self, root, smoke=False, live=False, credentials_path=None, region='欧洲区'):
        self.root, self.smoke = root, smoke
        self.live = live
        self.email = None
        self.baseline_set = False
        self.smoke_ok = False
        self.layout_ok = True
        self.scroll_ok = True
        root.title('KULON Tool · 智能营销获客 v2（交叉业务规则）' if live else 'KULON Tool · 客户画像 · 单表单优化版（本地演示）')
        root.geometry(f'{min(1660, root.winfo_screenwidth()-40)}x{min(930, root.winfo_screenheight()-90)}+20+20')
        root.minsize(1280, 730)
        root.configure(fg_color=BG)
        root.grid_rowconfigure(1, weight=1)
        root.grid_columnconfigure(1, weight=1)
        bar = ctk.CTkFrame(root, fg_color='#FFF9ED', corner_radius=0, height=32)
        bar.grid(row=0, column=0, columnspan=2, sticky='ew')
        label(bar, '真实获客 · Serper / AI 按操作产生用量 · 数据本地保存 · 生产客户库未接入 · 邮件使用验证签名，不发送' if live else '本地预览  ·  客户、联系方式与分析报告为演示数据  ·  未接搜索和 AI，不发送邮件', 11, color='#9A7A40').pack(pady=5)
        side = ctk.CTkFrame(root, fg_color='#142E25', corner_radius=0, width=180)
        side.grid(row=1, column=0, sticky='ns'); side.pack_propagate(False)
        brand = ctk.CTkFrame(side, fg_color='transparent')
        brand.pack(fill='x', padx=17, pady=(29, 6))
        label(brand, 'K', 18, True, 'white', fg_color=GREEN, corner_radius=9, width=34, height=34).pack(side='left')
        label(brand, 'KULON', 20, True, 'white').pack(side='left', padx=9)
        label(side, '营销工作台', 11, color='#80998A').pack(anchor='w', padx=20, pady=(0, 32))
        label(side, '工作空间', 10, color='#80998A').pack(anchor='w', padx=20, pady=(0, 9))
        self.nav = {}
        for key, title, subtitle in [('marketing', '智能营销获客', '画像 · 发现 · 分析'), ('email', '邮件生成器', '复用现有图文编辑器')]:
            button = ctk.CTkButton(side, text=title+'\n'+subtitle, height=66, width=156, anchor='w', corner_radius=9,
                                  fg_color='transparent', hover_color='#254438', text_color='white',
                                  font=('Microsoft YaHei UI', 12), command=lambda k=key: self.show(k))
            button.pack(padx=10, pady=5)
            self.nav[key] = button
        session = ctk.CTkFrame(side, fg_color='#203D30', corner_radius=10)
        session.pack(side='bottom', fill='x', padx=13, pady=18)
        label(session, '●  本地获客工作区' if live else '●  演示工作区', 11, True, '#C7DFD0').pack(anchor='w', padx=12, pady=(12, 4))
        label(session, '结果持久保存到本机' if live else '数据在本次会话保留', 10, color='#8CA997').pack(anchor='w', padx=12, pady=(0, 12))
        self.container = ctk.CTkFrame(root, fg_color=BG, corner_radius=0)
        self.container.grid(row=1, column=1, sticky='nsew')
        self.container.grid_rowconfigure(0, weight=1); self.container.grid_columnconfigure(0, weight=1)
        self.pages = {key: ctk.CTkFrame(self.container, fg_color=BG, corner_radius=0) for key in self.nav}
        if live:
            from modules.marketing.providers import Credentials, SerperSearch, WebsiteReader
            from modules.marketing.store import MarketingStore
            from modules.marketing.service import AcquisitionService
            from modules.marketing.customer_policy import RegionScope
            from ui.marketing_live_component import LiveMarketingComponent
            credentials = Credentials.load(credentials_path or Path.home() / 'Desktop/key.txt')
            self.preview_account = {'username': 'local-region-preview', 'role': 'salesperson', 'enabled': True, 'region': region}
            self.service = AcquisitionService(MarketingStore(WORK / 'acquisition.sqlite3'),
                SerperSearch(credentials), WebsiteReader(), credentials,
                scope=RegionScope(lambda: dict(self.preview_account)))
            label(bar, '本地模拟账号区域：'+region+' · 未连接正式登录', 11, color='#9A7A40').pack(pady=(0, 5))
            self.marketing = LiveMarketingComponent(self.pages['marketing'], self.service, self.open_first_marketing)
        else:
            self.service = DemoMarketingService()
            self.marketing = MarketingDemoComponent(self.pages['marketing'], self.service, self.open_first_marketing)
        email_top = ctk.CTkFrame(self.pages['email'], fg_color='white', corner_radius=0)
        email_top.pack(fill='x')
        ctk.CTkButton(email_top, text='← 返回客户洞察', width=145, height=36, corner_radius=8, fg_color=GREEN, command=lambda: self.show('marketing')).pack(side='left', padx=15, pady=11)
        self.email_note = label(email_top, '现有邮件生成器 · 可修改模板、产品及正文', 12, color='#6C7E77')
        self.email_note.pack(side='left', padx=12)
        self.email_parent = tk.Frame(self.pages['email'], bg='white')
        self.email_parent.pack(fill='both', expand=True)
        root.protocol('WM_DELETE_WINDOW', self.close)
        self.show('marketing')
        if smoke:
            root.after(600, self._smoke_start)
            root.after(35000, self.close)

    def show(self, page):
        for key, frame in self.pages.items():
            if key != page:
                frame.grid_remove()
            self.nav[key].configure(fg_color='#E8F4EC' if key == page else 'transparent', text_color='#185B3C' if key == page else '#ADC4B5')
        self.pages[page].grid(row=0, column=0, sticky='nsew')
        self.pages[page].tkraise()
        if page == 'email' and self.email is None:
            self.email = create_demo_email(self.email_parent, WORK / 'downloads')
            self.wait_ready(lambda: None)

    def wait_ready(self, callback, attempt=0):
        if self.email is None or self.email._closed:
            return
        if attempt >= 100:
            self.email_note.configure(text='邮件演示尚未就绪，请关闭窗口后重新启动验证。')
            return
        if not self.email._view.ready:
            self.root.after(250, lambda: self.wait_ready(callback, attempt+1))
            return
        def receive(raw):
            if json.loads(raw) is True:
                if not self.baseline_set:
                    self.email._view.eval_js('kulonMarketingDemo.markClean()')
                    self.baseline_set = True
                callback()
            else:
                self.root.after(250, lambda: self.wait_ready(callback, attempt+1))
        self.email._view.eval_js_with_callback('Boolean(globalThis.kulonMarketingDemo?.ready())', receive,
            on_error=lambda _error: self.root.after(250, lambda: self.wait_ready(callback, attempt+1)))

    def open_first_marketing(self, draft):
        self.show('email')
        self.email_note.configure(text='正在带入客户分析结果和推荐内容…')
        def ready():
            def dirty_result(raw):
                if json.loads(raw) and not feedback.askyesno('替换当前未保存邮件？', '邮件生成器中有已修改的内容。是否用本次客户分析结果替换？', parent=self.root):
                    self.email_note.configure(text='已保留当前邮件；可返回客户分析。')
                    return
                data = json.dumps(draft, ensure_ascii=True)
                self.email._view.eval_js('globalThis.kulonMarketingDemoApplied=null;kulonMarketingDemo.apply('+data+').catch(()=>{globalThis.kulonMarketingDemoApplied="ERROR"})')
                self._wait_handoff(draft)
            self.email._view.eval_js_with_callback('kulonMarketingDemo.dirty()', dirty_result)
        self.wait_ready(ready)

    def _wait_handoff(self, draft, attempt=0):
        def receive(raw):
            value = json.loads(raw)
            if value == draft['company']:
                self.email_note.configure(text='已带入 '+draft['company']+' · 首次营销 · 内容可编辑，尚未发送')
                if self.smoke:
                    self.root.after(2500, lambda: self._smoke_check(draft))
            elif value == 'ERROR' or attempt > 60:
                self.email_note.configure(text='演示内容带入失败，请返回客户分析后重试。')
            else:
                self.root.after(250, lambda: self._wait_handoff(draft, attempt+1))
        self.email._view.eval_js_with_callback('globalThis.kulonMarketingDemoApplied || ""', receive)

    def _smoke_start(self):
        self.marketing.save_profile()
        editor = self.marketing.editor
        editor.update_idletasks()
        assert len(editor.fields) + len(editor.multi_buttons) == 14
        assert len(editor.sections) == 4 and not hasattr(editor, 'tabs')
        editor.form._parent_canvas.yview_moveto(1)
        editor.update_idletasks()
        assert editor.fields['is_enabled'] is not None
        editor.form._parent_canvas.yview_moveto(0)
        editor.select_multi('countries')
        selector = editor.selector
        selector.search.insert(0, 'DE')
        selector.render()
        assert sum(bool(check.winfo_manager()) for _, _, check in selector.checks) == 1
        assert selector.variables['NL'].get()
        selector.save()
        editor.fields['required_signals'].insert('end', '\n界面验证条件')
        editor.save()
        assert not editor.winfo_exists()
        assert self.marketing.profile()['required_signals'][-1] == '界面验证条件'
        print('PROFILE EDITOR PASS: 14 fields, search preserves selections, save roundtrip', flush=True)
        self.marketing.discover()
        self.root.after(1200, self.marketing.analyze)
        self.root.after(2300, self._smoke_layout)
        self.root.after(3200, self.marketing.first_marketing)

    def _smoke_layout(self):
        self.root.geometry('1280x760')
        self.root.update_idletasks()
        page = self.pages['marketing']
        edge = page.winfo_rootx()+page.winfo_width()
        self.layout_ok = all(card.winfo_rootx() >= page.winfo_rootx() and card.winfo_rootx()+card.winfo_width() <= edge+2 for card in self.marketing.cards)
        self.marketing.filter.set('已分析'); self.marketing.render_rows()
        self.marketing.filter.set('待分析'); self.marketing.render_rows()
        self.marketing.filter.set('全部'); self.marketing.render_rows()
        self.marketing.table.selection_set(self.marketing.rows[0]['id'])
        self.marketing.select_lead()
        self.root.update_idletasks()
        report = self.marketing.report
        start = report._parent_canvas.yview()[0]
        report._mouse_wheel_all(SimpleNamespace(widget=report, delta=-120))
        def finished():
            self.scroll_ok = report._parent_canvas.yview()[0] > start and report._scroll_job is None
            print('MARKETING UI CHECK '+json.dumps({'cards_fit_1280':self.layout_ok, 'smooth_scroll':self.scroll_ok,
                  'selection_restored':self.marketing.selected==self.marketing.rows[0]['id']}),flush=True)
        self.root.after(420, finished)

    def _smoke_check(self, draft):
        script = "({company:document.getElementById('company-name').value,template:document.getElementById('template-select').value,count:document.getElementById('previous-count').value,products:document.querySelectorAll('.selected-item').length,subject:document.getElementById('email-subject-input').value,preview:document.getElementById('email-preview').srcdoc.includes("+json.dumps(draft['company'])+")})"
        def receive(raw):
            state = json.loads(raw)
            self.smoke_ok = (state['company'] == draft['company'] and state['template'] == draft['template_id']
                             and state['count'] == '0' and state['products'] == len(draft['models'])
                             and state['subject'] == draft['content']['subject'] and state['preview'] and self.layout_ok and self.scroll_ok)
            print('MARKETING HANDOFF '+('PASS ' if self.smoke_ok else 'FAIL ')+json.dumps(state), flush=True)
            self.close()
        self.email._view.eval_js_with_callback(script, receive)

    def close(self):
        if self.live:
            self.marketing.close()
        if self.email is not None:
            self.email.close()
        try:
            self.root.destroy()
        except Exception:
            pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--smoke', action='store_true')
    parser.add_argument('--live', action='store_true', help='Use configured providers; persist results locally')
    parser.add_argument('--credentials-file', type=Path, help='Read credentials without copying them')
    from modules.marketing.customer_policy import REGION_COUNTRIES
    parser.add_argument('--region', choices=list(REGION_COUNTRIES), default='欧洲区', help='Local simulated account region, not production authentication')
    args = parser.parse_args()
    if args.smoke and args.live:
        parser.error('--smoke uses fixtures only; live API verification is a separate bounded check')
    setup_appearance('light', 'kulon')
    root = ctk.CTk()
    configure_ttk_light_style(root)
    app = MarketingPreview(root, args.smoke, args.live, args.credentials_file, args.region)
    print('LOCAL MARKETING UI READY: '+('real providers; local persistence; no production customer access or sending' if args.live else 'fictional data; no AI or production connection'), flush=True)
    root.mainloop()
    return 0 if not args.smoke or app.smoke_ok else 1


if __name__ == '__main__':
    raise SystemExit(main())
