"""Refresh only the icon of this installation's existing desktop shortcut."""
import base64
import os
from pathlib import Path
import subprocess
import sys
from controlled.update_install import LAUNCHER, executable, read_pointer


def refresh_existing_icon():
    if sys.platform != 'win32' or not getattr(sys, 'frozen', False):
        return False
    try:
        client = Path(sys.executable).resolve()
        root = client.parent.parent
        if executable(root, read_pointer(root)['current']) != client or not (root/LAUNCHER).is_file():
            return False
        code = """$ErrorActionPreference='Stop'
$path=Join-Path ([Environment]::GetFolderPath('Desktop')) 'KULON Tool 服务器版.lnk'
if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { exit 0 }
if ((Get-Item -LiteralPath $path).Attributes -band [IO.FileAttributes]::ReparsePoint) { exit 0 }
$ws=New-Object -ComObject WScript.Shell
$link=$ws.CreateShortcut($path)
if ($link.TargetPath -ne $env:KULON_SHORTCUT_TARGET) { exit 0 }
if ($link.IconLocation -ne $env:KULON_SHORTCUT_ICON) {
    $link.IconLocation=$env:KULON_SHORTCUT_ICON
    $link.Save()
}
"""
        subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-EncodedCommand',
                        base64.b64encode(code.encode('utf-16le')).decode('ascii')],
                       env=dict(os.environ,KULON_SHORTCUT_TARGET=str(root/LAUNCHER),
                                KULON_SHORTCUT_ICON=str(client)+',0'),
                       check=True,capture_output=True,timeout=8,
                       creationflags=subprocess.CREATE_NO_WINDOW)
        return True
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        # Cosmetic repair must never prevent login or change the active program.
        return False
