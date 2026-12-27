"""Dedicated test-edition entry. Never starts the legacy shared-file edition."""
import os
from pathlib import Path
import sys


def configure_service(root):
    import ntpath
    if ntpath.splitdrive(str(root))[0].upper() == 'T:' or str(root).startswith(('\\\\', '//')):
        raise ValueError('测试版不能使用公司共享盘')
    root = Path(root).resolve()
    if root.drive.upper() == 'T:' or str(root).startswith(('\\\\', '//')):
        raise ValueError('测试版不能使用公司共享盘')
    os.environ.update(KULONTOOL_CONTROLLED_ROLE='service',
        KULONTOOL_DATA_DIR=str(root / 'Data'), KULONTOOL_BUSINESS_ROOT=str(root / 'Files'),
        KULONTOOL_SHARED_ROOT=str(root / 'Unused'),
        KULONTOOL_FUMAMX_CONFIG_FILE=str(root / 'Data/fumamx_public.json'),
        LOCALAPPDATA=str(root / 'Local'))
    return root


def configure_client():
    from urllib.parse import urlsplit
    address = urlsplit(os.environ.get('KULONTOOL_SERVICE_URL', 'http://127.0.0.1:8765'))
    if address.scheme != 'http' or address.hostname != '127.0.0.1':
        raise ValueError('本轮测试客户端只连接本机回环测试服务，不连接局域网或生产服务')
    os.environ['KULONTOOL_CONTROLLED_ROLE'] = 'client'
    os.environ['KULONTOOL_CLIENT_EDITION'] = 'test'
    os.environ.pop('KULONTOOL_SERVICE_CA_BUNDLE', None)
    # Do not inherit a staff edition's shared Secret configuration.
    os.environ['KULONTOOL_FUMAMX_CONFIG_FILE'] = str(Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'KulonToolControlledTest/unused_fumamx.json')
    os.environ.setdefault('KULONTOOL_SERVICE_URL', 'http://127.0.0.1:8765')


def service_ui():
    import tkinter as tk
    from tkinter import messagebox, simpledialog, ttk
    import threading
    root_path = Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'KulonTool_ControlledService_Test'
    configure_service(root_path)
    from core import auth
    from controlled.authority import Authority
    from controlled.http_server import make_server
    from utils.json_storage import file_lock
    import config
    from utils.json_storage import save_json_data
    from copy import deepcopy
    window = tk.Tk()
    window.title('KULON 受控服务测试控制台 — 仅本机')
    window.geometry('640x300')
    frame = ttk.Frame(window, padding=20)
    frame.pack(fill='both', expand=True)
    ttk.Label(frame, text='本机功能测试服务（不是内网生产部署）', font=('', 13, 'bold')).pack(anchor='w')
    ttk.Label(frame, text='监听：127.0.0.1:8765\n全新测试数据目录：\n' + str(root_path), wraplength=590).pack(anchor='w', pady=12)
    ttk.Label(frame, text='不会读取原版账号、共享盘或旧 Secret。首次使用请设置测试 Admin 密码。\n同一 Windows 用户仍能访问此目录，真实权限隔离须部署到独立服务身份。', wraplength=590).pack(anchor='w')
    status = tk.StringVar(value='尚未启动')
    ttk.Label(frame, textvariable=status).pack(anchor='w', pady=8)
    runtime = {}

    def stop():
        server = runtime.pop('server', None)
        if server:
            server.shutdown()
            server.server_close()
        guard = runtime.pop('guard', None)
        if guard:
            guard.__exit__(None, None, None)
        window.destroy()

    def start():
        if runtime.get('server'):
            return
        try:
            guard = file_lock(root_path / 'service-process', timeout=0)
            guard.__enter__()
            runtime['guard'] = guard
            if not auth.ensure_default_admins():
                raise ValueError('测试账号不可用。请保留文件并检查；不会开放重新初始化。')
            if auth.admin_setup_status() == 'pending':
                password = simpledialog.askstring('初始化测试 Admin', '设置测试密码（至少6位；勿使用生产密码）：', show='*', parent=window)
                confirmation = simpledialog.askstring('确认密码', '再次输入测试密码：', show='*', parent=window) if password else None
                if not password or password != confirmation:
                    raise ValueError('初始化取消或两次密码不一致')
                ok, message = auth.initialize_admin_password(password)
                password = confirmation = None
                if not ok:
                    raise ValueError(message)
            if auth.admin_setup_status() != 'ready':
                raise ValueError('测试账号状态异常，服务拒绝启动')
            authority = Authority()
            # Public manufacturer catalogue only. No business or legacy data import.
            product_path = Path(config.PRODUCTS_BACKEN_FILE)
            if not product_path.exists():
                import json
                public = json.loads(Path(config.BUNDLED_PRODUCTS_BACKEN_FILE).read_text(encoding='utf-8'))
                if not save_json_data(product_path, public):
                    raise OSError('公开产品目录初始化失败')
            server = make_server(authority)
            runtime['server'] = server
            threading.Thread(target=server.serve_forever, daemon=True).start()
            status.set('服务已启动。请保持本窗口打开，再运行客户端。')
        except Exception as exc:
            guard = runtime.pop('guard', None)
            if guard:
                guard.__exit__(None, None, None)
            messagebox.showerror('服务未启动', str(exc), parent=window)
    ttk.Button(frame, text='启动测试服务 / 首次初始化', command=start).pack(side='left', pady=8)
    ttk.Button(frame, text='停止并退出', command=stop).pack(side='right', pady=8)
    window.protocol('WM_DELETE_WINDOW', stop)
    window.mainloop()


def main():
    if '--test-service' in sys.argv:
        service_ui()
    else:
        configure_client()
        from main import main as desktop_main
        desktop_main()


if __name__ == '__main__':
    main()
