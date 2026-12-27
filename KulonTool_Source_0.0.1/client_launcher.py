"""Stable desktop launcher and separate post-exit updater. Never starts a service."""
import argparse
import ctypes
import json
import os
from pathlib import Path
import subprocess
import sys
from controlled.client_updates import fetch_release
from controlled.update_install import read_pointer, executable, apply_package, rollback


def wait_for_exit(pid):
    if type(pid) is not int or pid <= 0 or pid == os.getpid():
        raise ValueError('待退出进程无效')
    if sys.platform != 'win32':
        raise RuntimeError('升级进程仅支持Windows')
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.restype = ctypes.c_void_p
    kernel.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    handle = kernel.OpenProcess(0x00100000, False, pid)
    if not handle:
        if ctypes.get_last_error() == 87:  # Process has already exited.
            return
        raise OSError('无法确认客户端是否已经退出')
    try:
        if kernel.WaitForSingleObject(handle, 120000) != 0:
            raise OSError('客户端尚未退出，保留原版本，请关闭后重新更新')
    finally:
        kernel.CloseHandle(handle)


def start_client(root):
    selected = executable(root, read_pointer(root)['current'])
    return subprocess.Popen([str(selected)], cwd=selected.parent)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply-update', type=Path)
    parser.add_argument('--rollback', action='store_true')
    parser.add_argument('--wait-pid', type=int)
    args = parser.parse_args(argv)
    # Root-level launcher uses its own parent. The updater bundled in a
    # version directory derives the same root without trusting a job root path.
    here = Path(sys.executable).resolve().parent
    root = here if (here/'current-client.json').is_file() else here.parent
    try:
        if args.apply_update or args.rollback:
            if args.apply_update and args.rollback:
                raise ValueError('更新和恢复操作不能同时进行')
            wait_for_exit(args.wait_pid)
            if args.apply_update:
                job_path = args.apply_update.resolve()
                if job_path.stat().st_size > 16384:
                    raise ValueError('更新任务无效')
                job = json.loads(job_path.read_text(encoding='utf-8'))
                release = fetch_release()  # Recheck publication after the app exits.
                if job['release'] != release:
                    raise ValueError('发布版本已变化，请打开原版本重新检查更新')
                from server_client_bootstrap import download_connection
                apply_package(root, Path(job['package']), release, download_connection())
                Path(job['package']).unlink(missing_ok=True)
                job_path.unlink(missing_ok=True)
            else:
                rollback(root)
        try:
            start_client(root)
        except OSError:
            if not args.apply_update:
                raise
            rollback(root)
            start_client(root)
            raise OSError('新版未能启动，已恢复上一版')
        return 0
    except Exception as exc:
        message = str(exc) + '\n原有版本和个人数据已保留，可通过固定启动入口重新打开。'
        if sys.platform == 'win32':
            ctypes.windll.user32.MessageBoxW(0, message, 'KULON 更新未完成', 0x10)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
