"""New-directory HTTPS client installer; no service commands, config import or launch."""
import os
import ntpath
from pathlib import Path
import shutil
import sys
import tempfile
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import zipfile
from controlled_installer import extract_checked
from server_client_bootstrap import download_connection
from controlled.update_install import activate, local_root, LAUNCHER, read_pointer, installation_lock

VERSION = '0.0.3-server-candidate131'
DISPLAY_NAME = 'Kulon Tool 3.2.5'
PAYLOAD = 'KulonTool_ServerClient_Portable.zip'


def enable_updates(target):
    with installation_lock(Path(target).parent):
        return _enable_updates(target)


def _enable_updates(target):
    target = local_root(target); root = local_root(target.parent)
    if target.name != VERSION or not (target/LAUNCHER).is_file():
        raise ValueError('安装版本目录或固定启动器不完整')
    launcher = root/LAUNCHER
    if launcher.is_symlink():
        raise ValueError('固定启动器不能是链接')
    if launcher.exists():
        read_pointer(root)  # Never adopt an unrelated existing launcher.
    else:
        fd, name = tempfile.mkstemp(prefix='.launcher-install-', dir=root)
        temporary = Path(name)
        try:
            with (target/LAUNCHER).open('rb') as source, os.fdopen(fd, 'wb') as output:
                shutil.copyfileobj(source, output); output.flush(); os.fsync(output.fileno())
            os.rename(temporary, launcher)
        finally:
            temporary.unlink(missing_ok=True)
    try:
        activate(root, VERSION, int(VERSION.rsplit('candidate',1)[1]))
    except BaseException:
        if not (root/'current-client.json').exists():
            launcher.unlink(missing_ok=True)
        raise
    return launcher


def desktop_shortcut(launcher):
    """Use built-in Windows shell automation; no additional dependency."""
    import base64
    import subprocess
    code = """$ws=New-Object -ComObject WScript.Shell
$path=Join-Path ([Environment]::GetFolderPath('Desktop')) 'KULON Tool 服务器版.lnk'
$link=$ws.CreateShortcut($path)
if ((Test-Path -LiteralPath $path) -and $link.TargetPath -ne $env:KULON_SHORTCUT_TARGET) { throw '同名快捷方式已存在，未覆盖' }
$link.TargetPath=$env:KULON_SHORTCUT_TARGET
$link.WorkingDirectory=Split-Path -Parent $env:KULON_SHORTCUT_TARGET
$link.IconLocation=$env:KULON_SHORTCUT_ICON
$link.Save()
"""
    subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-EncodedCommand',
                    base64.b64encode(code.encode('utf-16le')).decode('ascii')],
                   env=dict(os.environ,KULON_SHORTCUT_TARGET=str(launcher),
                            KULON_SHORTCUT_ICON=str(Path(launcher).parent/read_pointer(Path(launcher).parent)['current']['version']/'KulonTool.exe')+',0'), check=True,
                   capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)


def installation_target(selected):
    target = local_root(selected)
    if target.name != VERSION:
        raise ValueError('请使用所选父目录下的默认版本目录')
    root = target.parent
    if not (root / 'current-client.json').exists() and (
            (root / LAUNCHER).exists() or target.exists()):
        # Preserve an unrelated launcher or a partial install in the chosen directory.
        target = local_root(root / 'KulonTool-Server-Client' / VERSION)
        if target.exists() or (target.parent / LAUNCHER).exists():
            raise FileExistsError('所选位置已包含多个安装目录，请选择一个新的父目录')
    return target


def install_new(payload, target):
    if ntpath.splitdrive(str(target))[0].upper() == 'T:' or str(target).startswith(('\\\\', '//')):
        raise ValueError('请选择本机新目录')
    target = Path(target).resolve()
    if target.exists() or target.drive.upper() == 'T:' or str(target).startswith(('\\\\', '//')):
        raise FileExistsError('不覆盖已有目录或安装到共享盘')
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix='.kulon-server-client-', dir=target.parent))
    try:
        with zipfile.ZipFile(payload) as archive:
            for member in archive.infolist():
                name = Path(member.filename).name.casefold()
                if name in {'client-service.json', 'login_prefs.json', 'download_hints.json'} or name.endswith(('.cmd', '.key', '.pfx', '.p12')):
                    raise ValueError('载荷不允许真实连接配置、凭据、私钥或服务启动脚本')
            extract_checked(archive, staging)
        if not (staging / 'KulonTool.exe').is_file():
            raise ValueError('载荷缺少客户端')
        connection = download_connection()
        if set(connection) != {'client-service.json', 'kulon-pilot-ca.pem'}:
            raise ValueError('连接配置文件不完整')
        for name, raw in connection.items():
            if name not in {'client-service.json', 'kulon-pilot-ca.pem'}:
                raise ValueError('配置文件名称无效')
            target_file = staging / name
            with target_file.open('xb') as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            if target_file.read_bytes() != raw:
                raise OSError('连接配置写入未确认')
        if target.exists():
            raise FileExistsError('目标已存在')
        os.rename(staging, target)
        staging = None
        return target
    finally:
        if staging is not None:
            shutil.rmtree(staging)


def main():
    window = tk.Tk()
    window.title(DISPLAY_NAME + ' — 安装')
    frame = ttk.Frame(window, padding=20)
    frame.pack(fill='both', expand=True)
    ttk.Label(frame, text=DISPLAY_NAME, font=('', 13, 'bold')).pack(anchor='w')
    ttk.Label(frame, text='首次安装此版后，将建立固定桌面入口，后续可在软件内检查更新。\n保留原版和test2；请连接公司内网，安装时自动配置连接。', wraplength=620).pack(anchor='w', pady=12)
    folder = tk.StringVar(value=str(Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'Programs/KulonTool-Server-Client' / VERSION))
    ttk.Entry(frame, textvariable=folder, width=85).pack(fill='x')
    def browse():
        selected = filedialog.askdirectory(parent=window, title='选择父目录')
        if selected:
            folder.set(str(Path(selected) / VERSION))
    def install():
        try:
            if not folder.get().strip():
                raise ValueError('安装路径不能为空')
            if Path(folder.get().strip()).name != VERSION:
                raise ValueError('请使用所选父目录下的默认版本目录')
            install_button.configure(state='disabled')
            status.set('正在安装并下载连接配置，请稍候……')
            window.update_idletasks()
            target = installation_target(folder.get().strip())
            folder.set(str(target))
            target = install_new(Path(getattr(sys, '_MEIPASS', Path(__file__).parent)) / PAYLOAD, target)
            launcher = enable_updates(target)
            shortcut_note = '请从桌面“KULON Tool 服务器版”启动。'
            try:
                desktop_shortcut(launcher)
            except Exception:
                shortcut_note = '桌面快捷方式未建立，请从以下固定入口启动：\n' + str(launcher)
            messagebox.showinfo('安装完成', '服务器连接已配置。' + shortcut_note + '\n以后可在设置中检查更新，用原账号密码登录。', parent=window)
            window.destroy()
        except Exception as exc:
            install_button.configure(state='normal')
            status.set('安装未完成，可检查网络后重试。')
            messagebox.showerror('未完成安装', str(exc), parent=window)
    ttk.Button(frame, text='选择父目录', command=browse).pack(anchor='w', pady=8)
    status = tk.StringVar(value='安装完成不会自动启动程序。')
    ttk.Label(frame, textvariable=status).pack(anchor='w')
    install_button = ttk.Button(frame, text='安装到新目录', command=install)
    install_button.pack(anchor='e', pady=8)
    window.mainloop()


if __name__ == '__main__':
    main()
