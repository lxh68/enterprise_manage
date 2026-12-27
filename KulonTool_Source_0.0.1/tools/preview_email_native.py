"""Isolated native-RPC sample; optional real reference catalog with synthetic login."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from modules.email.application import PrepareEmail
from modules.email.demo_server import DemoAccess, DemoCatalog, RECORDS, ROOT, VERSION
from modules.email.domain import EmailRequest, require
from modules.email.native_bridge import NativeEmailBridge
from modules.email.vendor.registry import TEMPLATE_IDS


class SyntheticClient:
    """Client-shaped fixture. Never imports account storage or opens a connection."""
    def __init__(self, catalog=None):
        self.username = 'synthetic-A'
        self.token = uuid4().hex
        self.catalog = catalog

    def call(self, operation, body=None):
        require(bool(self.token), 'synthetic session logged out', 'SESSION_EXPIRED')
        if operation == 'email.bootstrap':
            result = {'contract_version': 'email-v1', 'catalog_version': self.catalog.version if self.catalog else VERSION,
                      'signatures': [{'id': 'demo-only', 'label': '合成身份（仅验证签名样式）'}],
                      'selected_signature_id': 'demo-only', 'categories': ['合成验证目录'],
                      'templates': list(TEMPLATE_IDS), 'export_available': True}
            if self.catalog:
                result['categories'] = self.catalog.search(limit=1)['categories']
                result['notice'] = '真实明纬目录 · 历史报价仅供参考，发送前核价 · 测试会话与示例签名 · 不发送邮件'
        elif operation == 'email.products':
            require(set(body) == {'query', 'category', 'image_only', 'offset', 'limit'}, 'invalid filters')
            if self.catalog:
                return self.catalog.search(**body)
            rows = [dict(row) for row in RECORDS if body['query'].strip().upper() in row['model']
                    and (not body['category'] or row['category'] == body['category'])
                    and (not body['image_only'] or row['imageUrl'])]
            offset, limit = body['offset'], body['limit']
            require(0 <= offset and 1 <= limit <= 200, 'invalid pagination')
            result = {'products': rows[offset:offset + limit], 'total': len(rows),
                      'hasMore': offset + limit < len(rows), 'catalog_version': VERSION}
        elif operation == 'email.prepare':
            result = PrepareEmail(DemoAccess(), self.catalog or DemoCatalog()).execute(EmailRequest.from_payload(body))
        else:
            raise ValueError('unsupported synthetic operation')
        # Deliberately log operation names only, never session or editable content.
        print(f'SYNTHETIC RPC {operation} OK', flush=True)
        return result


def placeholder_renderer(node):
    """Explicit sample injection; the production factory has no default renderer."""
    node = Path(node).resolve()
    require(node.is_file(), 'existing Node executable required')

    def render(data, format):
        worker = subprocess.run([str(node), str(ROOT / 'demo_worker.mjs')],
            input=json.dumps({'data': data, 'format': format}).encode('utf-8'),
            capture_output=True, timeout=30, check=True,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        return json.loads(worker.stdout)
    return render


def check(node, catalog=None):
    from modules.email.node_renderer import NodeEmailRenderer
    client = SyntheticClient(catalog)
    bridge = NativeEmailBridge(client, NodeEmailRenderer(node) if catalog else placeholder_renderer(node))
    bootstrap = bridge.bootstrap()
    assert bootstrap['ok'] and bootstrap['result']['export_available']
    assert len(bridge.products({'q': 'RSP', 'imageOnly': 'false'})['result']['products']) >= 2
    request = {'contract_version': 'email-v1', 'catalog_version': catalog.version if catalog else VERSION,
               'template_id': 'classic-brand', 'salesperson_id': 'demo-only',
               'products': [{'brand': 'MEANWELL', 'model': RECORDS[0]['model']}],
               'content': {'client': {}, 'compatibility_mode': False}, 'format': 'preview'}
    assert bridge.prepare(request)['ok']
    for format, kind in (('eml', 'eml'), ('png', 'png-render-input')):
        result = bridge.export(dict(request, format=format))
        assert result['ok'], result
        assert result['result']['kind'] == kind and result['result']['body']
    client.token = ''
    assert bridge.prepare(request)['error']['code'] == 'SESSION_EXPIRED'
    client.token, client.username = uuid4().hex, 'synthetic-B'
    assert bridge.bootstrap()['error']['code'] == 'SESSION_EXPIRED'
    assert NativeEmailBridge(client).bootstrap()['ok']
    bridge.close()
    assert bridge.bootstrap()['error']['code'] == 'CLOSED'
    print(f'CHECK PASS: prepare, {"real-image" if catalog else "placeholder"} exports, logout, switch, close', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--node', required=True, type=Path)
    parser.add_argument('--catalog', type=Path, help='explicit read-only catalog-v1 snapshot; login remains synthetic')
    parser.add_argument('--check', action='store_true', help='validate fixture and exports without opening Tk')
    parser.add_argument('--smoke-seconds', type=int, default=0, help='automatically close this test window')
    parser.add_argument('--probe-editing', action='store_true', help='check focus and scroll while editing synthetic copy')
    parser.add_argument('--downloads', type=Path, default=Path(__file__).resolve().parents[2] /
                        'docs/handover-audit/stage3-workspace/email-webview-probe/native-downloads')
    args = parser.parse_args()
    from modules.email.catalog import CatalogSnapshot
    from modules.email.node_renderer import NodeEmailRenderer
    catalog = CatalogSnapshot(args.catalog.read_bytes()) if args.catalog else None
    if args.check:
        check(args.node, catalog)
        return 0

    import tkinter as tk
    from tkinter import ttk
    from modules.email.desktop import EmailDesktopModule

    root = tk.Tk()
    root.title('KULON 邮件真实目录验证 · 滚动修复版（测试会话）' if catalog else 'KULON 原生通信验证 · 启动修复版（合成会话）')
    root.geometry('1280x850')
    banner = (f'真实明纬目录：{catalog.search(limit=1)["total"]} 个型号；图片保留来源；历史报价发送前需核价；测试会话，不发送邮件。'
              if catalog else '隔离样机：合成账号和5个示例产品；导出图片为占位图；不连接生产账号、不发送邮件。')
    ttk.Label(root, text=banner).pack(fill='x')
    status = tk.StringVar(value='合成账号 A；通过原生 RPC 调用 Python。')
    ttk.Label(root, textvariable=status).pack(fill='x')
    toolbar = ttk.Frame(root)
    toolbar.pack(fill='x')
    tabs = ttk.Notebook(root)
    tabs.pack(fill='both', expand=True)
    host, email = ttk.Frame(tabs), ttk.Frame(tabs)
    tabs.add(host, text='宿主焦点验证')
    tabs.add(email, text='原生邮件模块')
    tabs.select(email)
    ttk.Label(host, text='切回宿主后在此输入中文，检查焦点。').pack()
    ttk.Entry(host).pack(fill='x')
    client = SyntheticClient(catalog)
    renderer = NodeEmailRenderer(args.node) if catalog else placeholder_renderer(args.node)
    module = None
    page_checks = []
    editing_checks = []
    theme = tk.StringVar(value='light')

    def probe_editing(view):
        view.eval_js("""(() => {
          const field = document.querySelector('[data-description]');
          const stage = document.querySelector('.email-stage');
          field.scrollIntoView({block:'center'}); field.focus({preventScroll:true});
          stage.scrollTop = 350;
          field.value = 'Scroll position verification only.';
          field.setSelectionRange(field.value.length, field.value.length);
          window.__editingProbe = {field, y:window.scrollY, top:stage.scrollTop, max:stage.scrollHeight-stage.clientHeight, cursor:field.selectionStart};
          window.__editingProbe.userActions = [];
          for (const name of ['wheel','pointerdown','keydown']) window.addEventListener(name, event => {
            if (event.isTrusted) window.__editingProbe.userActions.push(event.type);
          }, {once:true});
          field.dispatchEvent(new Event('input', {bubbles:true}));
          field.dispatchEvent(new Event('change', {bubbles:true}));
        })()""")
        def inspect():
            if module is None or module._view is not view or module._closed:
                return
            script = """(() => {
              const p=window.__editingProbe, field=document.querySelector('[data-description]');
              const frame=document.getElementById('email-preview'), stage=document.querySelector('.email-stage');
              return {same_field:p.field===field, focus:document.activeElement===field,
                cursor:p.cursor===field.selectionStart, page_scroll:Math.abs(p.y-window.scrollY)<2,
                preview_scroll:Math.abs(p.top-stage.scrollTop)<2,
                copy_applied:frame.contentDocument.body.textContent.includes('Scroll position verification only.'),
                page_before:p.y,page_after:window.scrollY,preview_before:p.top,preview_after:stage.scrollTop,
                max_before:p.max,max_after:stage.scrollHeight-stage.clientHeight,
                user_actions:p.userActions,
                no_inner_scroll:frame.contentDocument.documentElement.scrollHeight<=frame.clientHeight+2};
            })()"""
            def received(raw):
                checks = json.loads(raw)
                passed = all(value for value in checks.values() if isinstance(value, bool))
                editing_checks.append(passed)
                print(f'NATIVE EDITING CHECK {"PASS" if passed else "FAIL"}: {checks}', flush=True)
            view.eval_js_with_callback(script, received)
        root.after(1500, inspect)

    def check_page(view):
        if module is None or module._view is not view or module._closed:
            return
        script = """({templates: document.getElementById('template-select').options.length,
          signatures: document.getElementById('salesperson-select').options.length,
          thumbnails: document.querySelectorAll('.product-card img').length,
          description_fields: document.querySelectorAll('[data-description]').length,
          preview: !!document.getElementById('email-preview').contentDocument?.body?.children.length,
          source: document.getElementById('email-preview').srcdoc.length,
          failed: document.getElementById('environment-banner').textContent === '邮件模块连接失败'})"""
        def received(raw):
            state = json.loads(raw)
            passed = state['templates'] > 0 and state['signatures'] > 1 and state['preview'] and not state['failed']
            page_checks.append(passed)
            print(f'NATIVE PAGE CHECK {"PASS" if passed else "FAIL"}: {state}', flush=True)
            if passed and args.probe_editing:
                probe_editing(view)
        view.eval_js_with_callback(script, received,
            on_error=lambda _error: (page_checks.append(False), print('NATIVE PAGE CHECK ERROR', flush=True)))

    def reopen():
        nonlocal module
        if module is not None:
            module.close()
            module = None
        for child in email.winfo_children():
            child.destroy()
        if not client.token:
            client.token = uuid4().hex
        module = EmailDesktopModule(email, client, args.downloads, renderer=renderer,
                                    theme=theme.get(), allow_experimental_runtime=True)
        view = module._view
        def ready():
            print('NATIVE VIEW READY', flush=True)
            root.after(3000, lambda: check_page(view))
        view.when_ready(ready)
        print(f'NATIVE SAMPLE port={module._server.server_port} theme={theme.get()}', flush=True)
        status.set(f'{client.username}；已重新打开模块，下载目录：{args.downloads.resolve()}')

    def logout():
        client.token = ''
        status.set('已模拟登出：请修改主题或搜索产品，旧页面应提示登录失效；然后点重新打开。')

    def switch():
        client.username = 'synthetic-B' if client.username.endswith('A') else 'synthetic-A'
        client.token = uuid4().hex
        status.set('已模拟换账号：旧页面应提示登录失效；点重新打开后应恢复。')

    def close():
        if module is not None:
            module.close()
            assert not module._thread.is_alive(), 'static listener did not stop'
        root.destroy()
        print('NATIVE SAMPLE CLOSED: view/session/listener released', flush=True)

    ttk.Button(toolbar, text='模拟登出', command=logout).pack(side='left')
    ttk.Button(toolbar, text='模拟切换账号', command=switch).pack(side='left')
    ttk.Button(toolbar, text='关闭并重新打开模块', command=reopen).pack(side='left')
    ttk.Checkbutton(toolbar, text='深色宿主（重新打开后生效）', variable=theme,
                    onvalue='dark', offvalue='light').pack(side='left')
    ttk.Button(toolbar, text='缩小窗口', command=lambda: root.geometry('980x700')).pack(side='left')
    root.protocol('WM_DELETE_WINDOW', close)
    try:
        reopen()
        if args.smoke_seconds:
            if args.smoke_seconds >= 12:
                root.after(args.smoke_seconds * 1000 // 3, reopen)
                def reopen_dark():
                    theme.set('dark')
                    reopen()
                root.after(args.smoke_seconds * 2000 // 3, reopen_dark)
            root.after(args.smoke_seconds * 1000, close)
        root.mainloop()
    finally:
        if module is not None:
            module.close()
    if args.smoke_seconds and (len(page_checks) < (3 if args.smoke_seconds >= 12 else 1) or not all(page_checks)):
        return 1
    if args.probe_editing and (len(editing_checks) != len(page_checks) or not all(editing_checks)):
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
