"""Independent server-client entry; original desktop UI, explicit HTTPS settings."""
import argparse
from pathlib import Path
import sys

from controlled.client_settings import configure_client


def default_settings():
    return Path(sys.executable).parent / 'client-service.json' if getattr(sys, 'frozen', False) else Path(__file__).parent / 'client-service.json'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, default=default_settings())
    parser.add_argument('--import-preferences', type=Path, help='Explicit one-time local user_settings.json copy; never overwrites')
    args = parser.parse_args(argv)
    try:
        configure_client(args.config)
        if args.import_preferences:
            from controlled.client_preferences import import_preferences
            import_preferences(args.import_preferences)
    except (OSError, ValueError, RuntimeError):
        message = '连接配置、CA证书或偏好导入未完成，请联系维护人员检查。不会覆盖已有偏好、启动本机服务或回退共享盘。'
        if sys.platform == 'win32':
            import ctypes
            ctypes.windll.user32.MessageBoxW(0, message, 'KULON Tool - 连接配置', 0x10)
        else:
            print(message, file=sys.stderr)
        return 1
    from controlled.client_shortcuts import refresh_existing_icon
    refresh_existing_icon()
    from main import main as desktop_main
    desktop_main()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
