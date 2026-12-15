# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_all

datas = [('assets/printer.ico', 'assets'), ('passport_sheet.py', '.')]
binaries = [('SumatraPDF.exe', '.')]
hiddenimports = ['pystray._win32', 'passport_sheet', 'PIL.Image', 'PIL.ImageDraw', 'PIL.ImageOps']
import importlib.util
if importlib.util.find_spec('fitz'): hiddenimports.append('fitz')   # PDF queue thumbnails, only if PyMuPDF installed
tmp_ret = collect_all('webview')
for _pkg in ('pystray', 'PIL'):
    _t = collect_all(_pkg); datas += _t[0]; binaries += _t[1]; hiddenimports += _t[2]
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]


a = Analysis(
    ['printer_agent_gui.py'],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='WindowsAgent',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    version='version_info.txt',
    icon=['assets/printer.ico'],
)

coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name='WindowsAgent')
