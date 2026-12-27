import ssl
from pathlib import Path
policy = Path(ssl.__file__).with_name('codex-rejected-cas.pem')
a = Analysis(['client_launcher.py'], pathex=['.', 'packaging'], binaries=[],
    datas=[(str(policy), '.')] if policy.is_file() else [], hiddenimports=[],
    hookspath=[], hooksconfig={}, runtime_hooks=[], excludes=['requests','customtkinter','PIL','docx','openpyxl'],
    noarchive=False, optimize=0)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name='KulonToolLauncher',
    debug=False, bootloader_ignore_signals=False, strip=False, upx=True, console=False,
    icon=['assets\\icon_logo\\Logo.ico'])
