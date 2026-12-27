"""Optional isolated Tk/WebView2 experiment. No install, production login or KULON entry change."""
import argparse
from importlib.metadata import version
import sys
from pathlib import Path
import threading
from uuid import uuid4


def probe_download_destination(url, suggested, origin, directory):
    """Only this sample's generated PNG/EML blobs may reach its dedicated output directory."""
    if not url.startswith(f'blob:{origin}/'):
        return False
    name = Path(suggested).name
    if Path(name).suffix.lower() not in ('.png', '.eml'):
        return False
    name = ''.join('_' if char in '<>:"/\\|?*' or ord(char) < 32 else char for char in name)
    directory = directory.resolve()
    directory.mkdir(parents=True, exist_ok=True)
    return str(directory / f'{uuid4().hex[:8]}-{name[:120]}')

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--node', required=True, type=Path)
    parser.add_argument('--downloads', type=Path, default=Path(__file__).resolve().parents[2] /
                        'docs/handover-audit/stage3-workspace/email-webview-probe/downloads')
    args = parser.parse_args()
    try:
        from tkwry import WebView, WebSession
        if version('tkwry') != '0.1.9':
            raise ImportError('this experiment requires reviewed tkwry 0.1.9')
    except ImportError as error:
        print(f'Embedded experiment unavailable: {error}. No dependency was installed.', file=sys.stderr)
        return 2
    import tkinter as tk
    from tkinter import ttk
    from modules.email.demo_server import create_server
    with create_server(args.node) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        web = None
        root = None
        session = None
        try:
            session = WebSession(ephemeral=True)
            root = tk.Tk()
            root.title('KULON 邮件内嵌技术验证（合成数据，非正式客户端）')
            root.geometry('1280x850')
            status = tk.StringVar(value='验证缩放、焦点、切换标签及下载；不连接生产。')
            ttk.Label(root, textvariable=status).pack(fill='x')
            toolbar = ttk.Frame(root)
            toolbar.pack(fill='x')
            ttk.Button(toolbar, text='缩小验证窗口', command=lambda: root.geometry('980x700')).pack(side='left')
            ttk.Button(toolbar, text='恢复验证窗口', command=lambda: root.geometry('1280x850')).pack(side='left')
            tabs = ttk.Notebook(root)
            tabs.pack(fill='both', expand=True)
            host_tab, email_tab = ttk.Frame(tabs), ttk.Frame(tabs)
            tabs.add(host_tab, text='宿主焦点验证')
            tabs.add(email_tab, text='邮件编辑器')
            tabs.select(email_tab)
            ttk.Label(host_tab, text='从邮件页切回后，应仍可在此输入中文。').pack()
            ttk.Entry(host_tab).pack(fill='x')
            frame = tk.Frame(email_tab)
            frame.pack(fill='both', expand=True)
            # No native RPC is exposed; all synthetic actions use the fixed loopback API.
            origin = f'http://127.0.0.1:{server.server_port}'
            web = WebView(frame, url=f'{origin}/email/web/', untrusted=True, session=session,
                          clipboard=True, hotkeys_zoom=True,
                          on_download=lambda download: probe_download_destination(
                              download.url, download.suggested_dest, origin, args.downloads),
                          on_download_complete=lambda download, success: status.set(
                              f'下载{"完成" if success else "失败"}：{download.dest}'),
                          on_download_failed=lambda download: status.set('下载失败，请保留错误现象。'))
            web.when_failed(lambda error: status.set(f'内嵌创建失败，未打开外部浏览器：{error}'))
            print(f'TK PROBE tkwry=0.1.9 port={server.server_port} session=ephemeral', flush=True)
            root.mainloop()
        finally:
            server.shutdown()
            thread.join(timeout=5)
            if web is not None:
                try:
                    web.destroy()
                except tk.TclError:
                    pass
            if session is not None:
                session.close()
            if root is not None:
                try:
                    root.destroy()
                except tk.TclError:
                    pass
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
