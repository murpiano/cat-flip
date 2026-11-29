#!/usr/bin/env python3
"""KeyFlip — исправление текста с неправильной раскладкой клавиатуры."""

import sys
import json
import os
import time
import threading

import keyboard
import pyperclip
from pystray import Icon, Menu, MenuItem
from PIL import Image, ImageDraw, ImageFont

# ---------------------------------------------------------------------------
# Таблицы маппинга раскладок
# ---------------------------------------------------------------------------

_EN_LOWER = r"qwertyuiop[]asdfghjkl;'zxcvbnm,./"
_RU_LOWER =  "йцукенгшщзхъфывапролджэячсмитьбю."
_EN_UPPER =  'QWERTYUIOP{}ASDFGHJKL:"ZXCVBNM<>?'
_RU_UPPER =  "ЙЦУКЕНГШЩЗХЪФЫВАПРОЛДЖЭЯЧСМИТЬБЮ,"
_SPECIAL  = {'`': 'ё', '~': 'Ё', '@': '\u201c', '#': '№', '$': ';', '^': ':', '&': '?'}

EN_TO_RU: dict[str, str] = {}
for _e, _r in zip(_EN_LOWER, _RU_LOWER): EN_TO_RU[_e] = _r
for _e, _r in zip(_EN_UPPER, _RU_UPPER): EN_TO_RU[_e] = _r
EN_TO_RU.update(_SPECIAL)

RU_TO_EN: dict[str, str] = {v: k for k, v in EN_TO_RU.items() if ord(v) > 127}

# ---------------------------------------------------------------------------
# Конвертация
# ---------------------------------------------------------------------------

def detect_direction(text: str) -> str:
    latin    = sum(1 for c in text if c.isascii() and c.isalpha())
    cyrillic = sum(1 for c in text if '\u0400' <= c <= '\u04ff')
    return 'ru_to_en' if cyrillic > latin else 'en_to_ru'


def convert(text: str) -> str:
    mapping = EN_TO_RU if detect_direction(text) == 'en_to_ru' else RU_TO_EN
    return ''.join(mapping.get(c, c) for c in text)

# ---------------------------------------------------------------------------
# Конфигурация
# ---------------------------------------------------------------------------

_CFG_DIR  = os.path.join(os.environ.get('APPDATA', os.path.expanduser('~')), 'KeyFlip')
_CFG_FILE = os.path.join(_CFG_DIR, 'config.json')
DEFAULT_HOTKEY = 'ctrl+shift+backslash'
FALLBACK_HOTKEY = 'ctrl+shift+f'

# Символы которые keyboard library не понимает как имена клавиш
_KEY_ALIASES: dict[str, str] = {
    '\\': 'backslash',
    '/':  'slash',
    '`':  'grave',
    ' ':  'space',
    '.':  'period',
    ',':  'comma',
    ';':  'semicolon',
    "'":  'apostrophe',
    '[':  'left bracket',
    ']':  'right bracket',
    '=':  'equal',
    '-':  'minus',
}


def sanitize_hotkey(hk: str) -> str:
    """Нормализует строку хоткея: убирает пустые части, заменяет символы на имена."""
    parts = [p.strip() for p in hk.split('+') if p.strip()]
    parts = [_KEY_ALIASES.get(p, p) for p in parts]
    return '+'.join(parts) if parts else FALLBACK_HOTKEY


