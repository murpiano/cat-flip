@echo off
chcp 65001 >nul
echo [KeyFlip] Установка зависимостей...
pip install pynput pyperclip pystray Pillow pyinstaller --quiet

echo [KeyFlip] Сборка keyFlip.exe...
pyinstaller ^
  --onefile ^
  --windowed ^
  --name keyFlip ^
  --hidden-import pystray._win32 ^
  --hidden-import pynput.keyboard._win32 ^
  --hidden-import pynput.mouse._win32 ^
  --hidden-import PIL._imaging ^
  keyflip.py

if exist dist\keyFlip.exe (
    echo.
    echo  Готово: dist\keyFlip.exe
    echo  Скопируй в любую папку и запускай.
) else (
    echo  ОШИБКА: сборка не удалась.
)
pause
