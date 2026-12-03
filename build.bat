@echo off
chcp 65001 >nul
echo [KeyFlip] Installing dependencies...
pip install pynput pyperclip pystray Pillow pywebview pyinstaller --quiet

echo [KeyFlip] Generating icon...
python generate_icon.py

echo [KeyFlip] Building keyFlip.exe...
pyinstaller ^
  --onedir ^
  --windowed ^
  --name keyFlip ^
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

if not exist dist\keyFlip\keyFlip.exe (
    echo ERROR: build failed.
    pause
    exit /b 1
)

echo.
echo [KeyFlip] Building installer...
set ISCC="C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
if exist %ISCC% (
    %ISCC% /DAppVersion=0.0.0-local catflip.iss
    echo.
    echo Done: dist\KeyFlip-Setup.exe
) else (
    echo Inno Setup not found.
    exit /b 1
)
pause
