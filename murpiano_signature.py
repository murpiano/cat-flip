"""Интерактивная фирменная подпись murpiano для Tkinter.

Портация "динамической" веб-подписи (murpiano-brand/logo/signature/
snippet.html): кот оживает при наведении — разворачивается анфас, глаза
открываются и следят за курсором, лапа тянется и ложится на имя (оно
чуть наклоняется под её весом, пружинная физика), при курсоре рядом с
лапой кот "бьёт" по нему дважды в секунду. Вокруг плашки дышит мягкое
золотое свечение.

Геометрия (контуры кота, фортепиано, подушечек лапы) — тот же вектор,
что и в snippet.html, растянутый в полигоны; см. murpiano_signature_data.py
(сгенерирован extract_signature_paths.py из murpiano-brand, см. комментарий
в начале того файла). Тайминги, пружина наклона имени и процедурный расчёт
формы лапы (_render_paw) переведены построчно с исходного JS в snippet.html.

Рендер — композитный растр через Pillow, а не нативные фигуры Canvas:
Tk Canvas не умеет сглаживание (anti-aliasing) и альфа-смешение, поэтому
контуры кота рисуются с 4-кратным суперсэмплингом и уменьшаются с
Image.LANCZOS (даёт гладкие края вместо "лесенки"), а переходы покой/анфас,
появление лапы и подушечек — настоящий альфа-кроссфейд (700/180/100 мс —
те же длительности, что transition в snippet.html), а не мгновенная
смена видимости. Получившийся кадр выводится как одна PhotoImage поверх
Canvas, обновляемая каждый тик (60 fps).

Упрощения относительно браузерной версии (осознанные, см. по месту):
- SVG-маски (tail-clearance, moving-foreleg) не воспроизведены — они
  нужны только для того, что в любом случае перекрывает непрозрачная
  группа клавиш, рисуемая поверх каждый кадр;
- свечение плашки — перекраска обводки, а не настоящий blur;
- фокус с клавиатуры не поддержан (только курсор мыши).

Палитра фиксирована по BRAND.md §5 и не меняется темой хоста: фон
плашки #eae7df, текст #272925, силуэт кота/дно пианино #000, клавиши/
глаз покоя/Ω #fff. Клик по плашке открывает github.com/murpiano.

    sig = MurpianoSignature(parent, bg='#f5f3ee')
    sig.pack()  # обычный tk.Frame — pack/grid/place как угодно
"""
import ctypes
import math
import re
import sys
import tkinter as tk
import webbrowser

from PIL import Image, ImageDraw, ImageTk

import murpiano_signature_data as _D

PLAQUE_BG     = '#eae7df'
PLAQUE_BORDER = '#d9d4c5'
PLAQUE_TEXT   = '#272925'
CAT_BLACK     = '#000000'
CAT_WHITE     = '#ffffff'
PAD_COLOR     = '#fffdf7'
GLOW_COLOR    = '#d8b25c'
HUNT_COLOR    = '#ff6257'
LINK_URL      = 'https://github.com/murpiano'

VIEW_W, VIEW_H = 240.0, 275.0

SHOULDER = (28.0, 145.0)
TUCKED   = (28.0, 193.0)
GUARD    = (-9.0, 113.0)

EYE_IDLE_ANCHORS = ((39.0, 57.0), (67.0, 57.0))
EYE_SPECS        = ((38.0, 56.0, 35.5, 53.5), (66.0, 56.0, 63.5, 53.5))
IDLE_EYE_OFFSET  = 2.4
SWAT_PERIOD_MS   = 500.0
GLOW_PERIOD_MS   = 3200.0
EYE_FADE_MS      = 1400.0
RELEASE_MS       = 1300.0

AWAKE_FADE_MS = 700.0   # transition opacity кроты idle/hello в snippet.html
PAW_FADE_MS   = 180.0   # transition opacity .mp-cat--paw
PAD_FADE_MS   = 100.0   # transition opacity .mp-cat--pads

SUPERSAMPLE = 4  # суперсэмплинг для сглаживания (Tk Canvas antialiasing не умеет)

# ---------------------------------------------------------------------------
# SVG-путь -> полигон (растяжка кривых в отрезки прямых)
# ---------------------------------------------------------------------------

