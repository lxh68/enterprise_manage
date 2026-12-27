"""Prompt locally for a formal catalog login and save it in Windows Credential Manager."""
import json
import os
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile
import tkinter as tk
from tkinter import messagebox, simpledialog


SOURCE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE))
ROOT = SOURCE.parent / 'docs/handover-audit/stage3-workspace/logistics-p0-local-dev'


def main():
    from controlled.server_config import configure_environment, prepare_root

    prepare_root(ROOT)
    configure_environment(ROOT)
    from controlled.authority import ServiceError
    from logistics_live_products import CREDENTIAL_PREFIX, SOURCE_CONFIG, login, logout
    from utils.windows_credentials import store_password

    window = tk.Tk()
    window.withdraw()
    window.attributes('-topmost', True)
    try:
        username = simpledialog.askstring('连接正式产品目录', '请输入有产品查询权限的正式业务员账号。客户范围沿用该账号授权。', parent=window)
        if not username or not username.strip():
            return 1
        username = username.strip()
        password = simpledialog.askstring('连接正式产品目录', '请输入该账号的密码。', show='*', parent=window)
        if not password:
            return 1
        upstream_token = login(username, password)
        logout(upstream_token)
        if not store_password(CREDENTIAL_PREFIX + username.casefold(), password):
            raise OSError('Windows 无法保存本次产品连接凭据')
        target = ROOT / SOURCE_CONFIG
        with NamedTemporaryFile('w', encoding='utf-8', dir=target.parent, delete=False) as stream:
            temporary = Path(stream.name)
            json.dump({'username': username}, stream, ensure_ascii=False)
        try:
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)
        messagebox.showinfo('正式产品目录', '正式产品账号和目录权限验证通过。', parent=window)
        return 0
    except (OSError, ValueError, ServiceError) as error:
        messagebox.showerror('正式产品目录连接失败', str(error), parent=window)
        return 1
    finally:
        window.destroy()


if __name__ == '__main__':
    raise SystemExit(main())
