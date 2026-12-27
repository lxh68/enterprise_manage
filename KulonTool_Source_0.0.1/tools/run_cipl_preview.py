"""Local-only manual review host and desktop. Never connects to production."""
import argparse
import json
import os
from pathlib import Path
import ssl
import subprocess
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('server', 'desktop'))
    parser.add_argument('--root', required=True, type=Path)
    parser.add_argument('--pi', type=Path)
    parser.add_argument('--catalog', type=Path, help='Explicit local product catalog for manual packing review')
    parser.add_argument('--support', action='store_true', help='Open employee support tab and a local administrator site')
    args = parser.parse_args()
    source = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(source))
    root = args.root.resolve()
    # A new, explicit local workspace is mandatory; never reuse company data.
    if root.drive.upper() == 'T:' or str(root).startswith(('\\\\', '//')):
        raise ValueError('Preview requires a local folder')
    root.mkdir(parents=True, exist_ok=True)
    os.environ.update(LOCALAPPDATA=str(root/'local'), APPDATA=str(root/'roaming'),
                      TEMP=str(root/'temp'), TMP=str(root/'temp'), PYTHONDONTWRITEBYTECODE='1')
    (root/'temp').mkdir(exist_ok=True)
    password = 'Kulon-Preview-2026!'
    if args.mode == 'server':
        from controlled.server_config import prepare_root, configure_environment
        service = root/'service'
        prepare_root(service, initialize=True)
        configure_environment(service)
        from core import auth
        import config
        if args.catalog:
            catalog_path = args.catalog.resolve()
            if catalog_path.drive.upper() == 'T:' or str(catalog_path).startswith(('\\\\', '//')):
                raise ValueError('Preview catalog must be a local copy')
            catalog = json.loads(catalog_path.read_text(encoding='utf-8-sig'))
            if not isinstance(catalog, dict) or not isinstance(catalog.get('products'), list):
                raise ValueError('Invalid preview product catalog')
        if auth.admin_setup_status() != 'ready':
            if not auth.ensure_default_admins() or not auth.initialize_admin_password(password)[0]:
                raise RuntimeError('Preview account could not be initialized')
        if args.support:
            if not auth.get_user('Preview'):
                if not auth.add_user('Preview','本机验证业务员','salesperson',password,[])[0]:
                    raise RuntimeError('Preview employee could not be initialized')
            from controlled.departments import DepartmentStore
            from utils import json_storage
            departments = DepartmentStore(service/'data')
            policy = departments.load()
            policy['assignments']['preview'] = 'sales'
            if not json_storage.save_json_data(departments.filename,policy):
                raise RuntimeError('Preview department could not be initialized')
        if args.catalog:
            # Bootstrap must finish while the new data root is still empty.
            Path(config.PRODUCTS_BACKEN_FILE).write_text(json.dumps(catalog,ensure_ascii=False),encoding='utf-8')
        if args.pi:
            from core.pi_importer import import_pi_from_file
            from utils.data_handler import save_json_data
            order = import_pi_from_file(str(args.pi.resolve()))
            order.update(created_by='Admin', created_at='2026-10-27 12:00')
            save_json_data(config.ORDER_FILE, {'orders':[order]})
        from controlled.authority import Authority
        from controlled.service_http import make_service_server
        openssl = Path('C:/Program Files/Git/usr/bin/openssl.exe')
        cert, key = root/'preview-ca.pem', root/'preview-only.key'
        certificate_config = root/'openssl.cnf'
        certificate_config.write_text('[req]\ndistinguished_name=dn\n[dn]\n', encoding='ascii')
        if not cert.exists():
            subprocess.run([str(openssl),'req','-x509','-newkey','rsa:2048','-sha256','-nodes','-days','2',
                            '-config',str(certificate_config),'-subj','/CN=KULON-Local-Preview',
                            '-addext','subjectAltName=IP:127.0.0.1','-addext','basicConstraints=critical,CA:TRUE',
                            '-keyout',str(key),'-out',str(cert)],check=True,capture_output=True)
        authority = Authority(local_documents=True, department_access=True)
        server = make_service_server(authority, port=0)
        admin_server = None
        admin_url = ''
        if args.support:
            import threading
            admin_server = make_service_server(authority,port=0)
            threading.Thread(target=admin_server.serve_forever,daemon=True,name='local-support-admin').start()
            admin_url = f'http://127.0.0.1:{admin_server.server_port}/support/'
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(str(cert), str(key))
        accept = server.get_request
        def secure_accept():
            connection, address = accept()
            try:
                connection.settimeout(10)
                return context.wrap_socket(connection, server_side=True), address
            except OSError:
                connection.close()
                raise
        server.get_request = secure_accept
        settings = {'service_url':f'https://127.0.0.1:{server.server_port}', 'ca_bundle':str(cert)}
        (root/'client-service.json').write_text(json.dumps(settings), encoding='utf-8')
        (root/'ready.json').write_text(json.dumps({'pid':os.getpid(), 'admin_url':admin_url, **settings}), encoding='utf-8')
        print('Local manual preview ready: ' + settings['service_url'], flush=True)
        try:
            server.serve_forever(poll_interval=.3)
        finally:
            server.server_close()
            if admin_server:
                admin_server.shutdown();admin_server.server_close()
    else:
        from controlled.client_settings import configure_client
        configure_client(root/'client-service.json')
        from core.auth import authenticate
        user, message = authenticate('Preview' if args.support else 'Admin', password)
        if not user:
            raise RuntimeError('Local preview login failed: ' + message)
        import customtkinter as ctk
        from ui.theme_setup import setup_appearance, configure_ttk_light_style
        from config import save_user_settings
        output = root/'Output'
        output.mkdir(exist_ok=True)
        save_user_settings({'theme_settings':{'appearance_mode':'light','color_theme':'kulon'},
                            'output_dir':str(output),'close_behavior':'exit'})
        setup_appearance('light', 'kulon')
        window = ctk.CTk()
        configure_ttk_light_style(window)
        from utils.icon_loader import apply_window_icon
        window._preview_icon = apply_window_icon(window)
        from ui.main_window import InvoiceApp
        app = InvoiceApp(window, current_user=user)
        window.title('KULON Tool · 本机预览 · '+('BUG 工单与处理通知' if args.support else '表格分隔与双击编辑')+'（非生产）')
        def open_cipl():
            window.geometry('1500x900')
            if args.support:
                app.notebook.select(app._tab_frames['BUG 提交'])
                window.deiconify();window.lift()
                return
            app.notebook.select(app._tab_frames['工作台'])
            app._show_workbench_page(2)
            component = app.cipl_component
            component.refresh_order_list()
            numbers = list(component._cipl_order_map)
            if numbers:
                component._set_selected_invoice_nos([numbers[0]])
                component.load_pi_data_for_cipl()
            window.deiconify()
            window.lift()
        window.after(350, open_cipl)
        (root/'desktop.json').write_text(json.dumps({'pid':os.getpid(),'output':str(output)}), encoding='utf-8')
        window.mainloop()


if __name__ == '__main__':
    main()
