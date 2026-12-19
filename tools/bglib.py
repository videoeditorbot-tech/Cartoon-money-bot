"""
أدوات رسم مشتركة للخلفيات (1600x900، ستايل مسطّح ناعم زي الخلفيات الموجودة).
الشخصيات بتقف على y ≈ 790 (0.88 من الارتفاع) فالأرض لازم تبدأ حوالي 650-720.
"""
import math
import random

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

W, H = 1600, 900
SS = 2
INK = (40, 40, 58)


def rgb(c):
    return tuple(int(v) for v in c[:3])


def mix(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def dk(c, k=0.78):
    return tuple(int(v * k) for v in c[:3])


def lt(c, k=0.3):
    return tuple(int(v + (255 - v) * k) for v in c[:3])


class BG:
    def __init__(self, base=(255, 255, 255)):
        self.im = Image.new("RGBA", (W * SS, H * SS), base + (255,))
        self.d = ImageDraw.Draw(self.im)

    # --- أساسيات
    def s(self, v):
        return v * SS

    def box(self, b):
        return [b[0] * SS, b[1] * SS, b[2] * SS, b[3] * SS]

    def pts(self, p):
        return [(x * SS, y * SS) for x, y in p]

    def rect(self, b, fill, ol=None, w=0):
        self.d.rectangle(self.box(b), fill=fill + (255,) if len(fill) == 3 else fill,
                         outline=ol, width=w * SS)

    def rr(self, b, r, fill, ol=None, w=0):
        self.d.rounded_rectangle(self.box(b), radius=r * SS, fill=fill + (255,) if len(fill) == 3 else fill,
                                 outline=ol, width=w * SS)

    def ell(self, b, fill, ol=None, w=0):
        self.d.ellipse(self.box(b), fill=fill + (255,) if len(fill) == 3 else fill, outline=ol, width=w * SS)

    def poly(self, p, fill, ol=None, w=0):
        self.d.polygon(self.pts(p), fill=fill + (255,) if len(fill) == 3 else fill)
        if ol:
            self.d.line(self.pts(p + [p[0]]), fill=ol, width=w * SS, joint="curve")

    def line(self, p, fill, w=2):
        self.d.line(self.pts(p), fill=fill + (255,) if len(fill) == 3 else fill, width=int(w * SS), joint="curve")

    def circle(self, x, y, r, fill, ol=None, w=0):
        self.ell((x - r, y - r, x + r, y + r), fill, ol, w)

    def arc(self, b, a0, a1, fill, w=3):
        self.d.arc(self.box(b), a0, a1, fill=fill + (255,), width=w * SS)

    # --- تدرّج
    def grad(self, b, top, bot, horizontal=False):
        x0, y0, x1, y1 = [int(v * SS) for v in b]
        w, h = x1 - x0, y1 - y0
        if w <= 0 or h <= 0:
            return
        t = np.linspace(0, 1, w if horizontal else h)[:, None] if not horizontal else np.linspace(0, 1, w)[None, :]
        arr = np.zeros((h, w, 3), dtype=np.float32)
        for i in range(3):
            v = top[i] + (bot[i] - top[i]) * t
            arr[:, :, i] = np.broadcast_to(v, (h, w))
        self.im.paste(Image.fromarray(arr.astype(np.uint8), "RGB"), (x0, y0))
        self.d = ImageDraw.Draw(self.im)

    def radial(self, cx, cy, r, color, alpha=120, blur=0):
        """وهج دائري ناعم."""
        layer = Image.new("RGBA", self.im.size, (0, 0, 0, 0))
        ld = ImageDraw.Draw(layer)
        steps = 24
        for i in range(steps):
            k = i / steps
            rr_ = r * (1 - k)
            a = int(alpha * (k ** 1.6) / steps * 3.2)
            ld.ellipse([(cx - rr_) * SS, (cy - rr_) * SS, (cx + rr_) * SS, (cy + rr_) * SS], fill=color + (min(255, a),))
        self.im.alpha_composite(layer)
        self.d = ImageDraw.Draw(self.im)

    def overlay(self, fn, alpha_mult=1.0):
        """fn(draw, S) يرسم على طبقة شفافة وتتدمج."""
        layer = Image.new("RGBA", self.im.size, (0, 0, 0, 0))
        fn(ImageDraw.Draw(layer), SS)
        self.im.alpha_composite(layer)
        self.d = ImageDraw.Draw(self.im)

    def vignette(self, strength=70):
        layer = Image.new("L", (W // 4, H // 4), 0)
        ld = ImageDraw.Draw(layer)
        ld.ellipse([-W // 16, -H // 16, W // 4 + W // 16, H // 4 + H // 16], fill=255)
        layer = layer.filter(ImageFilter.GaussianBlur(30)).resize(self.im.size)
        dark = Image.new("RGBA", self.im.size, (0, 0, 0, strength))
        inv = Image.eval(layer, lambda v: 255 - v)
        dark.putalpha(Image.eval(inv, lambda v: int(v * strength / 255)))
        self.im.alpha_composite(dark)
        self.d = ImageDraw.Draw(self.im)

    def save(self, path):
        out = self.im.convert("RGB").resize((W, H), Image.Resampling.LANCZOS)
        out.save(path, "PNG", optimize=True)


# ============================================================ عناصر جاهزة
def sky(c, top=(120, 190, 245), bot=(210, 236, 252), h=700):
    c.grad((0, 0, W, h), top, bot)


def sun(c, x=1300, y=140, r=62, col=(255, 228, 120)):
    c.radial(x, y, r * 2.6, col, 110)
    c.circle(x, y, r, col)


def moon(c, x=1330, y=130, r=58):
    c.radial(x, y, r * 2.4, (170, 190, 255), 110)
    c.circle(x, y, r, (244, 244, 226))
    for (dx, dy, rr_) in ((-14, -10, 10), (16, 12, 8), (6, -22, 6)):
        c.circle(x + dx, y + dy, rr_, (222, 222, 204))


def stars(c, n=90, seed=1, ymax=520):
    rnd = random.Random(seed)
    for _ in range(n):
        x, y = rnd.randint(0, W), rnd.randint(0, ymax)
        r = rnd.choice([1, 1, 2, 2, 3])
        c.circle(x, y, r, (255, 255, 235))


def cloud(c, x, y, s=1.0, col=(255, 255, 255)):
    for dx, dy, r in ((0, 0, 34), (36, -14, 42), (82, 0, 36), (44, 14, 38), (-8, 14, 26), (100, 14, 26)):
        c.circle(x + dx * s, y + dy * s, r * s, col)
    c.rr((x - 30 * s, y + 8 * s, x + 118 * s, y + 46 * s), 20 * s, col)


def ground(c, y, col, col2=None, h=None):
    c.rect((0, y, W, H), col)
    if col2:
        c.rect((0, y + (h or 60), W, H), col2)


def tree(c, x, y, s=1.0, leaf=(70, 160, 90), trunk=(120, 80, 50)):
    c.rect((x - 12 * s, y - 120 * s, x + 12 * s, y), trunk)
    c.circle(x, y - 170 * s, 70 * s, leaf)
    c.circle(x - 46 * s, y - 130 * s, 50 * s, dk(leaf, 0.92))
    c.circle(x + 46 * s, y - 132 * s, 52 * s, lt(leaf, 0.08))


def pine(c, x, y, s=1.0, leaf=(40, 120, 80)):
    c.rect((x - 8 * s, y - 40 * s, x + 8 * s, y), (110, 76, 50))
    for i in range(4):
        w = (84 - i * 16) * s
        yy = y - 40 * s - i * 50 * s
        c.poly([(x - w, yy), (x + w, yy), (x, yy - 90 * s)], dk(leaf, 1 - i * 0.04))


def palm(c, x, y, s=1.0, lean=18):
    pts = []
    for i in range(7):
        t = i / 6
        pts.append((x + lean * s * t * t * 3, y - 260 * s * t))
    c.line(pts, (130, 90, 55), 18 * s)
    tx, ty = pts[-1]
    for ang in (-160, -130, -100, -70, -40, -15, 160):
        a = math.radians(ang)
        ex, ey = tx + math.cos(a) * 120 * s, ty + math.sin(a) * 70 * s + 40 * s
        c.poly([(tx, ty), ((tx + ex) / 2, (ty + ey) / 2 - 36 * s), (ex, ey), ((tx + ex) / 2, (ty + ey) / 2 - 6 * s)], (58, 150, 84))
    c.circle(tx - 6 * s, ty + 10 * s, 10 * s, (110, 70, 40))
    c.circle(tx + 10 * s, ty + 12 * s, 10 * s, (110, 70, 40))


def bush(c, x, y, s=1.0, col=(70, 150, 80)):
    c.circle(x, y - 26 * s, 30 * s, col)
    c.circle(x - 30 * s, y - 16 * s, 24 * s, dk(col, 0.9))
    c.circle(x + 30 * s, y - 16 * s, 24 * s, lt(col, 0.08))


def mountain(c, x, y, w, h, col, snow=False):
    c.poly([(x - w / 2, y), (x, y - h), (x + w / 2, y)], col)
    if snow:
        c.poly([(x - w * 0.11, y - h * 0.78), (x, y - h), (x + w * 0.11, y - h * 0.78),
                (x + w * 0.04, y - h * 0.7), (x - w * 0.02, y - h * 0.76), (x - w * 0.06, y - h * 0.7)], (245, 248, 252))


def windows_grid(c, x, y, w, h, rows, cols, lit=None, seed=0, glass=(160, 210, 240), lit_col=(255, 226, 120),
                 pad=0.2):
    rnd = random.Random(seed)
    cw, ch_ = w / cols, h / rows
    for r in range(rows):
        for q in range(cols):
            wx0 = x + q * cw + cw * pad / 2
            wy0 = y + r * ch_ + ch_ * pad / 2
            on = lit is not None and rnd.random() < lit
            c.rect((wx0, wy0, wx0 + cw * (1 - pad), wy0 + ch_ * (1 - pad)), lit_col if on else glass)


def building(c, x, y, w, h, col, rows=6, cols=4, glass=(160, 210, 240), lit=None, seed=0, roof=True):
    c.rect((x, y - h, x + w, y), col)
    if roof:
        c.rect((x - 4, y - h - 10, x + w + 4, y - h), dk(col, 0.82))
    windows_grid(c, x + 12, y - h + 18, w - 24, h - 40, rows, cols, lit, seed, glass)


def road(c, y0, y1=None, col=(72, 76, 88), dash=(250, 214, 80), dashed=True, curb=(180, 184, 190)):
    y1 = y1 or H
    c.rect((0, y0, W, y1), col)
    c.rect((0, y0, W, y0 + 14), curb)
    if dashed:
        ym = (y0 + y1) // 2 + 20
        for x in range(0, W, 170):
            c.rr((x + 20, ym, x + 120, ym + 12), 4, dash)


def sidewalk(c, y0, y1, col=(190, 192, 198), line=(166, 168, 176)):
    c.rect((0, y0, W, y1), col)
    for x in range(0, W, 120):
        c.line([(x, y0), (x - 30, y1)], line, 3)


def floor_tiles(c, y0, col1=(226, 230, 234), col2=(206, 212, 218), tile=100, persp=True):
    c.rect((0, y0, W, H), col1)
    n = 0
    for y in range(int(y0), H, tile // 2):
        for x in range(-tile, W, tile):
            if (x // tile + n) % 2 == 0:
                c.rect((x, y, x + tile, y + tile // 2), col2)
        n += 1


def floor_wood(c, y0, col=(190, 140, 90), line=(160, 112, 70), h=60):
    c.rect((0, y0, W, H), col)
    yy = y0
    i = 0
    while yy < H:
        c.line([(0, yy), (W, yy)], line, 3)
        off = (i % 2) * 120
        for x in range(off, W, 240):
            c.line([(x, yy), (x, yy + h)], line, 2)
        yy += h
        i += 1


def wall_band(c, y0, y1, col, trim=None):
    c.rect((0, y0, W, y1), col)
    if trim:
        c.rect((0, y1 - 18, W, y1), trim)


def window(c, x, y, w, h, sky_top=(150, 205, 245), sky_bot=(220, 240, 252), frame=(250, 250, 252), night=False,
           curtains=None):
    c.rect((x - 10, y - 10, x + w + 10, y + h + 10), frame)
    if night:
        c.grad((x, y, x + w, y + h), (20, 26, 70), (52, 56, 110))
        for i in range(10):
            c.circle(x + 20 + (i * 53) % (w - 30), y + 16 + (i * 37) % (h - 30), 2, (255, 255, 230))
    else:
        c.grad((x, y, x + w, y + h), sky_top, sky_bot)
        cloud(c, x + w * 0.2, y + h * 0.3, 0.5)
    c.rect((x + w / 2 - 4, y, x + w / 2 + 4, y + h), frame)
    c.rect((x, y + h / 2 - 4, x + w, y + h / 2 + 4), frame)
    if curtains:
        c.poly([(x - 30, y - 20), (x + w * 0.22, y - 20), (x + w * 0.12, y + h + 30), (x - 30, y + h + 30)], curtains)
        c.poly([(x + w + 30, y - 20), (x + w * 0.78, y - 20), (x + w * 0.88, y + h + 30), (x + w + 30, y + h + 30)], curtains)
        c.rect((x - 44, y - 30, x + w + 44, y - 18), dk(curtains, 0.7))


def door(c, x, y, w, h, col=(150, 106, 70), knob=(250, 210, 90), glass=None):
    c.rect((x - 8, y - 8, x + w + 8, y + h), dk(col, 0.8))
    c.rect((x, y, x + w, y + h), col)
    if glass:
        c.rect((x + w * 0.2, y + h * 0.1, x + w * 0.8, y + h * 0.5), glass)
    else:
        c.rect((x + w * 0.15, y + h * 0.1, x + w * 0.85, y + h * 0.4), dk(col, 0.9))
        c.rect((x + w * 0.15, y + h * 0.5, x + w * 0.85, y + h * 0.88), dk(col, 0.9))
    c.circle(x + w * 0.85, y + h * 0.55, 6, knob)


def frame_pic(c, x, y, w, h, col=(120, 180, 230), frame=(120, 84, 56)):
    c.rect((x - 8, y - 8, x + w + 8, y + h + 8), frame)
    c.rect((x, y, x + w, y + h), col)
    c.poly([(x, y + h), (x + w * 0.35, y + h * 0.5), (x + w * 0.6, y + h * 0.8), (x + w * 0.8, y + h * 0.6), (x + w, y + h)],
           dk(col, 0.7))


def red_cross(c, x, y, s=1.0, col=(220, 50, 56), bg=(255, 255, 255)):
    c.rr((x - 40 * s, y - 40 * s, x + 40 * s, y + 40 * s), 10 * s, bg)
    c.rect((x - 9 * s, y - 28 * s, x + 9 * s, y + 28 * s), col)
    c.rect((x - 28 * s, y - 9 * s, x + 28 * s, y + 9 * s), col)


def lamp_ceiling(c, x, y, w=220):
    c.rect((x, y, x + w, y + 14), (250, 250, 244))
    c.radial(x + w / 2, y + 14, w * 0.8, (255, 250, 210), 70)


def shelf(c, x, y, w, rows=3, rh=120, wood=(150, 106, 70), items="boxes", seed=0):
    rnd = random.Random(seed)
    palette = [(220, 90, 80), (90, 160, 220), (240, 200, 80), (110, 190, 130), (180, 120, 200), (240, 150, 70)]
    c.rect((x, y, x + w, y + rows * rh + 12), dk(wood, 0.8))
    for r in range(rows):
        yy = y + r * rh
        c.rect((x + 8, yy + 8, x + w - 8, yy + rh), lt(wood, 0.35) if False else dk(wood, 0.62))
        bx = x + 16
        while bx < x + w - 40:
            bw = rnd.randint(30, 60)
            bh = rnd.randint(40, rh - 24) if items == "books" else rnd.randint(36, 76)
            col = rnd.choice(palette)
            c.rect((bx, yy + rh - bh, bx + bw, yy + rh), col)
            if items == "boxes":
                c.rect((bx + 6, yy + rh - bh + 8, bx + bw - 6, yy + rh - bh + 22), lt(col, 0.5))
            bx += bw + rnd.randint(4, 12)
        c.rect((x, yy + rh, x + w, yy + rh + 12), wood)


def counter(c, x, y, w, h=110, top=(210, 170, 120), body=(150, 106, 70)):
    c.rect((x, y, x + w, y + h), body)
    c.rect((x - 12, y - 16, x + w + 12, y + 8), top)
    for i in range(int(w // 140)):
        c.rect((x + 14 + i * 140, y + 22, x + 120 + i * 140, y + h - 14), dk(body, 0.88))


def desk(c, x, y, w=360, col=(190, 140, 90)):
    c.rect((x, y, x + w, y + 22), col)
    c.rect((x + 14, y + 22, x + 40, y + 150), dk(col, 0.8))
    c.rect((x + w - 40, y + 22, x + w - 14, y + 150), dk(col, 0.8))
    c.rect((x + 60, y + 22, x + w - 60, y + 90), dk(col, 0.9))


def monitor(c, x, y, w=110, h=78, screen=(110, 190, 240)):
    c.rr((x, y, x + w, y + h), 8, (50, 54, 66))
    c.rect((x + 8, y + 8, x + w - 8, y + h - 8), screen)
    c.rect((x + w / 2 - 6, y + h, x + w / 2 + 6, y + h + 18), (70, 74, 86))
    c.rr((x + w / 2 - 30, y + h + 16, x + w / 2 + 30, y + h + 24), 4, (70, 74, 86))


def chair(c, x, y, col=(90, 100, 130), s=1.0):
    c.rr((x, y - 110 * s, x + 70 * s, y - 30 * s), 10 * s, col)
    c.rr((x - 6 * s, y - 40 * s, x + 76 * s, y - 14 * s), 8 * s, lt(col, 0.1))
    c.rect((x + 8 * s, y - 14 * s, x + 18 * s, y + 40 * s), (60, 62, 72))
    c.rect((x + 52 * s, y - 14 * s, x + 62 * s, y + 40 * s), (60, 62, 72))


def car_side(c, x, y, col=(214, 66, 66), s=1.0):
    """عربية جنب بسيطة (x,y = أسفل الوسط)."""
    c.rr((x - 130 * s, y - 70 * s, x + 130 * s, y - 14 * s), 18 * s, col)
    c.poly([(x - 80 * s, y - 70 * s), (x - 50 * s, y - 112 * s), (x + 56 * s, y - 112 * s), (x + 92 * s, y - 70 * s)], col)
    c.poly([(x - 60 * s, y - 74 * s), (x - 40 * s, y - 104 * s), (x - 4 * s, y - 104 * s), (x - 4 * s, y - 74 * s)], (200, 230, 250))
    c.poly([(x + 4 * s, y - 74 * s), (x + 4 * s, y - 104 * s), (x + 50 * s, y - 104 * s), (x + 76 * s, y - 74 * s)], (200, 230, 250))
    for wx in (-76, 76):
        c.circle(x + wx * s, y - 14 * s, 26 * s, (40, 42, 50))
        c.circle(x + wx * s, y - 14 * s, 12 * s, (190, 194, 204))
    c.rect((x + 118 * s, y - 56 * s, x + 130 * s, y - 40 * s), (255, 232, 130))


def cone(c, x, y, s=1.0):
    c.poly([(x - 22 * s, y), (x + 22 * s, y), (x + 9 * s, y - 62 * s), (x - 9 * s, y - 62 * s)], (250, 120, 40))
    c.poly([(x - 15 * s, y - 24 * s), (x + 15 * s, y - 24 * s), (x + 11 * s, y - 40 * s), (x - 11 * s, y - 40 * s)], (250, 250, 250))
    c.rect((x - 28 * s, y, x + 28 * s, y + 8 * s), (230, 100, 30))


def lantern(c, x, y, col=(250, 190, 60), s=1.0):
    c.line([(x, y - 60 * s), (x, y - 20 * s)], (70, 56, 40), 3)
    c.radial(x, y + 20 * s, 90 * s, (255, 220, 120), 90)
    c.poly([(x - 18 * s, y - 20 * s), (x + 18 * s, y - 20 * s), (x + 24 * s, y + 20 * s), (x, y + 44 * s), (x - 24 * s, y + 20 * s)], col)
    c.line([(x - 10 * s, y - 14 * s), (x - 14 * s, y + 20 * s)], (255, 236, 160), 3)


def plant_pot(c, x, y, s=1.0):
    c.poly([(x - 26 * s, y - 50 * s), (x + 26 * s, y - 50 * s), (x + 18 * s, y), (x - 18 * s, y)], (190, 100, 70))
    for ang in (-50, -20, 10, 40):
        a = math.radians(ang - 90)
        c.poly([(x, y - 50 * s), (x + math.cos(a) * 70 * s - 12 * s, y - 50 * s + math.sin(a) * 90 * s),
                (x + math.cos(a) * 70 * s + 12 * s, y - 50 * s + math.sin(a) * 90 * s)], (70, 160, 90))