_TOKEN_RE = re.compile(r'[MLCQZ]|-?\d*\.?\d+(?:[eE][-+]?\d+)?')


def _cubic(p0, p1, p2, p3, n=12):
    out = []
    for k in range(1, n + 1):
        t = k / n; mt = 1 - t
        out.append((mt**3*p0[0] + 3*mt*mt*t*p1[0] + 3*mt*t*t*p2[0] + t**3*p3[0],
                    mt**3*p0[1] + 3*mt*mt*t*p1[1] + 3*mt*t*t*p2[1] + t**3*p3[1]))
    return out


def _quad(p0, p1, p2, n=12):
    out = []
    for k in range(1, n + 1):
        t = k / n; mt = 1 - t
        out.append((mt*mt*p0[0] + 2*mt*t*p1[0] + t*t*p2[0],
                    mt*mt*p0[1] + 2*mt*t*p1[1] + t*t*p2[1]))
    return out


def flatten_svg_path(d, samples=12):
    """M/L/C/Q/Z (абсолютные, как в источнике) -> список подпутей-точек."""
    tokens = _TOKEN_RE.findall(d)
    i = 0
    subpaths, pts = [], []
    cur = start = (0.0, 0.0)
    cmd = None

    def nextf():
        nonlocal i
        v = float(tokens[i]); i += 1
        return v

    while i < len(tokens):
        if tokens[i] in ('M', 'L', 'C', 'Q', 'Z'):
            cmd = tokens[i]; i += 1
        if cmd == 'M':
            if pts:
                subpaths.append(pts)
            cur = (nextf(), nextf()); start = cur; pts = [cur]
        elif cmd == 'L':
            cur = (nextf(), nextf()); pts.append(cur)
        elif cmd == 'C':
            p1, p2, p3 = (nextf(), nextf()), (nextf(), nextf()), (nextf(), nextf())
            pts.extend(_cubic(cur, p1, p2, p3, samples)); cur = p3
        elif cmd == 'Q':
            p1, p2 = (nextf(), nextf()), (nextf(), nextf())
            pts.extend(_quad(cur, p1, p2, samples)); cur = p2
        elif cmd == 'Z':
            cur = start
    if pts:
        subpaths.append(pts)
    return subpaths


def _ellipse_poly(cx, cy, rx, ry, angle_deg=0.0, n=20):
    rad = math.radians(angle_deg)
    ca, sa = math.cos(rad), math.sin(rad)
    pts = []
    for k in range(n):
        t = 2 * math.pi * k / n
        lx, ly = rx * math.cos(t), ry * math.sin(t)
        pts.append((cx + lx*ca - ly*sa, cy + lx*sa + ly*ca))
    return pts


def _xf(pts, ox, oy, angle_deg):
    """Повернуть (вокруг локального нуля) и сдвинуть локальные точки лапы."""
    rad = math.radians(angle_deg)
    ca, sa = math.cos(rad), math.sin(rad)
    return [(ox + x*ca - y*sa, oy + x*sa + y*ca) for x, y in pts]


def _mix(a, b, t): return a + (b - a) * t
def _mix_pt(a, b, t): return (_mix(a[0], b[0], t), _mix(a[1], b[1], t))
def _ease_out(t): return 1 - (1 - t) ** 3
def _ease_io(t): return t * t * (3 - 2 * t)  # smoothstep — приближение cubic-bezier(.45,0,.25,1)


def _reduced_motion():
    """Грубая проверка «Показывать анимацию» в Windows (SPI_GETCLIENTAREAANIMATION)."""
    if sys.platform != 'win32':
        return False
    try:
        val = ctypes.c_int()
        ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(val), 0)
        return not bool(val.value)
    except Exception:
        return False


def _fade(img, factor):
    """Копия RGBA-слоя с альфа-каналом, умноженным на factor (None — слой пуст)."""
    if factor <= 0.0005:
        return None
    if factor >= 0.9995:
        return img
    r, g, b, a = img.split()
    a = a.point(lambda v, f=factor: int(v * f))
    return Image.merge('RGBA', (r, g, b, a))


def _approach(cur, target, dt_ms, duration_ms):
    step = dt_ms / duration_ms
    if cur < target:
        return min(target, cur + step)
    if cur > target:
        return max(target, cur - step)
    return cur


