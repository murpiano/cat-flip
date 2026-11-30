#!/usr/bin/env python3
"""CatFlip — исправление текста с неправильной раскладкой клавиатуры."""

import sys
import json
import os
import time
import threading
import ctypes
import winreg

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

_CFG_DIR  = os.path.join(os.environ.get('APPDATA', os.path.expanduser('~')), 'CatFlip')
_CFG_FILE = os.path.join(_CFG_DIR, 'config.json')
_LOG      = os.path.join(_CFG_DIR, 'catflip.log')
DEFAULT_HOTKEY  = 'ctrl+shift+backslash'
FALLBACK_HOTKEY = 'ctrl+shift+f9'

APP_VERSION = '2.4.0'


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


def _migrate_from_keyflip() -> None:
    """Переносим настройки из старой папки KeyFlip, если CatFlip ещё не настроен."""
    if os.path.exists(_CFG_FILE):
        return
    old_dir  = os.path.join(os.environ.get('APPDATA', ''), 'KeyFlip')
    old_cfg  = os.path.join(old_dir, 'config.json')
    if os.path.exists(old_cfg):
        try:
            os.makedirs(_CFG_DIR, exist_ok=True)
            import shutil
            shutil.copy2(old_cfg, _CFG_FILE)
        except Exception:
            pass

# ---------------------------------------------------------------------------
# Запуск при старте Windows (реестр)
# ---------------------------------------------------------------------------

_REG_RUN  = r'SOFTWARE\Microsoft\Windows\CurrentVersion\Run'
_REG_NAME = 'CatFlip'


def _exe_path() -> str:
    if getattr(sys, 'frozen', False):
        return sys.executable
    return os.path.abspath(sys.argv[0])


def is_startup_enabled() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _REG_RUN) as k:
            winreg.QueryValueEx(k, _REG_NAME)
            return True
    except OSError:
        return False


def set_startup(enabled: bool) -> None:
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _REG_RUN, 0, winreg.KEY_SET_VALUE) as k:
        if enabled:
            winreg.SetValueEx(k, _REG_NAME, 0, winreg.REG_SZ, f'"{_exe_path()}"')
        else:
            try:
                winreg.DeleteValue(k, _REG_NAME)
            except OSError:
                pass

# ---------------------------------------------------------------------------
# Симуляция клавиш через SendInput
# ---------------------------------------------------------------------------

_u32 = ctypes.windll.user32

INPUT_KEYBOARD  = 1
KEYEVENTF_KEYUP = 0x0002
_ULONG_PTR      = ctypes.c_uint64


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
    for vk in (0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5, 0x10, 0x11, 0x12):
        _send_key(vk, up=True)


def _send_ctrl_c() -> None:
    _send_key(0x11); _send_key(0x43); _send_key(0x43, up=True); _send_key(0x11, up=True)


def _send_ctrl_v() -> None:
    _send_key(0x11); _send_key(0x56); _send_key(0x56, up=True); _send_key(0x11, up=True)

# ---------------------------------------------------------------------------
# Маппинг хоткея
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
    parts = []
    for p in internal.lower().split('+'):
        mapped = _TO_PYNPUT.get(p)
        parts.append(mapped if mapped is not None else (p if len(p) == 1 else f'<{p}>'))
    return '+'.join(parts)

# ---------------------------------------------------------------------------
# Регистрация хоткея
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
            print(f'[CatFlip] hotkey registered: {pynput_hk}')
            return
        except Exception as exc:
            print(f'[CatFlip] hotkey "{pynput_hk}" failed: {exc}')

    print('[CatFlip] WARNING: could not register any hotkey')

# ---------------------------------------------------------------------------
# Конвертация по хоткею
# ---------------------------------------------------------------------------

def _log(msg: str) -> None:
    try:
        os.makedirs(_CFG_DIR, exist_ok=True)
        with open(_LOG, 'a', encoding='utf-8') as f:
            f.write(f'{time.strftime("%H:%M:%S")}  {msg}\n')
    except Exception:
        pass


