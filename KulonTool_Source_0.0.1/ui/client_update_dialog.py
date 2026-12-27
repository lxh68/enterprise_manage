"""Desktop update controller; workers report through the existing Tk callback queue."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from ui import feedback as messagebox
from controlled.client_updates import fetch_release, download_package
from controlled.update_install import read_pointer, executable, LAUNCHER
from controlled.update_trust import ORIGIN


class ClientUpdateController:
    def __init__(self, app):
        self.app = app
        self.busy = False
        self.folder = Path(sys.executable).resolve().parent
        self.root = self.folder.parent

    def managed(self):
        if not getattr(sys, 'frozen', False):
            return False
        if os.environ.get('KULONTOOL_SERVICE_URL', '').rstrip('/') != ORIGIN:
            return False
        try:
            return (executable(self.root, read_pointer(self.root)['current']).parent == self.folder
                    and (self.folder/LAUNCHER).is_file() and (self.root/LAUNCHER).is_file())
        except (OSError, ValueError, KeyError):
            return False

    def check(self, silent=False):
        if self.busy:
            return
        if not self.managed():
            if not silent:
                messagebox.showinfo('检查更新', '请先使用带自动更新功能的安装器安装一次，并从固定桌面入口启动。', parent=self.app.root)
            return
        self.busy = True
        def worker():
            try:
                release = fetch_release()
                self.app._post_to_ui(lambda: self.offer(release, silent))
            except Exception:
                self.app._post_to_ui(lambda: self.failed('无法检查更新，请确认公司内网和服务器连接。', silent))
        threading.Thread(target=worker, daemon=True, name='kulon-update-check').start()

    def failed(self, message, silent=False):
        self.busy = False
        if not silent:
            messagebox.showerror('更新未完成', message, parent=self.app.root)

    def offer(self, release, silent):
        self.busy = False
        try:
            current = read_pointer(self.root)['current']
            if release['sequence'] <= current['sequence']:
                if not silent:
                    messagebox.showinfo('检查更新', '当前已是最新版本。', parent=self.app.root)
                return
            if messagebox.askyesno('发现新版本', f"可更新到 {release['version']}。\n请先保存当前工作。下载后将再次确认退出升级，上一版会保留。\n现在下载吗？", parent=self.app.root):
                self.download(release)
        except (OSError, ValueError):
            self.failed('本机版本配置不可读，请联系管理员。')

    def download(self, release):
        self.busy = True
        def worker():
            try:
                cache = Path(os.environ['LOCALAPPDATA'])/'KulonToolServerUpdates'
                cache.mkdir(parents=True, exist_ok=True)
                directory = Path(tempfile.mkdtemp(prefix='update-', dir=cache))
                package = download_package(release, directory)
                job = directory/'job.json'
                job.write_text(json.dumps({'release':release,'package':str(package)}), encoding='utf-8')
                self.app._post_to_ui(lambda: self.ready(job))
            except Exception:
                self.app._post_to_ui(lambda: self.failed('下载或校验失败，当前版本仍可继续使用。请稍后重试。'))
        threading.Thread(target=worker, daemon=True, name='kulon-update-download').start()

    def ready(self, job):
        self.busy = False
        if messagebox.askyesno('更新已准备好', '请确认已保存当前工作。现在退出软件并升级吗？\n更新后需重新登录。', parent=self.app.root):
            self.launch(['--apply-update', str(job)])

    def launch(self, arguments):
        if not self.managed():
            self.failed('当前安装不支持自动更新。')
            return
        try:
            subprocess.Popen([str(self.folder/LAUNCHER), *arguments, '--wait-pid', str(os.getpid())],
                             cwd=self.folder, close_fds=True)
        except OSError:
            self.failed('无法启动升级程序，当前软件继续运行。')
            return
        self.app._close_application(force=True)

    def restore(self):
        if self.busy:
            return
        try:
            if not self.managed() or read_pointer(self.root)['previous'] is None:
                messagebox.showinfo('恢复上一版', '尚无通过此更新入口安装的上一版。', parent=self.app.root)
                return
            if messagebox.askyesno('恢复上一版', '请先保存当前工作。退出并恢复上一版程序吗？\n个人设置和业务数据保留。', parent=self.app.root):
                self.launch(['--rollback'])
        except (OSError, ValueError):
            self.failed('无法读取上一版信息，请联系管理员。')