# ---------------------------------------------------------------------------
# Геометрия лапы — 1:1 порт renderPaw() из snippet.html
# ---------------------------------------------------------------------------

def _render_paw(x, y, rotation):
    dx, dy = x - SHOULDER[0], y - SHOULDER[1]
    distance = math.hypot(dx, dy) or 1.0
    ux, uy = dx / distance, dy / distance
    upper_reach = min(79.0, max(11.0, distance * .42))
    bend = min(33.0, max(8.0, distance * .18))
    bend_side = .7 + .3 * math.tanh(-dx / 45)
    fold = max(0.0, 1 - distance / 28)
    elbow = (SHOULDER[0] + ux*upper_reach + uy*bend*bend_side - fold*16,
             SHOULDER[1] + uy*upper_reach - ux*bend*bend_side + fold*12)
    upper_len = math.hypot(elbow[0]-SHOULDER[0], elbow[1]-SHOULDER[1]) or 1.0
    lower_len = math.hypot(x-elbow[0], y-elbow[1]) or 1.0
    upper_n = (-(elbow[1]-SHOULDER[1])/upper_len, (elbow[0]-SHOULDER[0])/upper_len)
    lower_n = (-(y-elbow[1])/lower_len, (x-elbow[0])/lower_len)
    nsum = (upper_n[0]+lower_n[0], upper_n[1]+lower_n[1])
    norm = math.hypot(*nsum)
    joint_n = lower_n if norm < .15 else (nsum[0]/norm, nsum[1]/norm)
    rad = math.radians(rotation)
    wrist_n = (lower_n[0]*math.cos(rad) - lower_n[1]*math.sin(rad),
               lower_n[0]*math.sin(rad) + lower_n[1]*math.cos(rad))
    wrist = (x - (x-elbow[0])/lower_len*17, y - (y-elbow[1])/lower_len*17)

    def plus(p, n, w): return (p[0]+n[0]*w, p[1]+n[1]*w)

    shoulder_upper, shoulder_lower = (13.0, 112.0), (76.0, 216.0)
    elbow_upper, elbow_lower = plus(elbow, joint_n, 16), plus(elbow, joint_n, -16)
    wrist_upper, wrist_lower = plus(wrist, wrist_n, 9), plus(wrist, wrist_n, -9)

    pts = [shoulder_upper]
    pts += _cubic(shoulder_upper,
                   plus(_mix_pt(shoulder_upper, elbow_upper, .28), joint_n, 10),
                   plus(_mix_pt(shoulder_upper, elbow_upper, .76), joint_n, 4), elbow_upper)
    pts += _cubic(elbow_upper,
                   plus(_mix_pt(elbow_upper, wrist_upper, .31), lower_n, 3),
                   _mix_pt(elbow_upper, wrist_upper, .77), wrist_upper)
    pts += _cubic(wrist_upper,
                   plus((x-(x-wrist[0])*.34, y-(y-wrist[1])*.34), wrist_n, 13),
                   plus((x, y), wrist_n, 9), (x, y))
    pts += _cubic((x, y),
                   plus((x, y), wrist_n, -10),
                   plus((x-(x-wrist[0])*.34, y-(y-wrist[1])*.34), wrist_n, -12), wrist_lower)
    pts += _cubic(wrist_lower,
                   _mix_pt(wrist_lower, elbow_lower, .34),
                   plus(_mix_pt(wrist_lower, elbow_lower, .79), lower_n, -3), elbow_lower)
    pts += _cubic(elbow_lower,
                   plus(_mix_pt(elbow_lower, shoulder_lower, .3), joint_n, -7),
                   plus(_mix_pt(elbow_lower, shoulder_lower, .73), joint_n, -10), shoulder_lower)
    pts += _quad(shoulder_lower, (40.0, 167.0), shoulder_upper)

    upper_dx, upper_dy = (elbow[0]-SHOULDER[0])/upper_len, (elbow[1]-SHOULDER[1])/upper_len
    reaching_left = min(1.0, max(0.0, -dx/70))
    shoulder = dict(cx=SHOULDER[0]+upper_dx*13, cy=SHOULDER[1]+upper_dy*13,
                     rx=_mix(33, 43, reaching_left), ry=_mix(24, 27, reaching_left),
                     angle=math.degrees(math.atan2(upper_dy, upper_dx)))
    paw_head = dict(x=x, y=y, angle=math.degrees(math.atan2(y-elbow[1], x-elbow[0])))
    return pts, shoulder, paw_head, elbow


