import ssl
from pathlib import Path
policy = Path(ssl.__file__).with_name('codex-rejected-cas.pem')
ssl_resources = [(str(policy), '.')] if policy.is_file() else []
a = Analysis(['packaging\\server_client_installer.py'], pathex=['packaging'], binaries=[],
    datas=[('release\\server-client\\KulonTool_ServerClient_Portable.zip','.')] + ssl_resources,
    hiddenimports=[], hookspath=[], hooksconfig={}, runtime_hooks=[], excludes=[], noarchive=False, optimize=0)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name='KulonTool_ServerClient_Installer',
    debug=False, bootloader_ignore_signals=False, strip=False, upx=True, upx_exclude=[],
    runtime_tmpdir=None, console=False, disable_windowed_traceback=False,
    argv_emulation=False, target_arch=None, codesign_identity=None,
    entitlements_file=None, icon=['assets\\icon_logo\\Logo.ico'])
