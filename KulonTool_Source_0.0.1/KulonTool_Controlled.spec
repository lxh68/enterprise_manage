# Dedicated controlled edition: the legacy main.py is never the entry script.
import ssl
from pathlib import Path

# This approved Python distribution's SSLContext loads a companion PEM.
# Preserve its certificate policy when freezing; never disable verification.
ssl_policy = Path(ssl.__file__).with_name('codex-rejected-cas.pem')
ssl_resources = [(str(ssl_policy), '.')] if ssl_policy.is_file() else []
a = Analysis(['controlled_entry.py'], pathex=['.'], binaries=[],
    datas=[('templates','templates'),('assets','assets'),('themes','themes'),('data','data')] + ssl_resources,
    hiddenimports=[], hookspath=[], hooksconfig={}, runtime_hooks=[],
    excludes=['numpy','pandas','scipy','pyarrow','numba','llvmlite','pytest','IPython','ipykernel','jupyter','zmq','matplotlib','sklearn','tkinterweb'],
    noarchive=False, optimize=0)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='KulonTool', debug=False,
    bootloader_ignore_signals=False, strip=False, upx=True, console=False,
    disable_windowed_traceback=False, argv_emulation=False, target_arch=None,
    codesign_identity=None, entitlements_file=None, icon=['assets\\icon_logo\\Logo.ico'])
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=True, upx_exclude=[], name='KulonTool')
