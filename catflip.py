#!/usr/bin/env python3
"""KeyFlip — исправление текста с неправильной раскладкой клавиатуры."""

import sys
import json
import os
import time
import threading
import ctypes
import ctypes.wintypes
import logging
import winreg

import pyperclip
import webview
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
_LOG      = os.path.join(_CFG_DIR, 'keyflip.log')
DEFAULT_HOTKEY  = 'ctrl+alt+space'
FALLBACK_HOTKEY = 'ctrl+shift+f9'

APP_VERSION = '2.8.4'


_MUTEX_NAME = 'KeyFlipSingleInstance'
_instance_mutex = None   # handle держим до конца процесса, иначе мьютекс снимется


def _acquire_single_instance() -> bool:
    """False — копия уже запущена. Имя совпадает с AppMutex в catflip.iss:
    по нему инсталлятор видит работающую копию. Без этой проверки вторая
    копия падала на занятой первой папке профиля WebView2 — именно эту
    ошибку показывал инсталлятор, запуская приложение поверх живого."""
    global _instance_mutex
    ERROR_ALREADY_EXISTS = 183
    k32 = ctypes.WinDLL('kernel32', use_last_error=True)
    k32.CreateMutexW.restype  = ctypes.c_void_p
    k32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
    k32.CloseHandle.argtypes  = [ctypes.c_void_p]
    handle = k32.CreateMutexW(None, False, _MUTEX_NAME)
    err = ctypes.get_last_error()
    if not handle:
        return True
    if err == ERROR_ALREADY_EXISTS:
        k32.CloseHandle(handle)
        return False
    _instance_mutex = handle
    return True


def _version_gt(a: str, b: str) -> bool:
    try:
        return tuple(int(x) for x in a.split('.')) > tuple(int(x) for x in b.split('.'))
    except Exception:
        return False


_update_available: 'tuple[str, str] | None' = None   # (version_tag, download_url)


def _check_for_updates() -> None:
    global _update_available
    import urllib.request
    import json as _json
    try:
        url = 'https://api.github.com/repos/murpiano/key-flip/releases/latest'
        req = urllib.request.Request(url, headers={'User-Agent': 'KeyFlip-updater'})
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = _json.loads(resp.read())
        tag = data.get('tag_name', '').lstrip('v')
        assets = data.get('assets', [])
        dl_url = next((a['browser_download_url'] for a in assets
                       if a['name'].lower().endswith('.exe')), None)
        if tag and dl_url and _version_gt(tag, APP_VERSION):
            _update_available = (tag, dl_url)
            if _tray_icon is not None:
                _tray_icon.update_menu()
                try:
                    _tray_icon.notify(f'Доступна версия {tag}', 'KeyFlip')
                except Exception:
                    pass
    except Exception:
        pass


def _do_update() -> None:
    if _update_available is None:
        return
    _, url = _update_available
    import urllib.request, tempfile, subprocess
    try:
        tmp = tempfile.mktemp(suffix='.exe')
        urllib.request.urlretrieve(url, tmp)
        subprocess.Popen([tmp])
        if _tray_icon is not None:
            _quit(_tray_icon)
    except Exception as exc:
        if _tray_icon is not None:
            try:
                _tray_icon.notify(f'Ошибка обновления: {exc}', 'KeyFlip')
            except Exception:
                pass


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


def _migrate_config() -> None:
    """Переносим настройки из папки CatFlip, если KeyFlip ещё не настроен."""
    if os.path.exists(_CFG_FILE):
        return
    old_dir = os.path.join(os.environ.get('APPDATA', ''), 'CatFlip')
    old_cfg = os.path.join(old_dir, 'config.json')
    if os.path.exists(old_cfg):
        try:
            import shutil
            os.makedirs(_CFG_DIR, exist_ok=True)
            shutil.copy2(old_cfg, _CFG_FILE)
        except Exception:
            pass

# ---------------------------------------------------------------------------
# Запуск при старте Windows (реестр)
# ---------------------------------------------------------------------------

_REG_RUN  = r'SOFTWARE\Microsoft\Windows\CurrentVersion\Run'
_REG_NAME = 'KeyFlip'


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
            print(f'[KeyFlip] hotkey registered: {pynput_hk}')
            return
        except Exception as exc:
            print(f'[KeyFlip] hotkey "{pynput_hk}" failed: {exc}')

    print('[KeyFlip] WARNING: could not register any hotkey')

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
            return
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
# Окно настроек: горячая клавиша + автозапуск (WebView2 через pywebview)
# ---------------------------------------------------------------------------

def _web_path(name: str) -> str:
    if getattr(sys, 'frozen', False):
        return os.path.join(sys._MEIPASS, 'web', name)
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), 'web', name)


