@echo off
chcp 65001 >nul
echo [CatFlip] Installing dependencies...
pip install pynput pyperclip pystray Pillow pywebview pyinstaller --quiet

echo [CatFlip] Generating icon...
python generate_icon.py

echo [CatFlip] Building catFlip.exe...
pyinstaller ^
  --onefile ^
  --windowed ^
  --name catFlip ^
  --icon icon.ico ^
  --add-data "resources/logo/key-flip-logo.png;resources/logo" ^
  --add-data "web/settings.html;web" ^
  --hidden-import pystray._win32 ^
  --hidden-import pynput.keyboard._win32 ^
  --hidden-import pynput.mouse._win32 ^
  --hidden-import PIL._imaging ^
  --collect-all webview ^
  --collect-all clr_loader ^
  catflip.py

if not exist dist\catFlip.exe (
    echo ERROR: build failed.
    pause
    exit /b 1
)

echo.
echo [CatFlip] Building installer...
set ISCC="C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
if exist %ISCC% (
    %ISCC% /DAppVersion=0.0.0-local catflip.iss
    echo.
    echo Done:
    echo   dist\catFlip.exe       — portable exe
    echo   dist\CatFlip-Setup.exe — installer
) else (
    echo Inno Setup not found — skipping installer.
    echo Done: dist\catFlip.exe
)
pause
