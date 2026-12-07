"""Procedural illustrations: calm night landscapes, title cards and thumbnails.

Everything is drawn by code (no image AI, no stock photos), so it costs nothing,
has no third-party rights and keeps one recognisable style across the channel.
"""
from __future__ import annotations

import math
import textwrap
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

SS = 2  # supersampling for shapes drawn with PIL (anti-aliasing)


def C(*rgb) -> np.ndarray:
    return np.array(rgb, dtype=np.float32)


def mix(a, b, t):
    return a + (b - a) * t


def smooth(t):
    t = np.clip(t, 0, 1)
    return t * t * (3 - 2 * t)


# top of sky, middle of sky, horizon glow, nearest land
PALETTES = {
    "indigo": (C(6, 9, 28), C(22, 32, 78), C(78, 92, 150), C(5, 7, 18)),
    "violet": (C(12, 7, 28), C(44, 26, 80), C(128, 86, 156), C(9, 6, 19)),
    "teal": (C(3, 13, 22), C(12, 44, 62), C(52, 118, 132), C(3, 11, 16)),
    "amber": (C(14, 11, 30), C(58, 42, 70), C(196, 128, 92), C(12, 8, 14)),
    "rose": (C(14, 9, 30), C(62, 36, 76), C(186, 106, 128), C(11, 7, 18)),
    "slate": (C(8, 10, 15), C(34, 41, 54), C(98, 110, 128), C(7, 8, 12)),
}
TIMES = {
    "night": dict(warm=None, mix=0.0, lift=0.0, stars=1.0),
    "twilight": dict(warm=C(236, 150, 118), mix=0.45, lift=0.12, stars=0.45),
    "dawn": dict(warm=C(244, 196, 150), mix=0.55, lift=0.25, stars=0.12),
}
MOONLIGHT = C(246, 240, 222)
STARLIGHT = C(225, 232, 255)
WINDOW = C(255, 192, 118)
HORIZON_Y = {
    "mountains": 0.56, "hills": 0.62, "forest": 0.60, "lake": 0.60,
    "sea": 0.60, "village": 0.62, "snowfield": 0.60, "meadow": 0.66,
}


class Canvas:
    def __init__(self, w: int, h: int, rng: np.random.Generator):
        self.w, self.h, self.rng = w, h, rng
        self.img = np.zeros((h, w, 3), np.float32)
        self.yy = np.arange(h, dtype=np.float32)[:, None]
        self.xx = np.arange(w, dtype=np.float32)[None, :]

    def paint(self, mask: np.ndarray, color) -> None:
        m = mask[..., None] if mask.ndim == 2 else mask
        self.img = self.img * (1 - m) + np.asarray(color, np.float32) * m

    def add(self, mask: np.ndarray, color, strength: float = 1.0) -> None:
        m = mask[..., None] if mask.ndim == 2 else mask
        self.img += m * np.asarray(color, np.float32) * strength

    def shapes(self, draw_fn) -> np.ndarray:
        """Draw with PIL at 2x size and return an anti-aliased 0..1 mask."""
        im = Image.new("L", (self.w * SS, self.h * SS), 0)
        draw_fn(ImageDraw.Draw(im))
        im = im.resize((self.w, self.h), Image.LANCZOS)
        return np.asarray(im, np.float32) / 255.0

    def blurred(self, draw_fn, radius: float) -> np.ndarray:
        im = Image.new("L", (self.w, self.h), 0)
        draw_fn(ImageDraw.Draw(im))
        im = im.filter(ImageFilter.GaussianBlur(radius))
        return np.asarray(im, np.float32) / 255.0


# ---------------------------------------------------------------------------
# building blocks
# ---------------------------------------------------------------------------
def ridge_line(rng, w, base, amp, octaves=5, rough=0.5, freq=2.5, linear=False) -> np.ndarray:
    x = np.linspace(0, 1, w)
    y = np.zeros(w)
    a, total = 1.0, 0.0
    for _ in range(octaves):
        pos = (x + rng.random()) * freq
        idx = np.floor(pos).astype(int)
        frac = pos - idx
        pts = rng.uniform(-1, 1, idx.max() + 2)
        f = frac if linear else (1 - np.cos(frac * np.pi)) / 2
        y += a * (pts[idx] * (1 - f) + pts[idx + 1] * f)
        total += a
        a *= rough
        freq *= 2.2
    return (base - amp * y / total).astype(np.float32)