class _SettingsBridge:
    """js_api окна настроек; переиспользуется между открытиями окна —
    оно одно, persistent, создаётся один раз в main()."""

    def __init__(self) -> None:
        self.result: 'tuple[str, bool]' = (DEFAULT_HOTKEY, False)
        self._startup_cache = False
        self._loaded_evt = threading.Event()
        self._done_evt = threading.Event()
        self._capture_stop: 'threading.Event | None' = None
        self.quitting = False

    def get_startup(self) -> bool:
        return is_startup_enabled()

    def set_startup(self, enabled: bool) -> None:
        set_startup(enabled)
        self._startup_cache = enabled

    def _finish(self, hotkey: str, startup: bool) -> None:
        self.result = (hotkey, startup)
        if self._capture_stop is not None:
            self._capture_stop.set()
        self._done_evt.set()

    def _on_loaded(self) -> None:
        self._loaded_evt.set()

    def _on_closing(self) -> bool:
        # Во время реального выхода/завершения работы Windows крестик должен
        # закрыть окно, а не отменять закрытие (иначе блокируется shutdown/
        # logoff — см. финальное ревью). При обычном клике на крестик окно
        # persistent — просто прячется.
        if self.quitting:
            return True
        self._finish(self.result[0], self._startup_cache)
        if _webview_window is not None:
            _webview_window.hide()
        return False

    def start_capture(self) -> None:
        """Захват работает только после клика по полю хоткея — иначе любое
        нажатие в открытом окне настроек переписывало бы комбинацию."""
        if self._capture_stop is not None and not self._capture_stop.is_set():
            return
        stop_evt = threading.Event()
        self._capture_stop = stop_evt
        threading.Thread(target=_capture_loop,
                         args=(self._on_combo, stop_evt), daemon=True).start()

    def _on_combo(self, combo: 'str | None') -> None:
        if self._capture_stop is not None:
            self._capture_stop.set()
        if combo is not None:
            self.result = (combo, self._startup_cache)
        shown = self.result[0]
        if _webview_window is not None:
            try:
                _webview_window.evaluate_js(f'setHotkeyPreview({json.dumps(shown)})')
            except Exception:
                pass


_webview_window: 'webview.Window | None' = None
_settings_bridge: '_SettingsBridge | None' = None
_settings_lock = threading.Lock()


def _install_shutdown_override(window: 'webview.Window') -> None:
    """Позволяет Windows закрыть скрытое окно при shutdown/logoff, даже
    если наш closing-обработчик (persistent-окно) обычно отменяет закрытие."""
    try:
        from System.Windows.Forms import CloseReason

        def _on_form_closing(sender, args):
            if args.CloseReason != CloseReason.UserClosing:
                args.Cancel = False

        window.native.FormClosing += _on_form_closing
    except Exception:
        pass


def _center_window(window: 'webview.Window') -> None:
    """Окно создаётся скрытым, и в этом случае pywebview его не центрирует —
    ставим сами по рабочей области (она без панели задач), по фактическим
    размерам окна, поэтому масштаб DPI учитывается автоматически."""
    SPI_GETWORKAREA = 0x0030
    SWP_NOSIZE, SWP_NOZORDER, SWP_NOACTIVATE = 0x0001, 0x0004, 0x0010
    try:
        # IntPtr из pythonnet не принимается int() — нужен ToInt64.
        handle = window.native.Handle
        hwnd = handle.ToInt64() if hasattr(handle, 'ToInt64') else int(handle)
        rect = ctypes.wintypes.RECT()
        area = ctypes.wintypes.RECT()
        if not _u32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return
        if not _u32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(area), 0):
            return
        x = area.left + (area.right - area.left - (rect.right - rect.left)) // 2
        y = area.top + (area.bottom - area.top - (rect.bottom - rect.top)) // 2
        _u32.SetWindowPos(hwnd, 0, x, y, 0, 0,
                          SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE)
    except Exception:
        pass


def _run_settings_dialog(current_hotkey: str, startup_enabled: bool) -> 'tuple[str, bool]':
    bridge = _settings_bridge
    window = _webview_window
    assert bridge is not None and window is not None

    if not _settings_lock.acquire(blocking=False):
        # Окно уже открыто — просто показать его поверх, не трогая
        # уже идущий захват хоткея и его bridge.
        try:
            _center_window(window)
            window.show()
        except Exception:
            pass
        return (current_hotkey, startup_enabled)

    try:
        bridge.result = (current_hotkey, startup_enabled)
        bridge._startup_cache = startup_enabled
        bridge._done_evt = threading.Event()
        bridge._capture_stop = None

        try:
            loaded = bridge._loaded_evt.wait(timeout=10)
            if not loaded:
                raise TimeoutError('окно настроек не загрузилось за 10с')
            window.evaluate_js(f'setHotkeyPreview({json.dumps(current_hotkey)})')
            window.evaluate_js(f'setStartupChecked({json.dumps(startup_enabled)})')
            _center_window(window)
            window.show()
            bridge._done_evt.wait()
            return bridge.result
        except Exception:
            logging.exception('[KeyFlip] окно настроек недоступно')
            if _tray_icon is not None:
                try:
                    _tray_icon.notify('Не удалось открыть окно настроек (WebView2 недоступен).', 'KeyFlip')
                except Exception:
                    pass
            return (current_hotkey, startup_enabled)
        finally:
            if bridge._capture_stop is not None:
                bridge._capture_stop.set()
    finally:
        _settings_lock.release()


