#!/usr/bin/env python3
"""KeyFlip — исправление текста с неправильной раскладкой клавиатуры."""

import sys
import json
import os
import time
import threading
import ctypes

import pyperclip
from pynput import keyboard as _kb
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
# Конвертация текста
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
DEFAULT_HOTKEY  = 'ctrl+shift+backslash'
FALLBACK_HOTKEY = 'ctrl+shift+f9'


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
# Симуляция клавиш через SendInput (надёжнее keybd_event)
# ---------------------------------------------------------------------------

_u32 = ctypes.windll.user32

INPUT_KEYBOARD   = 1
KEYEVENTF_KEYUP  = 0x0002


_ULONG_PTR = ctypes.c_uint64  # ULONG_PTR — 8 байт на 64-bit Windows


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [('dx', ctypes.c_long), ('dy', ctypes.c_long),
                ('mouseData', ctypes.c_ulong), ('dwFlags', ctypes.c_ulong),
                ('time', ctypes.c_ulong), ('dwExtraInfo', _ULONG_PTR)]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [('wVk', ctypes.c_ushort), ('wScan', ctypes.c_ushort),
                ('dwFlags', ctypes.c_ulong), ('time', ctypes.c_ulong),
                ('dwExtraInfo', _ULONG_PTR)]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [('uMsg', ctypes.c_ulong), ('wParamL', ctypes.c_ushort),
                ('wParamH', ctypes.c_ushort)]


class _INPUTunion(ctypes.Union):
    _fields_ = [('mi', _MOUSEINPUT), ('ki', _KEYBDINPUT), ('hi', _HARDWAREINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [('type', ctypes.c_ulong), ('_input', _INPUTunion)]
    _anonymous_ = ('_input',)


def _send_key(vk: int, up: bool = False) -> None:
    inp = _INPUT(type=INPUT_KEYBOARD,
                 ki=_KEYBDINPUT(wVk=vk, dwFlags=KEYEVENTF_KEYUP if up else 0))
    _u32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))


def _release_modifiers() -> None:
    """Отпускаем модификаторы хоткея до того как шлём Ctrl+C."""
    for vk in (0xA0, 0xA1,   # VK_LSHIFT, VK_RSHIFT
               0xA2, 0xA3,   # VK_LCONTROL, VK_RCONTROL
               0xA4, 0xA5,   # VK_LMENU, VK_RMENU
               0x10, 0x11, 0x12):  # VK_SHIFT, VK_CONTROL, VK_MENU
        _send_key(vk, up=True)


def _send_ctrl_c() -> None:
    _send_key(0x11); _send_key(0x43); _send_key(0x43, up=True); _send_key(0x11, up=True)


def _send_ctrl_v() -> None:
    _send_key(0x11); _send_key(0x56); _send_key(0x56, up=True); _send_key(0x11, up=True)

# ---------------------------------------------------------------------------
# Маппинг внутреннего формата хоткея → pynput формат
# ---------------------------------------------------------------------------

_TO_PYNPUT: dict[str, str] = {
    'ctrl': '<ctrl>', 'shift': '<shift>', 'alt': '<alt>',
    'backslash': '\\', 'slash': '/', 'period': '.', 'comma': ',',
    'equal': '=', 'minus': '-',
    'bracketleft': '[', 'bracketright': ']',
    'semicolon': ';', 'apostrophe': "'", 'grave': '`',
    'space': '<space>', 'tab': '<tab>', 'enter': '<enter>',
    'esc': '<esc>', 'escape': '<esc>',
    'delete': '<delete>', 'insert': '<insert>',
    'home': '<home>', 'end': '<end>',
    'page_up': '<page_up>', 'page_down': '<page_down>',
    'left': '<left>', 'right': '<right>', 'up': '<up>', 'down': '<down>',
    'pause': '<pause>', 'print_screen': '<print_screen>',
    **{f'f{i}': f'<f{i}>' for i in range(1, 13)},
}

# VK codes → внутренние имена (для диалога)
_VK_NAME: dict[int, str] = {
    0xDC: 'backslash', 0xBF: 'slash', 0xBE: 'period', 0xBC: 'comma',
    0xBB: 'equal',     0xBD: 'minus',
    0xDB: 'bracketleft', 0xDD: 'bracketright',
    0xBA: 'semicolon', 0xDE: 'apostrophe', 0xC0: 'grave',
    0x13: 'pause',   0x2C: 'print_screen',
    0x2D: 'insert',  0x2E: 'delete',
    0x24: 'home',    0x23: 'end',
    0x21: 'page_up', 0x22: 'page_down',
    0x25: 'left',    0x26: 'up', 0x27: 'right', 0x28: 'down',
}