def land_layer(cv: Canvas, ridge: np.ndarray, color, shade: float = 0.3) -> None:
    depth = cv.yy - ridge[None, :]
    cov = np.clip(depth + 0.5, 0, 1)
    darken = 1 - shade * np.clip(depth / (cv.h * 0.4), 0, 1)
    cv.paint(cov, np.asarray(color, np.float32) * darken[..., None])


def fog(cv: Canvas, y_center: float, height: float, strength: float, color) -> None:
    profile = np.exp(-(((cv.yy - y_center) / height) ** 2))
    wobble = ridge_line(cv.rng, cv.w, 0.8, 0.2, octaves=3, rough=0.5, freq=2)[None, :]
    cv.paint(np.clip(strength * profile * wobble, 0, 1), color)


def sky(cv: Canvas, top, mid, horizon, horizon_y: float) -> None:
    t = (cv.yy / horizon_y)[..., None]
    a = smooth(t / 0.55)
    b = smooth((t - 0.55) / 0.45) ** 1.3
    col = mix(mix(top, mid, a), horizon, b)
    cv.img = np.broadcast_to(col, (cv.h, cv.w, 3)).astype(np.float32).copy()


def stars(cv: Canvas, horizon_y: float, density: float) -> None:
    rng = cv.rng
    n = int(1300 * density * cv.w * cv.h / (1920 * 1080))
    if n <= 0:
        return
    xs = rng.uniform(0, cv.w - 1, n).astype(int)
    ys = (horizon_y * rng.random(n) ** 1.5).astype(int)
    level = 0.15 + 0.85 * rng.random(n) ** 4
    layer = np.zeros((cv.h, cv.w), np.float32)
    np.maximum.at(layer, (ys, xs), level)
    bright = rng.choice(n, size=max(3, n // 45), replace=False)

    def draw(d: ImageDraw.ImageDraw):
        for i in bright:
            r = rng.uniform(1.0, 2.2) * cv.h / 1080
            d.ellipse([xs[i] - r, ys[i] - r, xs[i] + r, ys[i] + r], fill=int(200 + 55 * rng.random()))

    glow = cv.blurred(draw, 2.2 * cv.h / 1080)
    layer = np.maximum(layer, np.clip(glow * 2.2, 0, 1))
    fade = np.clip((horizon_y - cv.yy) / (0.45 * horizon_y), 0, 1)
    cv.add(layer * fade, STARLIGHT)


def moon(cv: Canvas, phase: str, cx: float, cy: float, r: float, horizon) -> None:
    d = np.sqrt((cv.xx - cx) ** 2 + (cv.yy - cy) ** 2)
    power = {"full": 1.0, "half": 0.75, "crescent": 0.5}[phase]
    halo = (0.07 * np.exp(-d / (r * 7)) + 0.22 * np.exp(-d / (r * 1.7))) * power
    cv.add(halo, mix(horizon, MOONLIGHT, 0.6))
    cov = np.clip(r - d + 0.5, 0, 1)
    if phase == "crescent":
        sd = np.sqrt((cv.xx - (cx - 0.55 * r)) ** 2 + (cv.yy - (cy - 0.18 * r)) ** 2)
        cov = cov * (1 - np.clip(r * 0.98 - sd + 0.5, 0, 1))
    elif phase == "half":
        cov = cov * np.clip(cv.xx - cx + 0.5, 0, 1)
    tex = np.ones_like(d)
    for _ in range(5):
        mx, my = cx + cv.rng.uniform(-0.5, 0.5) * r, cy + cv.rng.uniform(-0.5, 0.5) * r
        s = cv.rng.uniform(0.12, 0.3) * r
        tex -= 0.09 * np.exp(-((cv.xx - mx) ** 2 + (cv.yy - my) ** 2) / (2 * s * s))
    cv.paint(cov, MOONLIGHT * tex[..., None])


def pines(cv: Canvas, ridge: np.ndarray, count: int, hmin: float, hmax: float, x_range=(0.0, 1.0)):
    rng = cv.rng

    def draw(d: ImageDraw.ImageDraw):
        for _ in range(count):
            x = rng.uniform(x_range[0], x_range[1]) * (cv.w - 1)
            height = rng.uniform(hmin, hmax)
            base = ridge[int(x)] + height * 0.12
            tiers = 4
            for t in range(tiers):
                ty = base - height * 0.78 * t / tiers
                tw = height * 0.26 * (1 - 0.62 * t / tiers)
                tip = ty - height * 0.42
                d.polygon([((x - tw) * SS, ty * SS), ((x + tw) * SS, ty * SS), (x * SS, tip * SS)], fill=255)
            d.rectangle([(x - height * 0.03) * SS, (base - height * 0.1) * SS,
                         (x + height * 0.03) * SS, (base + height * 0.2) * SS], fill=255)

    return cv.shapes(draw)


def round_trees(cv: Canvas, ridge: np.ndarray, count: int, hmin: float, hmax: float, x_range=(0.0, 1.0)):
    rng = cv.rng

    def draw(d: ImageDraw.ImageDraw):
        for _ in range(count):
            x = rng.uniform(x_range[0], x_range[1]) * (cv.w - 1)
            height = rng.uniform(hmin, hmax)
            base = ridge[int(x)] + height * 0.08
            cr = height * 0.36
            cy = base - height + cr
            d.rectangle([(x - height * 0.035) * SS, (cy) * SS, (x + height * 0.035) * SS, (base + 4) * SS], fill=255)
            for _ in range(4):
                ox, oy = rng.uniform(-0.45, 0.45) * cr, rng.uniform(-0.35, 0.3) * cr
                rr = cr * rng.uniform(0.6, 0.85)
                d.ellipse([(x + ox - rr) * SS, (cy + oy - rr) * SS, (x + ox + rr) * SS, (cy + oy + rr) * SS], fill=255)

    return cv.shapes(draw)


def houses(cv: Canvas, ridge: np.ndarray, count: int, scale: float, x_range=(0.3, 0.7)):
    """Returns (silhouette mask, window light mask)."""
    rng = cv.rng
    plan = []
    x = x_range[0] * cv.w
    for _ in range(count):
        bw = rng.uniform(28, 50) * scale
        bh = rng.uniform(18, 30) * scale
        plan.append((x, bw, bh, rng.random() < 0.5, rng.random()))
        x += bw + rng.uniform(4, 40) * scale
        if x > x_range[1] * cv.w:
            break
    windows = []

    def draw(d: ImageDraw.ImageDraw):
        for x0, bw, bh, chimney, _ in plan:
            base = ridge[int(min(x0 + bw / 2, cv.w - 1))] + 6 * scale
            top = base - bh
            d.rectangle([x0 * SS, top * SS, (x0 + bw) * SS, (base + 40) * SS], fill=255)
            over = 4 * scale
            d.polygon([((x0 - over) * SS, top * SS), ((x0 + bw + over) * SS, top * SS),
                       ((x0 + bw / 2) * SS, (top - bh * 0.75) * SS)], fill=255)
            if chimney:
                cx = x0 + bw * 0.72
                d.rectangle([cx * SS, (top - bh * 0.6) * SS, (cx + 5 * scale) * SS, top * SS], fill=255)
            for _ in range(rng.integers(1, 4)):
                if rng.random() < 0.65:
                    wx = x0 + rng.uniform(0.15, 0.75) * bw
                    wy = top + rng.uniform(0.25, 0.55) * bh
                    windows.append((wx, wy, 5 * scale, 6 * scale))

    sil = cv.shapes(draw)

    def draw_windows(d: ImageDraw.ImageDraw):
        for wx, wy, ww, wh in windows:
            d.rectangle([wx * SS, wy * SS, (wx + ww) * SS, (wy + wh) * SS], fill=255)

    light = cv.shapes(draw_windows)
    return sil, light


def glow_of(mask: np.ndarray, radius: float) -> np.ndarray:
    im = Image.fromarray((np.clip(mask, 0, 1) * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(radius))
    return np.asarray(im, np.float32) / 255.0


def water(cv: Canvas, wl: int, horizon, land) -> None:
    h, w = cv.h, cv.w
    rows = h - wl
    src = np.clip(wl - 1 - np.arange(rows) * 0.9, 0, None).astype(int)
    refl = cv.img[src].copy()
    phase = cv.rng.uniform(0, 6.28)
    for i in range(rows):
        depth = i / rows
        shift = int(round((0.5 + 4 * depth) * math.sin(i * 0.3 + phase)))
        if shift:
            refl[i] = np.roll(refl[i], shift, axis=0)
    soft = Image.fromarray(np.clip(refl, 0, 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(1.6 * h / 1080))
    refl = np.asarray(soft, np.float32)
    t = (np.arange(rows, dtype=np.float32) / rows)[:, None, None]
    base = mix(mix(horizon, land, 0.55), land * 0.7, smooth(t))
    cv.img[wl:] = base * 0.5 + refl * 0.5 * (1 - 0.85 * t)


def moon_path(cv: Canvas, wl: int, cx: float, r: float, power: float) -> None:
    rng = cv.rng

    def draw(d: ImageDraw.ImageDraw):
        for _ in range(int(320 * cv.h / 1080)):
            depth = rng.random() ** 1.7
            y = wl + 2 + depth * (cv.h - wl - 4)
            half = r * (0.5 + depth * 2.4) * rng.uniform(0.25, 1.0)
            xc = cx + rng.normal(0, r * 0.3 * (0.4 + depth))
            th = rng.uniform(1, 2.6) * cv.h / 1080
            d.rectangle([xc - half, y, xc + half, y + th], fill=int(255 * (1 - 0.7 * depth) * rng.uniform(0.3, 1)))

    mask = cv.blurred(draw, 1.2)
    cv.add(mask, MOONLIGHT, 0.75 * power)


def rain(cv: Canvas, amount: float = 1.0) -> None:
    rng = cv.rng

    def draw(d: ImageDraw.ImageDraw):
        for _ in range(int(1400 * amount)):
            x, y = rng.uniform(-100, cv.w), rng.uniform(-60, cv.h)
            ln = rng.uniform(18, 46) * cv.h / 1080
            d.line([x, y, x + ln * 0.22, y + ln], fill=int(rng.uniform(40, 120)), width=1)

    cv.add(cv.blurred(draw, 0.6), C(200, 210, 235), 0.55)


def snow(cv: Canvas, amount: float = 1.0) -> None:
    rng = cv.rng
    for radius, count, blur in ((1.3, 900, 0.5), (3.0, 160, 1.8)):
        def draw(d: ImageDraw.ImageDraw, radius=radius, count=count):
            for _ in range(int(count * amount)):
                x, y = rng.uniform(0, cv.w), rng.uniform(0, cv.h)
                r = radius * rng.uniform(0.6, 1.3) * cv.h / 1080
                d.ellipse([x - r, y - r, x + r, y + r], fill=int(rng.uniform(150, 255)))

        cv.paint(np.clip(cv.blurred(draw, blur) * 0.85, 0, 1), C(232, 238, 252))


def fireflies(cv: Canvas, y0: float, count: int) -> None:
    rng = cv.rng

    def draw(d: ImageDraw.ImageDraw):
        for _ in range(count):
            x, y = rng.uniform(0, cv.w), rng.uniform(y0, cv.h * 0.95)
            r = rng.uniform(1.5, 3) * cv.h / 1080
            d.ellipse([x - r, y - r, x + r, y + r], fill=255)

    m = cv.blurred(draw, 2.5)
    cv.add(np.clip(m * 2.5, 0, 1), C(255, 226, 140), 0.9)


def finish(cv: Canvas) -> Image.Image:
    # vignette
    nx = (cv.xx / cv.w - 0.5) * 2
    ny = (cv.yy / cv.h - 0.5) * 2
    vig = 1 - 0.32 * np.clip((nx ** 2 * 0.8 + ny ** 2) / 1.8, 0, 1) ** 1.2
    img = cv.img * vig[..., None]
    # fine grain keeps gradients from banding after YouTube compression
    img += cv.rng.normal(0, 1.4, img.shape).astype(np.float32)
    return Image.fromarray(np.clip(img, 0, 255).astype(np.uint8), "RGB")


# ---------------------------------------------------------------------------
# scenes
# ---------------------------------------------------------------------------
def render_scene(setting: str, time_of_day: str, weather: str, moon_phase: str, palette: str,
                 size: tuple[int, int], seed: int, moon_pos: tuple[float, float] | None = None) -> Image.Image:
    w, h = size
    rng = np.random.default_rng(seed)
    cv = Canvas(w, h, rng)
    top, mid, hor, land = PALETTES.get(palette, PALETTES["indigo"])
    tod = TIMES.get(time_of_day, TIMES["night"])
    if tod["warm"] is not None:
        hor = mix(hor, tod["warm"], tod["mix"])
        mid = mix(mid, hor, tod["lift"])
        top = mix(top, mid, tod["lift"] * 0.6)
    hy = HORIZON_Y.get(setting, 0.6) * h
    sky(cv, top, mid, hor, hy)

    star_density = tod["stars"] * (0.35 if weather in ("rain", "snow") else 1.0) * (0.6 if moon_phase == "full" else 1.0)
    stars(cv, hy, star_density)

    has_moon = moon_phase != "none" and weather != "rain"
    if moon_pos:
        mx, my = moon_pos[0] * w, moon_pos[1] * h
    else:
        mx, my = rng.uniform(0.18, 0.82) * w, rng.uniform(0.13, 0.3) * h
    mr = 0.045 * h
    if has_moon:
        moon(cv, moon_phase, mx, my, mr, hor)
    if time_of_day in ("twilight", "dawn"):
        glow = np.exp(-((cv.yy - hy) / (h * 0.12)) ** 2)
        cv.add(np.broadcast_to(glow, (h, w)).copy(), tod["warm"], 0.18)

    haze = mix(hor, mid, 0.35) * 0.8
    if setting == "snowfield":
        far, near = mix(hor, C(220, 228, 245), 0.25) * 0.62, mix(mid, C(175, 190, 225), 0.55) * 0.62
    else:
        far, near = haze * 0.95, land

    def layer_colors(n):
        return [mix(far, near, (i / max(1, n - 1)) ** 0.8) for i in range(n)]

    mist = weather == "mist"
    fog_strength = 0.42 if mist else 0.14
    fog_col = mix(hor, C(220, 225, 240), 0.25)

    if setting in ("lake", "sea"):
        wl = int(hy)
        if setting == "lake":
            cols = layer_colors(4)
            for i, (base, amp) in enumerate(((0.0, 0.16), (0.0, 0.09))):
                r = ridge_line(rng, w, wl - h * 0.005, h * amp, octaves=5, rough=0.45, linear=(i == 0))
                land_layer(cv, r, cols[i + 1] if i else cols[0], shade=0.05)
                if i == 1:
                    cv.paint(pines(cv, r, 120, h * 0.02, h * 0.045), cols[i + 1])
            fog(cv, wl - h * 0.01, h * 0.025, fog_strength + 0.1, fog_col)
        else:
            if rng.random() < 0.5:  # a distant island on the horizon
                xs = np.linspace(0, 1, w)
                bell = np.exp(-((xs - rng.uniform(0.2, 0.8)) / rng.uniform(0.05, 0.1)) ** 2)
                bumps = ridge_line(rng, w, 0.0, -1.0, octaves=4, rough=0.5)  # values in -1..1
                r = wl + 1 - bell * h * 0.035 * (0.75 + 0.25 * bumps)
                land_layer(cv, r.astype(np.float32), mix(far, near, 0.3), shade=0)
        water(cv, wl, hor, land)
        if has_moon:
            moon_path(cv, wl, mx, mr, {"full": 1.0, "half": 0.7, "crescent": 0.45}[moon_phase])
        if setting == "lake":
            def reeds(d: ImageDraw.ImageDraw):
                for side in (0, 1):
                    for _ in range(70):
                        x = (rng.uniform(0, 0.16) if side == 0 else rng.uniform(0.86, 1.0)) * w
                        ln = rng.uniform(0.06, 0.2) * h
                        lean = rng.normal(0, 0.08) * ln
                        d.line([x * SS, h * SS, (x + lean) * SS, (h - ln) * SS], fill=255, width=int(3 * SS * h / 1080))
            cv.paint(cv.shapes(reeds), land * 0.8)
        else:
            side = rng.random() < 0.5
            xs = np.linspace(0, 1, w)
            cliff_x = rng.uniform(0.18, 0.3)
            dist = xs if side else 1 - xs
            cliff = ridge_line(rng, w, h * 0.72, h * 0.06, octaves=5, rough=0.55, linear=True)
            cliff = np.where(dist < cliff_x, cliff + (h * 0.35) * smooth(dist / cliff_x) ** 3, h + 5)
            land_layer(cv, cliff.astype(np.float32), land, shade=0.2)
            if rng.random() < 0.6:
                lx = int((cliff_x * 0.45 if side else 1 - cliff_x * 0.45) * w)
                ly = cliff[lx]
                lw, lh = h * 0.022, h * 0.11

                def tower(d: ImageDraw.ImageDraw):
                    d.polygon([((lx - lw) * SS, (ly + 4) * SS), ((lx + lw) * SS, (ly + 4) * SS),
                               ((lx + lw * 0.65) * SS, (ly - lh) * SS), ((lx - lw * 0.65) * SS, (ly - lh) * SS)], fill=255)
                    d.rectangle([(lx - lw * 0.9) * SS, (ly - lh - lw * 1.2) * SS, (lx + lw * 0.9) * SS, (ly - lh) * SS], fill=255)
                    d.polygon([((lx - lw) * SS, (ly - lh - lw * 1.2) * SS), ((lx + lw) * SS, (ly - lh - lw * 1.2) * SS),
                               (lx * SS, (ly - lh - lw * 2.2) * SS)], fill=255)

                cv.paint(cv.shapes(tower), land)
                lamp = np.exp(-(((cv.xx - lx) ** 2 + (cv.yy - (ly - lh - lw * 0.6)) ** 2) / (2 * (lw * 0.5) ** 2)))
                cv.add(np.clip(lamp * 2.5, 0, 1), WINDOW)
                cv.add(np.exp(-(((cv.xx - lx) ** 2 + (cv.yy - (ly - lh - lw * 0.6)) ** 2) / (2 * (lw * 4) ** 2))), WINDOW, 0.25)
    else:
        if setting == "mountains":
            specs = [(0.47, 0.2, True, 6, 0.55), (0.56, 0.14, True, 6, 0.5), (0.72, 0.06, False, 4, 0.4), (0.86, 0.05, False, 4, 0.4)]
        elif setting == "meadow":
            specs = [(0.64, 0.05, False, 3, 0.35), (0.72, 0.05, False, 3, 0.35), (0.84, 0.04, False, 3, 0.3)]
        else:
            specs = [(0.6, 0.08, False, 4, 0.4), (0.68, 0.07, False, 4, 0.4), (0.78, 0.06, False, 4, 0.35), (0.9, 0.05, False, 3, 0.35)]
        cols = layer_colors(len(specs))
        for i, (base, amp, linear, octv, rough) in enumerate(specs):
            r = ridge_line(rng, w, base * h, amp * h, octaves=octv, rough=rough, linear=linear)
            land_layer(cv, r, cols[i])
            near_t = i / max(1, len(specs) - 1)
            tree_col = land if setting == "snowfield" else cols[i]
            if setting in ("forest", "snowfield") and i >= 1:
                cnt = int((200 if setting == "forest" else 60) * (1.2 - near_t * 0.6))
                cv.paint(pines(cv, r, cnt, h * (0.03 + near_t * 0.1), h * (0.05 + near_t * 0.16)), tree_col)
            elif setting == "mountains" and i == len(specs) - 1:
                cv.paint(pines(cv, r, 40, h * 0.06, h * 0.13), cols[i])
            elif setting == "hills" and i >= 2:
                cv.paint(round_trees(cv, r, 6 + i * 3, h * (0.04 + near_t * 0.06), h * (0.06 + near_t * 0.08)), cols[i])
            elif setting == "village":
                if i == 1:
                    sil, light = houses(cv, r, 14, h / 1080 * 1.1, x_range=(rng.uniform(0.15, 0.35), rng.uniform(0.6, 0.85)))
                    cv.paint(sil, cols[i])
                    cv.paint(light, WINDOW)
                    cv.add(glow_of(light, 6 * h / 1080), WINDOW, 0.55)
                elif i == 2:
                    cv.paint(round_trees(cv, r, 8, h * 0.06, h * 0.11), cols[i])
            if i < len(specs) - 1:
                fog(cv, float(np.mean(r)) + h * 0.03, h * 0.035, fog_strength * (1 - near_t * 0.6), fog_col)
        if setting == "meadow":
            def grass(d: ImageDraw.ImageDraw):
                for _ in range(int(900 * w / 1920)):
                    x = rng.uniform(0, w)
                    ln = rng.uniform(0.02, 0.08) * h
                    lean = rng.normal(0, 0.25) * ln
                    d.polygon([((x - 2) * SS, h * SS), ((x + 2) * SS, h * SS), ((x + lean) * SS, (h * 0.985 - ln) * SS)], fill=255)
            cv.paint(cv.shapes(grass), land)
            if time_of_day == "night" and weather == "clear":
                fireflies(cv, h * 0.65, 28)

    if weather == "rain":
        rain(cv)
    elif weather == "snow":
        snow(cv)
    elif mist:
        fog(cv, h * 0.82, h * 0.12, 0.25, fog_col)
    return finish(cv)


# ---------------------------------------------------------------------------
# text: title card and thumbnail
# ---------------------------------------------------------------------------
FONT_CANDIDATES = {
    "regular": ["C:/Windows/Fonts/georgia.ttf", "C:/Windows/Fonts/times.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf"],
    "bold": ["C:/Windows/Fonts/georgiab.ttf", "C:/Windows/Fonts/timesbd.ttf",
             "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf"],
    "italic": ["C:/Windows/Fonts/georgiai.ttf", "C:/Windows/Fonts/timesi.ttf",
               "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf"],
}


def load_font(kind: str, size: int, override: str = "") -> ImageFont.FreeTypeFont:
    for path in ([override] if override else []) + FONT_CANDIDATES[kind]:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def _text_block(img: Image.Image, lines: list[tuple[str, ImageFont.FreeTypeFont, tuple, int]],
                center: tuple[float, float], gap: int, shadow: float = 0.75, spacing: dict | None = None) -> None:
    """Draws centred lines with a soft dark halo behind them for legibility."""
    mask = Image.new("L", img.size, 0)
    d = ImageDraw.Draw(mask)
    sizes = [d.textbbox((0, 0), t, font=f) for t, f, _, _ in lines]
    heights = [b[3] - b[1] for b in sizes]
    total = sum(heights) + gap * (len(lines) - 1)
    y = center[1] - total / 2
    placed = []
    for (text, font, color, track), box, hgt in zip(lines, sizes, heights):
        width = box[2] - box[0] + track * max(0, len(text) - 1)
        x = center[0] - width / 2
        placed.append((text, font, color, track, x, y - box[1]))
        y += hgt + gap
    for text, font, color, track, x, y in placed:
        _draw_tracked(d, (x, y), text, font, 255, track)
    halo = mask.filter(ImageFilter.GaussianBlur(max(6, img.size[1] // 90)))
    dark = Image.new("RGB", img.size, (0, 0, 0))
    img.paste(dark, mask=halo.point(lambda v: int(v * shadow)))
    for text, font, color, track, x, y in placed:
        layer = Image.new("L", img.size, 0)
        _draw_tracked(ImageDraw.Draw(layer), (x, y), text, font, 255, track)
        img.paste(Image.new("RGB", img.size, color), mask=layer)


def _draw_tracked(d: ImageDraw.ImageDraw, xy, text, font, fill, track: int) -> None:
    if not track:
        d.text(xy, text, font=font, fill=fill)
        return
    x, y = xy
    for ch in text:
        d.text((x, y), ch, font=font, fill=fill)
        x += d.textlength(ch, font=font) + track


def _wrap(text: str, font, max_width: float, max_lines: int) -> list[str] | None:
    probe = ImageDraw.Draw(Image.new("L", (1, 1)))
    for width_chars in range(len(text), 0, -1):
        lines = textwrap.wrap(text, width_chars)
        if len(lines) <= max_lines and all(probe.textlength(l, font=font) <= max_width for l in lines):
            return lines
    return None


def story_name(title: str) -> str:
    return title.split("|")[0].strip() or title.strip()


def render_title_card(base: Image.Image, title: str, channel: str, fonts: dict) -> Image.Image:
    img = base.copy()
    w, h = img.size
    name = story_name(title)
    size = int(h * 0.075)
    while True:
        font = load_font("regular", size, fonts.get("regular", ""))
        lines = _wrap(name, font, w * 0.72, 2)
        if lines or size < h * 0.035:
            break
        size = int(size * 0.92)
    lines = lines or [name]
    small = load_font("italic", int(h * 0.032), fonts.get("regular", ""))
    tag = load_font("regular", int(h * 0.022), fonts.get("regular", ""))
    rows = [(l, font, (250, 244, 232), 0) for l in lines]
    rows.append(("a sleep story", small, (214, 206, 236), 0))
    rows.append((channel.upper(), tag, (190, 186, 210), int(h * 0.006)))
    _text_block(img, rows, (w / 2, h * 0.47), gap=int(h * 0.022), shadow=0.55)
    return img


def render_thumbnail(scene: dict, palette: str, text: str, channel: str, seed: int, fonts: dict,
                     size: tuple[int, int] = (1280, 720)) -> Image.Image:
    w, h = size
    phase = scene.get("moon") if scene.get("moon") not in (None, "none") else "full"
    img = render_scene(scene["setting"], "night", "clear" if scene["weather"] == "rain" else scene["weather"],
                       phase, palette, size, seed, moon_pos=(0.78, 0.24))
    # darken the left side where the text sits
    arr = np.asarray(img, np.float32)
    grad = np.clip(1 - np.linspace(0, 1, w) / 0.75, 0, 1) ** 1.5
    arr *= (1 - 0.45 * grad)[None, :, None]
    img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
    size_px = int(h * 0.2)
    while True:
        font = load_font("bold", size_px, fonts.get("bold", ""))
        lines = _wrap(text.strip(), font, w * 0.56, 3)
        if lines or size_px < h * 0.08:
            break
        size_px = int(size_px * 0.92)
    lines = lines or [text]
    label = load_font("regular", int(h * 0.045), fonts.get("regular", ""))
    rows = [("SLEEP STORY", label, (226, 210, 255), int(h * 0.012))]
    rows += [(l, font, (255, 240, 214), 0) for l in lines]
    block_w = w * 0.56
    _text_block(img, rows, (w * 0.06 + block_w / 2, h * 0.5), gap=int(h * 0.025), shadow=0.8)
    return img


def preview_all(out_dir: Path, size=(960, 540)) -> list[Path]:
    """Renders one image per setting - handy to check the look."""
    out_dir.mkdir(parents=True, exist_ok=True)
    combos = [
        ("mountains", "night", "clear", "full", "indigo"), ("hills", "twilight", "clear", "crescent", "rose"),
        ("forest", "night", "mist", "half", "teal"), ("lake", "night", "clear", "full", "indigo"),
        ("sea", "night", "clear", "full", "slate"), ("village", "night", "snow", "crescent", "violet"),
        ("snowfield", "night", "snow", "full", "indigo"), ("meadow", "night", "clear", "crescent", "amber"),
        ("village", "night", "rain", "none", "slate"), ("mountains", "dawn", "clear", "none", "amber"),
    ]
    paths = []
    for i, (st, tod, wt, mn, pal) in enumerate(combos):
        p = out_dir / f"{i:02d}_{st}_{tod}_{wt}_{pal}.jpg"
        render_scene(st, tod, wt, mn, pal, size, seed=100 + i).save(p, quality=90)
        paths.append(p)
    return paths