def open_settings(icon: Icon, item) -> None:
    def _run():
        global _hk_listener
        if _hk_listener is not None:
            try:
                _hk_listener.stop()
            except Exception:
                pass
            _hk_listener = None

        try:
            new_hk, startup_enabled = _run_settings_dialog(CURRENT_HOTKEY, is_startup_enabled())
            set_startup(startup_enabled)

            if new_hk and new_hk != CURRENT_HOTKEY:
                cfg = load_config()
                cfg['hotkey'] = new_hk
                save_config(cfg)
                register_hotkey(new_hk)
                icon.title = f'KeyFlip  —  {new_hk}'
            else:
                register_hotkey(CURRENT_HOTKEY)
            icon.update_menu()
        finally:
            if _hk_listener is None:
                register_hotkey(CURRENT_HOTKEY)

    threading.Thread(target=_run, daemon=True).start()

# ---------------------------------------------------------------------------
# Иконка трея
# ---------------------------------------------------------------------------

def _resource_path(name: str) -> str:
    if getattr(sys, 'frozen', False):
        return os.path.join(sys._MEIPASS, 'resources', 'logo', name)
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), 'resources', 'logo', name)


def create_icon() -> Image.Image:
    path = _resource_path('key-flip-logo.png')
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


def _quit(icon: Icon) -> None:
    icon.visible = False   # NIM_DELETE сразу, а не в конце _mainloop после icon.stop()
    icon.stop()
    if _hk_listener is not None:
        try:
            _hk_listener.stop()
        except Exception:
            pass
    if _settings_bridge is not None:
        _settings_bridge.quitting = True
    if _webview_window is not None:
        _webview_window.destroy()
    os._exit(0)


def main() -> None:
    global _tray_icon, _webview_window, _settings_bridge

    if sys.platform != 'win32':
        print('[KeyFlip] Windows only.')
        sys.exit(1)

    if not _acquire_single_instance():
        print('[KeyFlip] уже запущен')
        sys.exit(0)

    _migrate_config()

    cfg = load_config()
    hk  = cfg.get('hotkey', DEFAULT_HOTKEY)
    if '\\' in hk and 'backslash' not in hk:
        hk = hk.replace('\\', 'backslash')
    register_hotkey(hk)

    _tray_icon = Icon(
        'KeyFlip',
        create_icon(),
        f'KeyFlip  —  {CURRENT_HOTKEY}',
        menu=Menu(
            MenuItem(lambda item: f'Хоткей: {CURRENT_HOTKEY}', None, enabled=False),
            MenuItem('Настройки…', open_settings),
            MenuItem(
                lambda item: f'Обновить до {_update_available[0]}…' if _update_available else '',
                lambda icon, item: threading.Thread(target=_do_update, daemon=True).start(),
                visible=lambda item: _update_available is not None,
            ),
            Menu.SEPARATOR,
            MenuItem('Выйти', lambda icon, _: _quit(icon)),
        ),
    )

    _settings_bridge = _SettingsBridge()
    _webview_window = webview.create_window(
        'KeyFlip — настройки',
        _web_path('settings.html'),
        js_api=_settings_bridge,
        width=340, height=400,
        resizable=False, on_top=True, hidden=True,
    )
    _webview_window.events.loaded += _settings_bridge._on_loaded
    _webview_window.events.closing += _settings_bridge._on_closing
    _webview_window.events.loaded += lambda: _install_shutdown_override(_webview_window)

    _tray_icon.run_detached()
    threading.Thread(target=_check_for_updates, daemon=True).start()
    try:
        webview.start(private_mode=False, storage_path=os.path.join(_CFG_DIR, 'webview'))
    except Exception as exc:
        # Без окна настроек утилита всё ещё полезна: хоткей и трей живут в
        # своих потоках. Поэтому держим главный поток, а не падаем с
        # traceback — windowed-сборка показала бы его пользователю диалогом.
        _log(f'webview.start failed: {exc}')
        if _tray_icon is not None:
            try:
                _tray_icon.notify('Окно настроек недоступно, хоткей работает.', 'KeyFlip')
            except Exception:
                pass
        threading.Event().wait()

    if _hk_listener is not None:
        try:
            _hk_listener.stop()
        except Exception:
            pass


if __name__ == '__main__':
    main()
