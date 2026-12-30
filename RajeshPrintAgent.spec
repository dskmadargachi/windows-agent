# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_all

datas = [('assets/printer.ico', 'assets'), ('passport_sheet.py', '.')]
binaries = [('SumatraPDF.exe', '.')]
# Bundle VC++ runtime so python312.dll loads on clean Windows 10 (no redistributable needed)
import os, sys
for _dll in ('vcruntime140.dll', 'vcruntime140_1.dll', 'msvcp140.dll'):
    for _base in (os.path.dirname(sys.executable), os.path.join(os.environ.get('SystemRoot', r'C:\Windows'), 'System32'), 'vc-runtime'):
        _p = os.path.join(_base, _dll)
        if os.path.exists(_p):
            binaries.append((_p, '.')); break
hiddenimports = ['pystray._win32', 'passport_sheet', 'PIL.Image', 'PIL.ImageDraw', 'PIL.ImageOps']
import importlib.util
if importlib.util.find_spec('fitz'): hiddenimports.append('fitz')   # PDF queue thumbnails, only if PyMuPDF installed
if importlib.util.find_spec('pikepdf'):   # v2.84 qpdf engine for Cyber Tools PDF tools
    _t = collect_all('pikepdf'); datas += _t[0]; binaries += _t[1]; hiddenimports += _t[2]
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
    excludes=['lxml'],   # pikepdf XMP metadata only - excluded to keep the EXE light
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='RajeshPrintAgent',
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
    icon=['assets/printer.ico'],
)