# ---------------------------------------------------------------------------
# Геометрия (один раз на модуль — статична, не зависит от экземпляра)
# ---------------------------------------------------------------------------

_IDLE_MAIN   = flatten_svg_path(_D.IDLE_MAIN)[0]
_IDLE_NOTCH  = flatten_svg_path(_D.IDLE_NOTCH)[0]
_IDLE_WHITES = flatten_svg_path(_D.IDLE_WHITES)
_HELLO_MAIN  = flatten_svg_path(_D.HELLO_MAIN)[0]
_HELLO_TAIL  = flatten_svg_path(_D.HELLO_TAIL)[0]
_EARS        = flatten_svg_path(_D.EARS)[0]
_PIANO_BED   = flatten_svg_path(_D.PIANO_BED)[0]
_PIANO_WHITES = flatten_svg_path(_D.PIANO_WHITES)
_PADS_PATH   = flatten_svg_path(_D.PADS_PATH)[0]
_PAW_HEAD_ELLIPSE = (-8.0, 0.0, 22.0, 16.0)


class MurpianoSignature(tk.Frame):
    def __init__(self, parent, bg, scale=0.19, font_family='Georgia'):
        super().__init__(parent, bg=bg)
        self._bg = bg
        self._scale = scale
        self._reduced_motion = _reduced_motion()

        mark_w, mark_h = VIEW_W * scale, VIEW_H * scale
        label_font = (font_family, 10)
        name_font = (font_family, 10, 'bold')

        probe = tk.Canvas(self)
        label_w = probe.bbox(probe.create_text(0, 0, text='Authored by ', font=label_font, anchor='w'))[2]
        name_w = probe.bbox(probe.create_text(0, 0, text='murpiano', font=name_font, anchor='w'))[2]
        probe.destroy()

        pad_x, pad_y, icon_gap = 16, 8, 10
        plaque_h = max(44, int(mark_h) + 2 * pad_y)
        plaque_w = pad_x * 2 + label_w + name_w + icon_gap + int(mark_w)
        self._mark_ox = plaque_w - pad_x - mark_w
        self._mark_oy = (plaque_h - mark_h) / 2
        self._plaque_w, self._plaque_h = plaque_w, plaque_h

        cv = self.canvas = tk.Canvas(self, width=plaque_w, height=plaque_h,
                                      bg=bg, highlightthickness=0, cursor='hand2')
        cv.pack()

        self._plaque = self._rounded_rect(1, 1, plaque_w - 1, plaque_h - 1, 8,
                                           fill=PLAQUE_BG, outline=PLAQUE_BORDER, width=1)
        cv.create_text(pad_x, plaque_h / 2, text='Authored by ', font=label_font,
                        anchor='w', fill=PLAQUE_TEXT)
        self._name_item = cv.create_text(pad_x + label_w, plaque_h / 2, text='murpiano',
                                          font=name_font, anchor='w', fill=PLAQUE_TEXT, angle=0)

        # --- растровый "кот" — суперсэмплинг для сглаживания, см. docstring ---
        # Холст рендера занимает ВСЮ плашку, а не только контур кота: лапа
        # при наведении тянется к имени и выходит за пределы своего "вьюпорта"
        # (как overflow:visible у SVG в snippet.html) — если холст ограничить
        # размером кота, вытянутая лапа будет обрезана.
        self._ss = SUPERSAMPLE
        self._scale_work = scale * self._ss
        self._ox_work = self._mark_ox * self._ss
        self._oy_work = self._mark_oy * self._ss
        self._work_w = max(1, round(plaque_w * self._ss))
        self._work_h = max(1, round(plaque_h * self._ss))
        self._plaque_w_px = max(1, round(plaque_w))
        self._plaque_h_px = max(1, round(plaque_h))

        def PW(pts):
            sw = self._scale_work
            ox, oy = self._ox_work, self._oy_work
            return [(ox + x * sw, oy + y * sw) for x, y in pts]
        self._PW = PW

        self._idle_layer = Image.new('RGBA', (self._work_w, self._work_h), (0, 0, 0, 0))
        d = ImageDraw.Draw(self._idle_layer)
        d.polygon(PW(_IDLE_MAIN), fill=CAT_BLACK)
        d.polygon(PW(_IDLE_NOTCH), fill=(0, 0, 0, 0))
        for sp in _IDLE_WHITES:
            d.polygon(PW(sp), fill=CAT_WHITE)

        self._hello_layer = Image.new('RGBA', (self._work_w, self._work_h), (0, 0, 0, 0))
        d = ImageDraw.Draw(self._hello_layer)
        d.polygon(PW(_HELLO_TAIL), fill=CAT_BLACK)
        d.polygon(PW(_HELLO_MAIN), fill=CAT_BLACK)
        d.polygon(PW(_EARS), fill=CAT_BLACK)

        self._piano_layer = Image.new('RGBA', (self._work_w, self._work_h), (0, 0, 0, 0))
        d = ImageDraw.Draw(self._piano_layer)
        d.polygon(PW(_PIANO_BED), fill=CAT_BLACK)
        for sp in _PIANO_WHITES:
            d.polygon(PW(sp), fill=CAT_WHITE)

        self._mark_item = cv.create_image(0, 0, anchor='nw')
        self._mark_photo = None

        # --- состояние анимации ---
        self._hovering = False
        self._awake = False
        self._ready = False
        self._hunting = False
        self._pointer = None
        self._paw = list(TUCKED)
        self._paw_rotation = 0.0
        self._planted = False
        self._name_angle = 0.0
        self._name_velocity = 0.0
        self._timers = []
        self._frame_running = False
        self._last_frame = None
        self._swat_started = None
        self._glow_state = 'idle'
        self._glow_start = None
        self._release_start = None
        self._release_from = (0.0, 0.0)
        self._eyes_on = False
        self._paw_visible = False
        self._lean = False
        self._eye_offsets = [(0.0, 0.0), (0.0, 0.0)]
        self._awake_progress = 0.0
        self._paw_alpha = 0.0
        self._pad_alpha = 0.0

        cv.bind('<Enter>', self._on_enter)
        cv.bind('<Leave>', self._on_leave)
        cv.bind('<Motion>', self._on_motion)
        cv.bind('<Button-1>', lambda e: webbrowser.open(LINK_URL))

        self._draw_mark_frame()  # исходный кадр покоя — без ожидания первого тика

    # ------------------------------------------------------------------
    def _rounded_rect(self, x1, y1, x2, y2, r, **kw):
        pts = [x1+r, y1, x2-r, y1, x2, y1, x2, y1+r,
               x2, y2-r, x2, y2, x2-r, y2, x1+r, y2,
               x1, y2, x1, y2-r, x1, y1+r, x1, y1]
        return self.canvas.create_polygon(pts, smooth=True, **kw)

    def to_svg(self, px, py):
        return ((px - self._mark_ox) / self._scale, (py - self._mark_oy) / self._scale)

    # ------------------------------------------------------------------
    def _schedule(self, fn, ms):
        self._timers.append(self.canvas.after(ms, fn))

    def _cancel_timers(self):
        for tid in self._timers:
            try:
                self.canvas.after_cancel(tid)
            except Exception:
                pass
        self._timers.clear()

    # ------------------------------------------------------------------
    def _on_enter(self, event):
        self._hovering = True
        self._pointer = (event.x, event.y)
        self._begin()
        self._update_eyes(event.x, event.y)

    def _on_motion(self, event):
        self._pointer = (event.x, event.y)
        if self._eyes_on:
            self._update_eyes(event.x, event.y)
        self._check_reach()

    def _on_leave(self, _event):
        self._hovering = False
        self._pointer = None
        self._set_hunting(False)
        self._release_glow()
        self._stop()

    # ------------------------------------------------------------------
    def _is_in_reach(self):
        if self._pointer is None or not self._hovering or self._reduced_motion:
            return False
        px, py = self._pointer
        mark_w = VIEW_W * self._scale
        left = max(0, self._mark_ox - mark_w * .95)
        return left <= px <= self._plaque_w and 0 <= py <= self._plaque_h

    def _set_hunting(self, next_state):
        if self._hunting == next_state:
            return
        self._hunting = next_state
        if next_state:
            self._planted = False
            self._swat_started = self._now_ms()
        if self._pointer:
            self._update_eyes(*self._pointer)

    def _check_reach(self):
        if self._ready:
            self._set_hunting(self._is_in_reach())

    def _swat_target(self):
        if self._pointer is None:
            return GUARD
        return self.to_svg(*self._pointer)

    # ------------------------------------------------------------------
    def _now_ms(self):
        return self.canvas.tk.call('clock', 'milliseconds')

    def _glow_frame(self, now):
        if self._reduced_motion:
            return 0.0, 0.0
        if self._glow_state == 'running':
            elapsed = now - self._glow_start
            wave = (1 - math.cos(2 * math.pi * elapsed / GLOW_PERIOD_MS)) / 2
            eye_fade = min(1.0, elapsed / EYE_FADE_MS)
            return wave, wave * eye_fade
        if self._glow_state == 'releasing':
            t = min(1.0, (now - self._release_start) / RELEASE_MS)
            factor = (1 + math.cos(math.pi * t)) / 2
            if t >= 1:
                self._glow_state = 'idle'
            gf, ef = self._release_from
            return gf * factor, ef * factor
        return 0.0, 0.0

    def _start_glow(self):
        if self._glow_state == 'running':
            return
        self._glow_state = 'running'
        self._glow_start = self._now_ms()

    def _release_glow(self):
        if self._glow_state == 'idle':
            return
        self._release_from = self._glow_frame(self._now_ms())
        self._release_start = self._now_ms()
        self._glow_state = 'releasing'

    def _blend(self, c1, c2, t):
        r1, g1, b1 = self.winfo_rgb(c1)[0]//256, self.winfo_rgb(c1)[1]//256, self.winfo_rgb(c1)[2]//256
        r2, g2, b2 = self.winfo_rgb(c2)[0]//256, self.winfo_rgb(c2)[1]//256, self.winfo_rgb(c2)[2]//256
        return f'#{int(_mix(r1,r2,t)):02x}{int(_mix(g1,g2,t)):02x}{int(_mix(b1,b2,t)):02x}'

    def _apply_glow(self, now):
        glow, _eye = self._glow_frame(now)
        self.canvas.itemconfigure(self._plaque, outline=self._blend(PLAQUE_BORDER, GLOW_COLOR, glow),
                                   width=1 + glow)

    def _draw_eye(self, draw, svg_cx, svg_cy, svg_r, color):
        sw = self._scale_work
        cx = self._ox_work + svg_cx * sw
        cy = self._oy_work + svg_cy * sw
        r = svg_r * sw
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=color)

    # ------------------------------------------------------------------
    def _update_eyes(self, px, py):
        sx, sy = self.to_svg(px, py)
        if self._hunting:
            ox = 20 * math.tanh((sx - 53) / 65)
            oy = 20 * math.tanh((sy - 57) / 65)
            ell = math.hypot(ox / 20, oy / 19)
            if ell > 1:
                ox /= ell; oy /= ell
            self._eye_offsets = [(ox, oy), (ox, oy)]
            return
        offsets = []
        for cx, cy in EYE_IDLE_ANCHORS:
            dx, dy = sx - cx, sy - cy
            length = math.hypot(dx, dy) or 1
            dist = min(IDLE_EYE_OFFSET, length * .18)
            offsets.append((dx / length * dist, dy / length * dist))
        self._eye_offsets = offsets

    def _reset_eyes(self):
        self._eye_offsets = [(0.0, 0.0), (0.0, 0.0)]

    # ------------------------------------------------------------------
    def _name_contact(self):
        bbox = self.canvas.bbox(self._name_item)
        if not bbox:
            return TUCKED
        x0, y0, x1, _y1 = bbox
        return self.to_svg(x1 - 2, y0 + 2)

    def _spring_name(self, dt_ms):
        target = 3.8 if (self._awake and self._planted and self._lean and not self._hunting) else 0.0
        if self._reduced_motion:
            self._name_angle, self._name_velocity = target, 0.0
        else:
            seconds = dt_ms / 1000.0
            self._name_velocity += (target - self._name_angle) * 175 * seconds
            self._name_velocity *= math.exp(-9.3 * seconds)
            self._name_angle += self._name_velocity * seconds
            if abs(target - self._name_angle) < .008 and abs(self._name_velocity) < .06:
                self._name_angle, self._name_velocity = target, 0.0
        self.canvas.itemconfigure(self._name_item, angle=-self._name_angle)

    # ------------------------------------------------------------------
    def _draw_mark_frame(self):
        now = self._now_ms()
        W, H = self._work_w, self._work_h
        frame = Image.new('RGBA', (W, H), (0, 0, 0, 0))

        aw = _ease_io(self._awake_progress)
        idle_l = _fade(self._idle_layer, 1.0 - aw)
        if idle_l is not None:
            frame.alpha_composite(idle_l)
        hello_l = _fade(self._hello_layer, aw)
        if hello_l is not None:
            frame.alpha_composite(hello_l)
        frame.alpha_composite(self._piano_layer)

        if self._eyes_on:
            draw = ImageDraw.Draw(frame)
            _glow, eye = self._glow_frame(now)
            if self._hunting:
                ox, oy = self._eye_offsets[0]
                self._draw_eye(draw, 39.0 + ox, 57.0 + oy, 6.5, HUNT_COLOR)
                self._draw_eye(draw, 67.0 + ox, 57.0 + oy, 6.5, HUNT_COLOR)
            else:
                for (x0, y0, x1, y1), (ox, oy) in zip(EYE_SPECS, self._eye_offsets):
                    r = _mix(1, 3.5, eye)
                    cx, cy = _mix(x0, x1, eye) + ox, _mix(y0, y1, eye) + oy
                    self._draw_eye(draw, cx, cy, r, CAT_WHITE)

        pw = _ease_io(self._paw_alpha)
        if pw > 0.0005:
            sw = self._scale_work
            paw_layer = Image.new('RGBA', (W, H), (0, 0, 0, 0))
            pdraw = ImageDraw.Draw(paw_layer)
            pts, shoulder, paw_head, elbow = _render_paw(self._paw[0], self._paw[1], self._paw_rotation)
            pdraw.polygon(self._PW(pts), fill=CAT_BLACK)
            sh_poly = _ellipse_poly(shoulder['cx'], shoulder['cy'], shoulder['rx'], shoulder['ry'], shoulder['angle'])
            pdraw.polygon(self._PW(sh_poly), fill=CAT_BLACK)
            er = 15 * sw
            ex, ey = self._ox_work + elbow[0] * sw, self._oy_work + elbow[1] * sw
            pdraw.ellipse((ex - er, ey - er, ex + er, ey + er), fill=CAT_BLACK)
            head_poly = _xf(_ellipse_poly(*_PAW_HEAD_ELLIPSE), 0, 0, paw_head['angle'])
            ox = self._ox_work + paw_head['x'] * sw
            oy = self._oy_work + paw_head['y'] * sw
            pdraw.polygon([(ox + x * sw, oy + y * sw) for x, y in head_poly], fill=CAT_BLACK)

            pd = _ease_io(self._pad_alpha)
            if pd > 0.0005:
                pad_layer = Image.new('RGBA', (W, H), (0, 0, 0, 0))
                pdraw2 = ImageDraw.Draw(pad_layer)
                pad_shapes = [_PADS_PATH] + [_ellipse_poly(cx, cy, rx, ry) for cx, cy, rx, ry in _D.PADS_ELLIPSES]
                outline_w = max(1, round(self._ss * 0.9))
                for shape in pad_shapes:
                    rotated = _xf(shape, 0, 0, paw_head['angle'])
                    poly = [(ox + x * sw, oy + y * sw) for x, y in rotated]
                    pdraw2.polygon(poly, fill=PAD_COLOR)
                    pdraw2.line(poly + [poly[0]], fill=CAT_BLACK, width=outline_w, joint='curve')
                pad_l = _fade(pad_layer, pd)
                if pad_l is not None:
                    paw_layer.alpha_composite(pad_l)

            faded = _fade(paw_layer, pw)
            if faded is not None:
                frame.alpha_composite(faded)

        small = frame.resize((self._plaque_w_px, self._plaque_h_px), Image.LANCZOS)
        self._mark_photo = ImageTk.PhotoImage(small)
        self.canvas.itemconfigure(self._mark_item, image=self._mark_photo)

    # ------------------------------------------------------------------
    def _animate(self):
        now = self._now_ms()
        dt = min(50, max(1, now - self._last_frame)) if self._last_frame else 16
        self._last_frame = now
        self._apply_glow(now)

        self._awake_progress = _approach(self._awake_progress, 1.0 if self._awake else 0.0, dt, AWAKE_FADE_MS)
        self._paw_alpha = _approach(self._paw_alpha, 1.0 if (self._awake and self._paw_visible) else 0.0,
                                     dt, PAW_FADE_MS)
        self._pad_alpha = _approach(self._pad_alpha, 1.0 if self._hunting else 0.0, dt, PAD_FADE_MS)

        paw_visible = self._awake and self._paw_visible
        goal = list(self._name_contact()) if paw_visible else list(TUCKED)
        paw_rotation = self._name_angle
        strike = None

        if self._hunting:
            phase = ((now - self._swat_started) % SWAT_PERIOD_MS) / SWAT_PERIOD_MS
            hit = self._swat_target()
            raised = (hit[0] - 7, hit[1] - 38)
            if phase < .18:
                goal, paw_rotation = list(GUARD), -19
            elif phase < .36:
                goal, paw_rotation = list(_mix_pt(GUARD, raised, _ease_out((phase - .18) / .18))), -24
            elif phase < .49:
                t = ((phase - .36) / .13) ** 2
                goal, paw_rotation = list(_mix_pt(raised, hit, t)), _mix(-24, 18, t)
            elif phase < .55:
                goal, paw_rotation, strike = list(hit), 18, hit
            elif phase < .77:
                t = _ease_out((phase - .55) / .22)
                goal, paw_rotation = list(_mix_pt(hit, GUARD, t)), _mix(18, -19, t)
            else:
                goal, paw_rotation = list(GUARD), -19
            self._planted = False
        elif paw_visible:
            gap = math.hypot(goal[0] - self._paw[0], goal[1] - self._paw[1])
            if gap < 2:
                self._planted = True
        else:
            self._planted = False

        smoothing = min(1.0, dt / (17 if self._hunting else 65))
        self._paw[0] += (goal[0] - self._paw[0]) * smoothing
        self._paw[1] += (goal[1] - self._paw[1]) * smoothing
        if strike:
            self._paw[0], self._paw[1] = strike

        self._spring_name(dt)
        if self._planted and not self._hunting:
            moving = self._name_contact()
            if moving:
                self._paw[0], self._paw[1] = moving
            paw_rotation = self._name_angle

        self._paw_rotation = paw_rotation
        self._draw_mark_frame()

        if (not self._awake and self._awake_progress <= 0.001 and self._paw_alpha <= 0.001
                and self._pad_alpha <= 0.001 and self._name_angle == 0 and self._name_velocity == 0
                and self._glow_state == 'idle'):
            self._frame_running = False
            self._last_frame = None
            return
        self.canvas.after(16, self._animate)

    # ------------------------------------------------------------------
    def _begin(self):
        self._start_glow()
        if self._awake:
            return
        self._awake = True
        if not self._frame_running:
            self._frame_running = True
            self._last_frame = None
            self.canvas.after(16, self._animate)

        if self._reduced_motion:
            self._eyes_on = self._paw_visible = self._lean = self._ready = True
            return
        self._schedule(lambda: setattr(self, '_eyes_on', True), 680)
        self._schedule(lambda: setattr(self, '_paw_visible', True), 1030)
        self._schedule(lambda: setattr(self, '_lean', True), 1370)
        self._schedule(self._become_ready, 1590)

    def _become_ready(self):
        self._ready = True
        self._check_reach()

    def _stop(self):
        self._release_glow()
        if not self._awake:
            return
        self._awake = self._ready = self._hunting = False
        self._planted = False
        self._cancel_timers()
        self._eyes_on = self._paw_visible = self._lean = False
        self._reset_eyes()
