a = Analysis(['packaging\\controlled_installer.py'], pathex=[], binaries=[],
    datas=[('release\\controlled\\KulonTool_Controlled_Test_Portable.zip','.')],
    hiddenimports=[], hookspath=[], hooksconfig={}, runtime_hooks=[], excludes=[], noarchive=False, optimize=0)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name='KulonTool_Controlled_Installer',
    debug=False, bootloader_ignore_signals=False, strip=False, upx=True, upx_exclude=[],
    runtime_tmpdir=None, console=False, disable_windowed_traceback=False,
    argv_emulation=False, target_arch=None, codesign_identity=None,
    entitlements_file=None, icon=['assets\\icon_logo\\Logo.ico'])