def load_config() -> dict:
    try:
        with open(_CFG_FILE, encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return {}


def save_config(data: dict) -> None:
    os.makedirs(_CFG_DIR, exist_ok=True)
    with open(_CFG_FILE, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

# ---------------------------------------------------------------------------
# Хоткей → конвертация
# ---------------------------------------------------------------------------

_hk_handle = None
_tray_icon: 'Icon | None' = None
CURRENT_HOTKEY: str = DEFAULT_HOTKEY


def flip() -> None:
    try:
        saved    = pyperclip.paste() or ''
        keyboard.send('ctrl+c')
        time.sleep(0.15)
        selected = pyperclip.paste() or ''

        if not selected.strip() or selected == saved:
            return

        result = convert(selected)
        if result == selected:
            return

        pyperclip.copy(result)
        time.sleep(0.05)
        keyboard.send('ctrl+v')

        def _restore():
            time.sleep(1.0)
            pyperclip.copy(saved)
        threading.Thread(target=_restore, daemon=True).start()

    except Exception as exc:
        print(f'[KeyFlip] ошибка: {exc}')


def on_hotkey() -> None:
    threading.Thread(target=flip, daemon=True).start()


def register_hotkey(hk: str) -> None:
    global _hk_handle, CURRENT_HOTKEY
    hk = sanitize_hotkey(hk)
    if _hk_handle is not None:
        try:
            keyboard.remove_hotkey(_hk_handle)
        except Exception:
            pass
        _hk_handle = None
    try:
        _hk_handle    = keyboard.add_hotkey(hk, on_hotkey, suppress=True)
        CURRENT_HOTKEY = hk
    except Exception as exc:
        print(f'[KeyFlip] invalid hotkey "{hk}": {exc} — using {FALLBACK_HOTKEY}')
        _hk_handle    = keyboard.add_hotkey(FALLBACK_HOTKEY, on_hotkey, suppress=True)
        CURRENT_HOTKEY = FALLBACK_HOTKEY

# ---------------------------------------------------------------------------
# Диалог смены горячей клавиши
# ---------------------------------------------------------------------------

_IGNORE_KEYS = frozenset({
    'ctrl', 'shift', 'alt',
    'left ctrl', 'right ctrl',
    'left shift', 'right shift',
    'left alt', 'right alt',
    'left windows', 'right windows',
})


def _run_hotkey_dialog(current: str) -> 'str | None':
    import tkinter as tk

    new_hk      = [None]
    previewed   = [current]
    dialog_open = [True]

    root = tk.Tk()
    root.withdraw()
    root.title('KeyFlip — горячая клавиша')
    root.resizable(False, False)
    root.attributes('-topmost', True)

    fr = tk.Frame(root, padx=24, pady=18)
    fr.pack()

    tk.Label(fr, text=f'Текущая: {current}', fg='#666', font=('Segoe UI', 9)
             ).grid(row=0, column=0, columnspan=2, sticky='w', pady=(0, 10))

    tk.Label(fr, text='Нажмите новое сочетание клавиш:', font=('Segoe UI', 10)
             ).grid(row=1, column=0, columnspan=2, sticky='w', pady=(0, 6))

    cap_var = tk.StringVar(value='ожидание...')
    tk.Label(
        fr, textvariable=cap_var,
        font=('Consolas', 13, 'bold'), fg='#2980b9',
        relief='groove', padx=14, pady=8, width=26, anchor='center',
        bg='#f7f9fc',
    ).grid(row=2, column=0, columnspan=2, pady=(0, 16))

    def _capture_loop():
        while dialog_open[0]:
            try:
                hk = keyboard.read_hotkey(suppress=False)
            except Exception:
                break

            if hk.lower() == 'escape':
                root.after(0, root.destroy)
                return

            # Только комбинации с хотя бы одним не-модификаторным ключом
            hk = sanitize_hotkey(hk)
            non_mods = [p for p in hk.split('+') if p not in _IGNORE_KEYS]
            if not non_mods:
                continue

            previewed[0] = hk
            root.after(0, lambda h=hk: cap_var.set(h))

    threading.Thread(target=_capture_loop, daemon=True).start()

    def _save():
        new_hk[0]      = previewed[0]
        dialog_open[0] = False
        root.destroy()

    def _cancel():
        dialog_open[0] = False
        root.destroy()

    tk.Button(fr, text='Сохранить', command=_save,   width=13,
              bg='#2980b9', fg='white', font=('Segoe UI', 10)
              ).grid(row=3, column=0, padx=6)
    tk.Button(fr, text='Отмена',   command=_cancel, width=13,
              font=('Segoe UI', 10)
              ).grid(row=3, column=1, padx=6)

    root.update_idletasks()
    sw = root.winfo_screenwidth()
    sh = root.winfo_screenheight()
    rw = root.winfo_reqwidth()
    rh = root.winfo_reqheight()
    root.geometry(f'+{(sw - rw) // 2}+{(sh - rh) // 2}')
    root.deiconify()
    root.mainloop()
    return new_hk[0]


def open_hotkey_settings(icon: 'Icon', item) -> None:
    def _run():
        global _hk_handle
        # Снять хоткей на время диалога, чтобы не мешал capture
        if _hk_handle is not None:
            try:
                keyboard.remove_hotkey(_hk_handle)
            except Exception:
                pass
            _hk_handle = None

        new_hk = _run_hotkey_dialog(CURRENT_HOTKEY)

        if new_hk and new_hk != CURRENT_HOTKEY:
            cfg = load_config()
            cfg['hotkey'] = new_hk
            save_config(cfg)
            register_hotkey(new_hk)
            icon.title = f'KeyFlip  —  {new_hk}'
            icon.update_menu()
        else:
            register_hotkey(CURRENT_HOTKEY)

    threading.Thread(target=_run, daemon=True).start()

# ---------------------------------------------------------------------------
# Иконка трея
# ---------------------------------------------------------------------------

def _load_font(size: int) -> ImageFont.ImageFont:
    for path in ('C:/Windows/Fonts/arialbd.ttf', 'C:/Windows/Fonts/arial.ttf'):
        try:
            return ImageFont.truetype(path, size)
        except (IOError, OSError):
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def create_icon() -> Image.Image:
    sz   = 64
    img  = Image.new('RGBA', (sz, sz), (0, 0, 0, 0))
    d    = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, sz - 1, sz - 1], radius=14, fill=(41, 128, 185))
    font = _load_font(28)
    d.text((6,  10), 'K', fill=(255, 255, 255),  font=font, anchor='lt')
    d.text((33, 10), 'F', fill=(241, 196,  15),  font=font, anchor='lt')
    # стрелки снизу
    d.polygon([(14, 52), (22, 46), (22, 58)], fill=(255, 255, 255, 170))
    d.polygon([(50, 52), (42, 46), (42, 58)], fill=(241, 196,  15, 170))
    return img

# ---------------------------------------------------------------------------
# Запуск
# ---------------------------------------------------------------------------

def main() -> None:
    global _tray_icon

    if sys.platform != 'win32':
        print('[KeyFlip] Поддерживается только Windows.')
        sys.exit(1)

    cfg = load_config()
    hk  = cfg.get('hotkey', DEFAULT_HOTKEY)
    register_hotkey(hk)

    print(f'[KeyFlip] Запущен. Хоткей: {CURRENT_HOTKEY}')

    _tray_icon = Icon(
        'KeyFlip',
        create_icon(),
        f'KeyFlip  —  {CURRENT_HOTKEY}',
        menu=Menu(
            MenuItem(lambda item: f'Хоткей: {CURRENT_HOTKEY}', None, enabled=False),
            MenuItem('Изменить горячую клавишу…', open_hotkey_settings),
            Menu.SEPARATOR,
            MenuItem('Выйти', lambda icon, _: icon.stop()),
        ),
    )

    _tray_icon.run()

    if _hk_handle is not None:
        try:
            keyboard.remove_hotkey(_hk_handle)
        except Exception:
            pass


if __name__ == '__main__':
    main()
