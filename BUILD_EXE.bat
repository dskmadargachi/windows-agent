@echo off
cd /d "%~dp0"
title Building Windows Agent v2.84
echo.
echo  ===== Windows Agent v2.84 - build .exe =====
echo.
set PY=
for %%V in (3.12 3.11 3.13 3.10) do if not defined PY ( py -%%V -c "import sys" >nul 2>nul && set PY=py -%%V )
if not defined PY ( echo  No working Python 3.10-3.13 found. Install Python 3.12 from python.org ^(tick "Add python.exe to PATH"^), then run this again. & pause & exit /b 1 )
echo  Using Python: %PY%
if not exist printer_agent_gui.py ( echo  printer_agent_gui.py is missing in this folder. & pause & exit /b 1 )
if not exist SumatraPDF.exe (
  echo  SumatraPDF.exe is missing in this folder.
  echo  Download the PORTABLE version from sumatrapdfreader.org, rename it to SumatraPDF.exe,
  echo  put it next to this file, then run this again.
  pause & exit /b 1
)
echo [1/4] Installing builder ^(internet needed the first time^)...
%PY% -m pip install --upgrade "pyinstaller>=6.10,<7" "pywebview>=5,<6" "pystray>=0.19,<1" "pillow>=10,<12" "pymupdf>=1.24,<2" "pikepdf>=9,<11"
if errorlevel 1 ( echo  Could not install the builder. Check the internet and try again. & pause & exit /b 1 )
echo.
if not exist assets\printer.ico (
  echo  Creating the printer icon ^(assets\printer.ico^)...
  %PY% make_icon.py
  if errorlevel 1 ( echo  Could not create the icon. & pause & exit /b 1 )
)
echo [2/4] Closing the old agent if it is running...
taskkill /f /im WindowsAgent.exe >nul 2>nul
taskkill /f /im RajeshPrintAgent.exe >nul 2>nul
echo.
set VF=
if exist version_info.txt set VF=--version-file version_info.txt
echo [3/4] Building WindowsAgent.exe  ^(Windows Agent v2.84^) ...
%PY% -m PyInstaller --noconfirm --clean --noupx --onefile --windowed --name WindowsAgent %VF% --collect-all webview --collect-all pystray --collect-all fitz --collect-all pikepdf --exclude-module lxml --hidden-import pystray._win32 --icon "assets\printer.ico" --add-data "assets\printer.ico;assets" --add-data "passport_sheet.py;." --hidden-import passport_sheet --hidden-import PIL.Image --hidden-import PIL.ImageDraw --hidden-import PIL.ImageOps --add-binary "SumatraPDF.exe;." --add-binary "%SystemRoot%\System32\vcruntime140.dll;." --add-binary "%SystemRoot%\System32\vcruntime140_1.dll;." --add-binary "%SystemRoot%\System32\msvcp140.dll;." printer_agent_gui.py
if not exist dist\WindowsAgent.exe ( echo. & echo  Build failed - send a photo of this window. & pause & exit /b 1 )
copy /y dist\WindowsAgent.exe WindowsAgent.exe >nul
if exist RajeshPrintAgent.exe del /q RajeshPrintAgent.exe
echo.
echo [4/4] Turning on "start with Windows"...
WindowsAgent.exe --install-startup
if exist local-print-server.js if not exist node_modules (
  echo  WhatsApp bot: one-time setup needed - run INSTALL_WHATSAPP.bat once ^(needs Node.js^).
)
echo.
echo  DONE!  WindowsAgent.exe ^(Windows Agent v2.84^) is in this folder.
echo  - It starts by itself every time this PC starts ^(minimised^).
echo  - Double-click it now to open it. Enter your Agent key in Settings the first time.
echo.
choice /c YN /m "Open it now"
if errorlevel 2 exit /b 0
start "" WindowsAgent.exe
