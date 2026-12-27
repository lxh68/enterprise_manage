"""Side-by-side test installer. Never merges into an existing directory."""
import os
from pathlib import Path, PurePosixPath
import shutil
import stat
import sys
import tempfile
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import zipfile

VERSION = '0.0.2-controlled-test2'
PAYLOAD = 'KulonTool_Controlled_Test_Portable.zip'
FORBIDDEN = {'users.json', 'users.json.state', 'operators.json', 'fumamx_api.json',
    'fumamx_public.json', 'clients.json', 'order.json', 'quotations.json', 'user_settings.json'}


def extract_checked(archive, destination):
    names = set()
    for member in archive.infolist():
        path = PurePosixPath(member.filename)
        mode = member.external_attr >> 16
        if (path.is_absolute() or '..' in path.parts or '\\' in member.filename or ':' in member.filename
                or any(part.endswith((' ', '.')) for part in path.parts)
                or path.name.casefold() in FORBIDDEN or stat.S_ISLNK(mode)):
            raise ValueError('安装载荷包含不允许的路径或业务数据')
        key = member.filename.rstrip('/').casefold()
        if key in names:
            raise ValueError('安装载荷存在重复路径')
        names.add(key)
        if not member.is_dir() and mode and stat.S_IFMT(mode) not in (0, stat.S_IFREG):
            raise ValueError('安装载荷必须为普通文件')
    if archive.testzip():
        raise ValueError('安装载荷完整性检查失败')
    archive.extractall(destination)


def install_new(payload, target):
    import ntpath
    if ntpath.splitdrive(str(target))[0].upper() == 'T:' or str(target).startswith(('\\\\', '//')):
        raise ValueError('测试版不能安装到公司共享盘')
    target = Path(target).resolve()
    if target.exists():
        raise FileExistsError('请选择全新空路径；测试版不覆盖任何已有目录或原版程序')
    if target.drive.upper() == 'T:' or str(target).startswith(('\\\\', '//')):
        raise ValueError('测试版不能安装到公司共享盘')
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix='.kulon-controlled-install-', dir=target.parent))
    try:
        with zipfile.ZipFile(payload) as archive:
            extract_checked(archive, staging)
        if not (staging / 'KulonTool.exe').is_file():
            raise ValueError('载荷缺少客户端程序')
        (staging / '1-Start-Test-Service.cmd').write_text('@echo off\r\nstart "" "%~dp0KulonTool.exe" --test-service\r\n', encoding='ascii')
        (staging / '2-Start-Test-Client.cmd').write_text('@echo off\r\nstart "" "%~dp0KulonTool.exe"\r\n', encoding='ascii')
        # Same-directory staging, then rename. No merge and no launch on completion.
        if target.exists():
            raise FileExistsError('目标已存在；取消安装，原目录保持不变')
        os.rename(staging, target)
        staging = None
        return target
    finally:
        if staging is not None:
            # Only remove the freshly created staging path; never a user directory.
            shutil.rmtree(staging)


def main():
    window = tk.Tk()
    window.title('KULON 受控服务测试版安装器 — 独立安装')
    window.geometry('690x310')
    frame = ttk.Frame(window, padding=20)
    frame.pack(fill='both', expand=True)
    ttk.Label(frame, text=VERSION + '（仅测试，不覆盖原版）', font=('', 13, 'bold')).pack(anchor='w')
    ttk.Label(frame, text='请选择尚不存在的新目录。升级使用新版本目录；回滚时退出新版本并运行旧目录。\n不会迁移原账号、共享数据或旧 Secret，也不会自动启动软件。', wraplength=640).pack(anchor='w', pady=12)
    folder = tk.StringVar(value=str(Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'Programs/KulonTool-Controlled-Test' / VERSION))
    ttk.Entry(frame, textvariable=folder, width=90).pack(fill='x', pady=6)
    def browse():
        selected = filedialog.askdirectory(parent=window, title='选择父目录，安装器将在其下创建测试版目录')
        if selected:
            folder.set(str(Path(selected) / VERSION))
    ttk.Button(frame, text='选择父目录', command=browse).pack(anchor='w')
    def install():
        try:
            if not folder.get().strip():
                raise ValueError('安装路径不能为空')
            payload = Path(getattr(sys, '_MEIPASS', Path(__file__).parent)) / PAYLOAD
            target = install_new(payload, folder.get().strip())
            messagebox.showinfo('安装完成', '先运行 1-Start-Test-Service.cmd，初始化测试 Admin 并保持服务打开；\n再运行 2-Start-Test-Client.cmd。\n\n安装位置：' + str(target), parent=window)
            window.destroy()
        except Exception as exc:
            messagebox.showerror('未完成安装', str(exc), parent=window)
    ttk.Button(frame, text='安装到新目录', command=install).pack(side='right', pady=12)
    window.mainloop()


if __name__ == '__main__':
    main()