_SENTINEL = '__catflip_empty__'


def flip() -> None:
    saved = ''
    try:
        _log('hotkey fired')
        _release_modifiers()
        time.sleep(0.35)

        saved = pyperclip.paste() or ''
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
# Захват нового хоткея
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
        if 0x41 <= vk <= 0x5A:
            return chr(vk + 32)
        if 0x30 <= vk <= 0x39:
            return chr(vk)
        if 0x70 <= vk <= 0x7B:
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
# Окно настроек: горячая клавиша + автозапуск
# ---------------------------------------------------------------------------

def _run_settings_dialog(current_hotkey: str, startup_enabled: bool) -> 'tuple[str, bool] | None':
    import tkinter as tk
    from tkinter import ttk
    import webbrowser
    from PIL import ImageTk

    # Токены дизайна — тёплая светлая палитра в духе фирменной плашки murpiano
    COL_BG      = '#f5f3ee'
    COL_BORDER  = '#ddd7c8'
    COL_TEXT    = '#272925'
    COL_SUBTEXT = '#8c897d'
    COL_ACCENT  = '#3b6e63'
    COL_ACCENT_HOVER = '#2e564d'
    COL_WHITE   = '#ffffff'

    result    = [None]
    previewed = [current_hotkey]
    stop_evt  = threading.Event()
    _imgs     = []  # хранить ссылки на PhotoImage, иначе сборщик мусора их уничтожит

    root = tk.Tk()
    root.withdraw()
    root.title('CatFlip — настройки')
    root.resizable(False, False)
    root.attributes('-topmost', True)
    root.configure(bg=COL_BG)

    icon_path = _resource_path('cat-flip-logo.png')
    _logo = Image.open(icon_path).convert('RGBA') if os.path.exists(icon_path) else None
    if _logo is not None:
        _win_icon = ImageTk.PhotoImage(_logo.resize((32, 32), Image.LANCZOS))
        _imgs.append(_win_icon)
        root.iconphoto(True, _win_icon)

    style = ttk.Style(root)
    style.theme_use('clam')

    style.configure('CF.TCheckbutton', background=COL_BG, foreground=COL_TEXT,
                    font=('Segoe UI', 10), indicatormargin=6, indicatorsize=15)
    style.map('CF.TCheckbutton',
              background=[('active', COL_BG)],
              indicatorcolor=[('selected', COL_ACCENT), ('!selected', COL_WHITE)],
              bordercolor=[('!disabled', COL_BORDER)])

    style.configure('CFPrimary.TButton', background=COL_ACCENT, foreground=COL_WHITE,
                    font=('Segoe UI', 10, 'bold'), borderwidth=0, relief='flat',
                    padding=(20, 9))
    style.map('CFPrimary.TButton',
              background=[('active', COL_ACCENT_HOVER), ('pressed', COL_ACCENT_HOVER)])

    style.configure('CFSecondary.TButton', background=COL_BG, foreground=COL_TEXT,
                    font=('Segoe UI', 10), borderwidth=1, relief='solid',
                    bordercolor=COL_BORDER, lightcolor=COL_BG, darkcolor=COL_BG,
                    padding=(20, 8))
    style.map('CFSecondary.TButton',
              background=[('active', '#eae7df')],
              bordercolor=[('active', COL_ACCENT)])

    fr = tk.Frame(root, bg=COL_BG, padx=28, pady=22)
    fr.pack()

    def _hline(row):
        tk.Frame(fr, bg=COL_BORDER, height=1, bd=0, highlightthickness=0
                 ).grid(row=row, column=0, columnspan=2, sticky='ew', pady=10)

    # --- Заголовок ---
    header = tk.Frame(fr, bg=COL_BG)
    header.grid(row=0, column=0, columnspan=2, sticky='w')
    if _logo is not None:
        _hdr_icon = ImageTk.PhotoImage(_logo.resize((26, 26), Image.LANCZOS))
        _imgs.append(_hdr_icon)
        tk.Label(header, image=_hdr_icon, bg=COL_BG, bd=0).pack(side='left', padx=(0, 10))
    tk.Label(header, text='Настройки CatFlip', bg=COL_BG, fg=COL_TEXT,
             font=('Segoe UI Semibold', 13)).pack(side='left')

    _hline(row=1)

    # --- Горячая клавиша ---
    tk.Label(fr, text='Горячая клавиша', bg=COL_BG, fg=COL_TEXT,
             font=('Segoe UI Semibold', 10)).grid(row=2, column=0, columnspan=2, sticky='w', pady=(4, 2))
    tk.Label(fr, text='Нажмите новое сочетание, чтобы изменить', bg=COL_BG, fg=COL_SUBTEXT,
             font=('Segoe UI', 9)).grid(row=3, column=0, columnspan=2, sticky='w', pady=(0, 12))

    KEY_W, KEY_H = 272, 54
    keycap = tk.Canvas(fr, width=KEY_W, height=KEY_H, bg=COL_BG, bd=0, highlightthickness=0)
    keycap.grid(row=4, column=0, columnspan=2, pady=(0, 4))

    def _rounded_rect(canvas, x1, y1, x2, y2, r, **kw):
        pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
               x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
               x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
        return canvas.create_polygon(pts, smooth=True, **kw)

    def _draw_keycap(text):
        # стилизовано под физическую клавишу клавиатуры — к месту для приложения,
        # которое чинит именно раскладку клавиатуры
        keycap.delete('all')
        _rounded_rect(keycap, 5, 7, KEY_W - 3, KEY_H - 1, 12, fill=COL_BORDER, outline='')
        _rounded_rect(keycap, 2, 2, KEY_W - 6, KEY_H - 6, 12, fill=COL_WHITE, outline=COL_ACCENT, width=2)
        keycap.create_text((KEY_W - 4) // 2, (KEY_H - 4) // 2, text=text,
                            font=('Consolas', 13, 'bold'), fill=COL_ACCENT)

    cap_var = tk.StringVar(value=current_hotkey)
    _draw_keycap(cap_var.get())

    _hline(row=5)

    startup_var = tk.BooleanVar(value=startup_enabled)
    ttk.Checkbutton(fr, text='Запускать вместе с Windows', variable=startup_var,
                    style='CF.TCheckbutton').grid(row=6, column=0, columnspan=2, sticky='w', pady=(6, 4))

    _hline(row=7)

    def _save():
        stop_evt.set()
        result[0] = (previewed[0], startup_var.get())
        root.destroy()

    def _cancel():
        stop_evt.set()
        root.destroy()

    def _update(combo):
        if combo is None:   # Esc — отмена
            root.after(0, _cancel)
            return
        previewed[0] = combo
        root.after(0, lambda: (cap_var.set(combo), _draw_keycap(combo)))

    threading.Thread(target=_capture_loop, args=(_update, stop_evt), daemon=True).start()

    btn_row = tk.Frame(fr, bg=COL_BG)
    btn_row.grid(row=8, column=0, columnspan=2, sticky='w', pady=(6, 4))
    ttk.Button(btn_row, text='Сохранить', command=_save, style='CFPrimary.TButton'
               ).pack(side='left', padx=(0, 8))
    ttk.Button(btn_row, text='Отмена', command=_cancel, style='CFSecondary.TButton'
               ).pack(side='left')

    # Фирменная подпись murpiano — фиксированный вид и ссылка, см. BRAND.md
    sig_path = _resource_path('murpiano-signature@2x.png')
    if os.path.exists(sig_path):
        _hline(row=9)
        sig_img = Image.open(sig_path).convert('RGBA')
        sig_img = sig_img.resize((sig_img.width // 2, sig_img.height // 2), Image.LANCZOS)
        sig_photo = ImageTk.PhotoImage(sig_img)
        _imgs.append(sig_photo)
        sig_label = tk.Label(fr, image=sig_photo, bg=COL_BG, bd=0, cursor='hand2')
        sig_label.grid(row=10, column=0, columnspan=2, pady=(2, 2))
        sig_label.bind('<Button-1>', lambda e: webbrowser.open('https://github.com/murpiano'))

    tk.Label(fr, text=f'CatFlip v{APP_VERSION}', bg=COL_BG, fg=COL_SUBTEXT, font=('Segoe UI', 8)
             ).grid(row=11, column=0, columnspan=2, sticky='w', pady=(4, 0))

    root.update_idletasks()
    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    rw, rh = root.winfo_reqwidth(), root.winfo_reqheight()
    root.geometry(f'+{(sw - rw) // 2}+{(sh - rh) // 2}')
    root.deiconify()
    root.mainloop()
    return result[0]


def open_settings(icon: Icon, item) -> None:
    def _run():
        global _hk_listener
        if _hk_listener is not None:
            try:
                _hk_listener.stop()
            except Exception:
                pass
            _hk_listener = None

        result = _run_settings_dialog(CURRENT_HOTKEY, is_startup_enabled())

        if result is None:
            register_hotkey(CURRENT_HOTKEY)
            return

        new_hk, startup_enabled = result
        set_startup(startup_enabled)

        if new_hk and new_hk != CURRENT_HOTKEY:
            cfg = load_config()
            cfg['hotkey'] = new_hk
            save_config(cfg)
            register_hotkey(new_hk)
            icon.title = f'CatFlip  —  {new_hk}'
        else:
            register_hotkey(CURRENT_HOTKEY)
        icon.update_menu()

    threading.Thread(target=_run, daemon=True).start()

# ---------------------------------------------------------------------------
# Иконка трея
# ---------------------------------------------------------------------------

def _resource_path(name: str) -> str:
    if getattr(sys, 'frozen', False):
        return os.path.join(sys._MEIPASS, 'raw', name)
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), 'raw', name)


