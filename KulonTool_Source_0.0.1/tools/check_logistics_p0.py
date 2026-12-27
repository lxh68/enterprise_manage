"""Local integration check. Run as a separate process, optionally with --webview."""
import argparse
import json
import logging
import os
from pathlib import Path
import secrets
import sqlite3
import sys
from tempfile import TemporaryDirectory
import threading
import time

SOURCE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE))


def wait_for_view(root, component, expression):
    results = []
    pending = False
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        root.update()
        if results:
            pending = False
            if json.loads(results.pop()) is True:
                return
        view = getattr(component.module, 'view', None)
        if view and not pending:
            try:
                view.eval_js_with_callback(expression, results.append)
                pending = True
            except RuntimeError:
                pass
        time.sleep(.03)
    raise AssertionError(f'WebView did not reach expected state on {component.page}: {expression}')


def check_webviews(client, pages):
    import tkinter as tk
    from ui.icons import nav_icon
    from ui.logistics_component import LogisticsComponent

    root = tk.Tk()
    try:
        for index, (page, title) in enumerate(pages.items()):
            root.geometry('640x480' if index % 2 else '1100x700')
            parent = tk.Frame(root)
            parent.pack(fill='both', expand=True)
            component = LogisticsComponent(None, page, client)
            component.setup(parent)
            component.on_show()
            assert nav_icon(root, 'logistics-' + page, '#ffffff')
            selector = '.quotation-heading h1' if page == 'quotation' else '.el-main .el-card h1'
            if page in ('shipment', 'tracking'):
                selector = '.shipping h1'
            elif page == 'receiving':
                selector = '.receiving h2'
            elif page == 'statistics':
                selector = '.statistics h2'
                title = '按发货方式统计交付情况'
            account_selector = '.account' if page == 'shipment' else '.el-header'
            ready = (
                f"document.querySelector({json.dumps(selector)})?.textContent.trim().endsWith({json.dumps(title)})"
                f" && document.querySelector('{account_selector}')?.innerText.toLowerCase().includes({json.dumps(client.username)})"
                " && document.documentElement.scrollWidth <= window.innerWidth"
            )
            try:
                wait_for_view(root, component, ready)
                if index == 0:
                    for status in ('maintenance', 'enabled'):
                        catalog = client.call('catalog.read')
                        row = next(r for r in catalog['document']['modules'] if r['id'] == 'logistics.' + page)
                        row['status'] = status
                        client.call('catalog.save', catalog)
                        if status == 'maintenance':
                            component._notify_visibility(True)
                            wait_for_view(root, component, "!!document.querySelector('.el-alert--error')"
                                          " && !!document.querySelector('button.el-button')"
                                          f" && !document.querySelector({json.dumps(selector)})")
                    component.module.view.eval_js("document.querySelector('button.el-button').click()")
                    wait_for_view(root, component, ready)
                    print('Element Plus access error and retry OK', flush=True)
                print('WebView OK', page, flush=True)
            finally:
                component.close()
                parent.destroy()
    finally:
        root.destroy()


def check(root, native):
    from controlled.server_config import configure_environment
    configure_environment(root)
    os.environ['WEBVIEW2_USER_DATA_FOLDER'] = str(root / 'webview')
    from controlled.authority import Authority
    from controlled.client import Client, RemoteError
    from controlled.service_http import make_service_server
    from core import auth
    from modules.logistics.bridge import LogisticsBridge
    from modules.logistics.domain import PAGES

    authority = Authority()
    password = secrets.token_urlsafe(18)
    assert auth.ensure_default_admins()
    assert auth.initialize_admin_password(password)[0]
    assert auth.add_user('viewer', 'Viewer', 'salesperson', password, [])[0]
    with make_service_server(authority, port=0) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        url = f'http://127.0.0.1:{server.server_port}'
        admin, viewer = Client(url), Client(url)
        def refused(client, code, **body):
            try:
                client.call('logistics.info', body)
            except RemoteError as error:
                assert error.code == code, (error.code, code)
            else:
                raise AssertionError('Unexpected access')
        try:
            refused(admin, 'unauthorized', page='shipment')
            admin.login('Admin', password)
            viewer.login('viewer', password)
            refused(admin, 'forbidden', page='shipment')
            config = admin.call('catalog.read')
            for row in config['document']['modules']:
                if row['id'].startswith('logistics.'):
                    assert row['status'] == 'disabled'
                    row['status'] = 'enabled'
            admin.call('catalog.save', config)
            refused(viewer, 'forbidden', page='shipment')
            refused(admin, 'invalid', page='shipment', actor='viewer')
            assert admin.call('logistics.info', {'page':'shipment'})['schema_version'] == 0
            refused(admin, 'storage', page='documents')
            db = authority.data / 'kulon_business.sqlite3'
            assert not db.exists()
            with sqlite3.connect(db) as connection:
                connection.execute('CREATE TABLE isolated_fixture(id INTEGER PRIMARY KEY)')
            connection.close()
            before = db.read_bytes()
            menu = admin.call('catalog.menu', {'client_version': '3.1.5'})
            assert {r['id'].removeprefix('logistics.') for r in menu['modules'] if r['id'].startswith('logistics.')} == set(PAGES)
            for page in PAGES:
                result = LogisticsBridge(admin, page).invoke({'action': 'info'})
                assert result == {'ok': True, 'result': {'actor': 'Admin', 'page': page, 'schema_version': 1}}, result
            assert before == db.read_bytes()
            if native:
                # Opening the P1 workbench (unlike logistics.info) applies its own migration.
                from modules.logistics.repository import LogisticsRepository
                repo = LogisticsRepository(authority.data)
                repo.schema_version()
                repo.migrate()
                before = db.read_bytes()
                check_webviews(admin, PAGES)
            bridge = LogisticsBridge(admin, 'shipment')
            config = admin.call('catalog.read')
            next(r for r in config['document']['modules'] if r['id'] == 'logistics.shipment')['status'] = 'maintenance'
            admin.call('catalog.save', config)
            refused(admin, 'forbidden', page='shipment')
            admin.logout()
            assert not bridge.invoke({'action': 'info'})['ok']
            assert before == db.read_bytes()
            print('PASS: logistics HTTP RPC pages, login, authorization, revocation, database failure and read-only access')
        finally:
            server.shutdown()
            thread.join()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--webview', action='store_true')
    args = parser.parse_args()
    with TemporaryDirectory(prefix='kulon-logistics-') as directory:
        try:
            check(Path(directory), args.webview)
        finally:
            logging.shutdown()
