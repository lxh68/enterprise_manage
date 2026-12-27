"""Headless isolated pilot. Not a production HTTP/TLS deployment entry."""
import argparse
import getpass
import importlib
import signal
import sys

from controlled.server_config import load_settings, prepare_root, configure_environment


def verify_runtime_imports():
    """Fail startup if a staged release omits a lazily loaded business module."""
    for name in ('controlled.private_development',
                 'modules.private_development.research',
                 'modules.private_development.campaign',
                 'modules.private_development.due_diligence',
                 'controlled.marketing_service'):
        importlib.import_module(name)


def run(filename, *, initialize=False):
    root, port = load_settings(filename)
    prepare_root(root, initialize=initialize)
    configure_environment(root)
    if not initialize:
        verify_runtime_imports()
    from core import auth
    from utils.json_storage import file_lock

    with file_lock(root / 'state' / 'service-process', timeout=0):
        if initialize:
            password = getpass.getpass('Isolated Admin password: ')
            confirmation = getpass.getpass('Confirm password: ')
            if password != confirmation or len(password) < 6:
                raise ValueError('Password confirmation failed or password too short')
            if not auth.ensure_default_admins():
                raise ValueError('Account store refused initialization; preserve files for recovery')
            ok, _ = auth.initialize_admin_password(password)
            password = confirmation = None
            if not ok:
                raise ValueError('Account initialization not confirmed; preserve files for recovery')
            print('Isolated Admin initialized; no listener started.', flush=True)
            return
        # Do not call ensure_default_admins here: loss/corruption never reopens setup.
        if auth.admin_setup_status() != 'ready':
            raise ValueError('Account store is not ready; no listener started')
        from controlled.authority import Authority
        from controlled.service_http import make_service_server
        from modules.procurement.order_sync import scheduled_order_import
        from controlled.email_setup import create_email_service

        stopping = False

        def stop(signum, frame):
            nonlocal stopping
            stopping = True

        previous = {sig: signal.signal(sig, stop) for sig in (signal.SIGINT, signal.SIGTERM)}
        try:
            authority = Authority(local_documents=True, department_access=True,
                                  email_service=create_email_service())
            try:
                authority._analytics().ensure_backfilled()
            except Exception:
                pass
            # Overnight acquisition only runs for enabled 国际商务部 accounts and
            # never changes permissions, departments or customer ownership.
            from controlled.marketing_auto import AutoAcquisitionScheduler
            scheduler = authority._marketing_auto = AutoAcquisitionScheduler(authority).start()
            try:
                with make_service_server(authority, port=port) as server, scheduled_order_import(authority._procurement()):
                    server.timeout = 0.5
                    print(f'Isolated service listening on 127.0.0.1:{port}', flush=True)
                    while not stopping:
                        server.handle_request()
            finally:
                scheduler.stop()
        finally:
            for sig, handler in previous.items():
                signal.signal(sig, handler)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', required=True, help='Explicit isolated JSON configuration')
    parser.add_argument('--initialize-admin', action='store_true', help='Local interactive setup; never starts HTTP')
    args = parser.parse_args()
    try:
        run(args.config, initialize=args.initialize_admin)
    except (ImportError, OSError, ValueError, RuntimeError):
        # Never echo configuration, payloads, secrets or arbitrary exception text.
        print('Service refused startup/setup; check isolated configuration and account state. Preserve existing files.', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