def to_pynput(internal: str) -> str:
    """'ctrl+shift+backslash' → '<ctrl>+<shift>+\\'"""
    parts = []
    for p in internal.lower().split('+'):
        mapped = _TO_PYNPUT.get(p)
        parts.append(mapped if mapped is not None else (p if len(p) == 1 else f'<{p}>'))
    return '+'.join(parts)

# ---------------------------------------------------------------------------
# Регистрация глобального хоткея через pynput
# ---------------------------------------------------------------------------

_hk_listener: '_kb.GlobalHotKeys | None' = None
CURRENT_HOTKEY: str = DEFAULT_HOTKEY


def on_hotkey() -> None:
    threading.Thread(target=flip, daemon=True).start()


def register_hotkey(internal: str) -> None:
    global _hk_listener, CURRENT_HOTKEY

    if _hk_listener is not None:
        try:
            _hk_listener.stop()
        except Exception:
            pass
        _hk_listener = None

    for hk in (internal, FALLBACK_HOTKEY, 'ctrl+shift+f9'):
        pynput_hk = to_pynput(hk)
        try:
            lst = _kb.GlobalHotKeys({pynput_hk: on_hotkey})
            lst.start()
            _hk_listener = lst
            CURRENT_HOTKEY = hk
            print(f'[KeyFlip] hotkey registered: {pynput_hk}')
            return
        except Exception as exc:
            print(f'[KeyFlip] hotkey "{pynput_hk}" failed: {exc}')

    print('[KeyFlip] WARNING: could not register any hotkey')

# ---------------------------------------------------------------------------
# Конвертация по хоткею
# ---------------------------------------------------------------------------

_LOG = os.path.join(_CFG_DIR, 'keyflip.log')


def _log(msg: str) -> None:
    try:
        os.makedirs(_CFG_DIR, exist_ok=True)
        with open(_LOG, 'a', encoding='utf-8') as f:
            f.write(f'{time.strftime("%H:%M:%S")}  {msg}\n')
    except Exception:
        pass


_SENTINEL = '__keyflip_empty__'


def flip() -> None:
    saved = ''
    try:
        _log('hotkey fired')

        # Отпускаем Ctrl+Shift (ещё могут быть зажаты после хоткея)
        _release_modifiers()
        time.sleep(0.35)

        saved = pyperclip.paste() or ''

        # Ставим маркер — чтобы точно знать что Ctrl+C обновил буфер
        pyperclip.copy(_SENTINEL)
        _send_ctrl_c()
        time.sleep(0.3)

        selected = pyperclip.paste() or ''
        _log(f'selected: {repr(selected[:60])}')

        if not selected.strip() or selected == _SENTINEL:
            _log('nothing selected — restoring clipboard')
            pyperclip.copy(saved)
            return

        result = convert(selected)
        _log(f'result:   {repr(result[:60])}')

        if result == selected:
            _log('no conversion needed')
            pyperclip.copy(saved)
            return

        pyperclip.copy(result)
        time.sleep(0.1)
        _send_ctrl_v()
        _log('done')

        def _restore():
            time.sleep(2.0)
            pyperclip.copy(saved)
        threading.Thread(target=_restore, daemon=True).start()

    except Exception as exc:
        _log(f'ERROR: {exc}')
        try:
            pyperclip.copy(saved)
        except Exception:
            pass

# ---------------------------------------------------------------------------
# Захват нового хоткея через pynput (для диалога)
# ---------------------------------------------------------------------------

_MODS_SET = frozenset({
    _kb.Key.ctrl, _kb.Key.ctrl_l, _kb.Key.ctrl_r,
    _kb.Key.shift, _kb.Key.shift_l, _kb.Key.shift_r,
    _kb.Key.alt, _kb.Key.alt_l, _kb.Key.alt_r,
})

_MOD_NAME = {
    _kb.Key.ctrl: 'ctrl', _kb.Key.ctrl_l: 'ctrl', _kb.Key.ctrl_r: 'ctrl',
    _kb.Key.shift: 'shift', _kb.Key.shift_l: 'shift', _kb.Key.shift_r: 'shift',
    _kb.Key.alt: 'alt', _kb.Key.alt_l: 'alt', _kb.Key.alt_r: 'alt',
}