def create_icon() -> Image.Image:
    path = _resource_path('cat-flip-logo.png')
    if os.path.exists(path):
        img = Image.open(path).convert('RGBA')
        return img.resize((64, 64), Image.LANCZOS)
    # fallback — генерируем текстовую иконку
    sz = 64
    img = Image.new('RGBA', (sz, sz), (0, 0, 0, 0))
    d   = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, sz - 1, sz - 1], radius=14, fill=(41, 128, 185))
    try:
        font = ImageFont.truetype('C:/Windows/Fonts/arialbd.ttf', 28)
    except Exception:
        font = ImageFont.load_default()
    d.text((6, 10), 'C', fill=(255, 255, 255), font=font, anchor='lt')
    d.text((33, 10), 'F', fill=(241, 196, 15), font=font, anchor='lt')
    return img

# ---------------------------------------------------------------------------
# Запуск
# ---------------------------------------------------------------------------

_tray_icon: 'Icon | None' = None


def main() -> None:
    global _tray_icon

    if sys.platform != 'win32':
        print('[CatFlip] Windows only.')
        sys.exit(1)

    _migrate_from_keyflip()

    cfg = load_config()
    hk  = cfg.get('hotkey', DEFAULT_HOTKEY)
    if '\\' in hk and 'backslash' not in hk:
        hk = hk.replace('\\', 'backslash')
    register_hotkey(hk)

    _tray_icon = Icon(
        'CatFlip',
        create_icon(),
        f'CatFlip  —  {CURRENT_HOTKEY}',
        menu=Menu(
            MenuItem(lambda item: f'Хоткей: {CURRENT_HOTKEY}', None, enabled=False),
            MenuItem('Настройки…', open_settings),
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