def _key_to_internal(key) -> 'str | None':
    if isinstance(key, _kb.KeyCode):
        vk = key.vk
        if vk is None:
            return key.char.lower() if key.char else None
        if 0x41 <= vk <= 0x5A:        # A-Z
            return chr(vk + 32)
        if 0x30 <= vk <= 0x39:        # 0-9
            return chr(vk)
        if 0x70 <= vk <= 0x7B:        # F1-F12
            return f'f{vk - 0x6F}'
        return _VK_NAME.get(vk)
    elif isinstance(key, _kb.Key):
        n = key.name.lower()
        for s in ('_l', '_r'):
            if n.endswith(s):
                n = n[:-2]
        return None if n in ('ctrl', 'shift', 'alt', 'cmd') else n
    return None


def _capture_loop(update_cb, stop_evt: threading.Event) -> None:
    """Слушает клавиши, вызывает update_cb(combo_str) при нажатии."""
    held = set()

    def on_press(key):
        if stop_evt.is_set():
            return False
        mod = _MOD_NAME.get(key)
        if mod:
            held.add(mod)
            return
        name = _key_to_internal(key)
        if name == 'esc':
            update_cb(None)
            return False
        if name:
            mods = [m for m in ('ctrl', 'shift', 'alt') if m in held]
            update_cb('+'.join(mods + [name]))

    def on_release(key):
        if stop_evt.is_set():
            return False
        mod = _MOD_NAME.get(key)
        if mod:
            held.discard(mod)

    with _kb.Listener(on_press=on_press, on_release=on_release) as lst:
        stop_evt.wait()
        lst.stop()

# ---------------------------------------------------------------------------
# Диалог смены горячей клавиши (tkinter)
# ---------------------------------------------------------------------------

def _run_hotkey_dialog(current: str) -> 'str | None':
    import tkinter as tk

    new_hk    = [None]
    previewed = [current]
    stop_evt  = threading.Event()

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
        relief='groove', padx=14, pady=8, width=26, anchor='center', bg='#f7f9fc',
    ).grid(row=2, column=0, columnspan=2, pady=(0, 16))

    def _update(combo):
        if combo is None:   # Escape → cancel
            stop_evt.set()
            root.after(0, root.destroy)
            return
        previewed[0] = combo
        root.after(0, lambda: cap_var.set(combo))

    threading.Thread(target=_capture_loop, args=(_update, stop_evt), daemon=True).start()

    def _save():
        stop_evt.set()
        new_hk[0] = previewed[0]
        root.destroy()

    def _cancel():
        stop_evt.set()
        root.destroy()

    tk.Button(fr, text='Сохранить', command=_save, width=13,
              bg='#2980b9', fg='white', font=('Segoe UI', 10)
              ).grid(row=3, column=0, padx=6)
    tk.Button(fr, text='Отмена', command=_cancel, width=13,
              font=('Segoe UI', 10)
              ).grid(row=3, column=1, padx=6)

    root.update_idletasks()
    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    rw, rh = root.winfo_reqwidth(), root.winfo_reqheight()
    root.geometry(f'+{(sw - rw) // 2}+{(sh - rh) // 2}')
    root.deiconify()
    root.mainloop()
    return new_hk[0]


def open_hotkey_settings(icon: Icon, item) -> None:
    def _run():
        # Снять хоткей на время диалога
        global _hk_listener
        if _hk_listener is not None:
            try:
                _hk_listener.stop()
            except Exception:
                pass
            _hk_listener = None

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
    sz = 64
    img = Image.new('RGBA', (sz, sz), (0, 0, 0, 0))
    d   = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, sz - 1, sz - 1], radius=14, fill=(41, 128, 185))
    font = _load_font(28)
    d.text((6,  10), 'K', fill=(255, 255, 255), font=font, anchor='lt')
    d.text((33, 10), 'F', fill=(241, 196,  15), font=font, anchor='lt')
    d.polygon([(14, 52), (22, 46), (22, 58)], fill=(255, 255, 255, 170))
    d.polygon([(50, 52), (42, 46), (42, 58)], fill=(241, 196,  15, 170))
    return img

# ---------------------------------------------------------------------------
# Запуск
# ---------------------------------------------------------------------------

_tray_icon: 'Icon | None' = None


def main() -> None:
    global _tray_icon

    if sys.platform != 'win32':
        print('[KeyFlip] Windows only.')
        sys.exit(1)

    cfg = load_config()
    hk  = cfg.get('hotkey', DEFAULT_HOTKEY)
    # Миграция: старый формат с обратным слэшем → новый
    if '\\' in hk and 'backslash' not in hk:
        hk = hk.replace('\\', 'backslash')
    register_hotkey(hk)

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

    if _hk_listener is not None:
        try:
            _hk_listener.stop()
        except Exception:
            pass


if __name__ == '__main__':
    main()
