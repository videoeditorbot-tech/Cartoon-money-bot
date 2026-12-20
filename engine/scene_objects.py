"""أغراض كبيرة ثابتة في المشهد (تلاجة، غسالة أطباق، غسالة، تلفزيون، كنبة، صراف...).

بتتحط على الأرض ورا الشخصيات، وبتتفتح/بتشتغل لما `active` = true (باب التلاجة مفتوح، شاشة التلفزيون شغالة،
لهب على البوتاجاز...). مفيش أصول جديدة: كله بيترسم بالكود. الشكل في المشهد:
    "objects": [{"name": "fridge", "position": "right", "active": true}]
"""
import math
import re
from functools import lru_cache

from PIL import Image, ImageChops, ImageDraw

OUT = (38, 30, 44, 255)
S = 2


def _lw(W, H=None):
    return max(S, int(min(W, H or W) * 0.018))


def _box(d, x0, y0, x1, y1, fill, r=0, lw=None, W=100):
    lw = lw if lw is not None else _lw(W)
    if r:
        d.rounded_rectangle([x0, y0, x1, y1], r, fill=fill, outline=OUT, width=lw)
    else:
        d.rectangle([x0, y0, x1, y1], fill=fill, outline=OUT, width=lw)


# ------------------------------------------------------------------ الرسم: f(d, W, H, active, ph)  ph = 0..1 (حركة)
def _fridge(d, W, H, active, ph):
    lw = _lw(W)
    _box(d, W * 0.04, H * 0.01, W * 0.96, H * 0.99, (226, 230, 238, 255), int(W * 0.06), lw, W)
    if active:  # الباب مفتوح: الداخل منوّر وفيه رفوف وأكل
        _box(d, W * 0.12, H * 0.05, W * 0.88, H * 0.95, (255, 246, 206, 255), int(W * 0.03), lw, W)
        for y in (0.3, 0.5, 0.7):
            d.rectangle([W * 0.12, H * y, W * 0.88, H * y + H * 0.012], fill=(190, 196, 206, 255))
        d.rounded_rectangle([W * 0.2, H * 0.14, W * 0.34, H * 0.3 - 2], int(W * 0.02), fill=(250, 250, 252, 255), outline=OUT, width=S)
        d.ellipse([W * 0.5, H * 0.2, W * 0.64, H * 0.29], fill=(214, 48, 52, 255), outline=OUT, width=S)
        d.rectangle([W * 0.7, H * 0.16, W * 0.82, H * 0.29], fill=(120, 190, 90, 255), outline=OUT, width=S)
        d.ellipse([W * 0.24, H * 0.38, W * 0.5, H * 0.49], fill=(250, 220, 90, 255), outline=OUT, width=S)
        d.rectangle([W * 0.56, H * 0.36, W * 0.8, H * 0.49], fill=(236, 150, 60, 255), outline=OUT, width=S)
        d.rectangle([W * 0.2, H * 0.58, W * 0.7, H * 0.69], fill=(150, 200, 240, 255), outline=OUT, width=S)
        d.polygon([(W * 0.04, H * 0.01), (W * 0.12, H * 0.05), (W * 0.12, H * 0.95), (W * 0.04, H * 0.99)], fill=(206, 212, 222, 255), outline=OUT)
    else:
        d.line([(W * 0.06, H * 0.34), (W * 0.94, H * 0.34)], fill=OUT, width=lw)
        _box(d, W * 0.8, H * 0.1, W * 0.86, H * 0.28, (150, 156, 170, 255), int(W * 0.02), S, W)
        _box(d, W * 0.8, H * 0.42, W * 0.86, H * 0.66, (150, 156, 170, 255), int(W * 0.02), S, W)
        d.rounded_rectangle([W * 0.14, H * 0.08, W * 0.34, H * 0.16], int(W * 0.02), fill=(250, 214, 90, 255), outline=OUT, width=S)  # مغناطيس


def _dishwasher(d, W, H, active, ph):
    lw = _lw(W, H)
    if active:
        _box(d, W * 0.03, H * 0.02, W * 0.97, H * 0.86, (70, 78, 96, 255), int(W * 0.03), lw, W)
        for k in range(3):  # الرفوف والأطباق
            y = H * (0.2 + k * 0.2)
            d.line([(W * 0.08, y + H * 0.1), (W * 0.92, y + H * 0.1)], fill=(190, 196, 208, 255), width=lw)
            for j in range(6):
                x = W * (0.12 + j * 0.13)
                d.ellipse([x, y - H * 0.04, x + W * 0.07, y + H * 0.1], fill=(250, 250, 252, 255), outline=OUT, width=S)
        _box(d, W * 0.03, H * 0.82, W * 0.97, H * 0.99, (214, 218, 228, 255), int(W * 0.03), lw, W)  # الباب النازل
        d.rectangle([W * 0.35, H * 0.87, W * 0.65, H * 0.9], fill=(150, 156, 170, 255))
    else:
        _box(d, W * 0.03, H * 0.02, W * 0.97, H * 0.99, (214, 218, 228, 255), int(W * 0.03), lw, W)
        d.rectangle([W * 0.05, H * 0.04, W * 0.95, H * 0.2], fill=(160, 166, 180, 255), outline=OUT, width=S)
        for k in range(4):
            d.ellipse([W * (0.12 + k * 0.08), H * 0.08, W * (0.12 + k * 0.08 + 0.04), H * 0.08 + W * 0.04], fill=(90, 220, 140, 255) if k == 0 else (60, 66, 80, 255))
        d.rounded_rectangle([W * 0.2, H * 0.3, W * 0.8, H * 0.38], int(H * 0.03), fill=(130, 136, 150, 255), outline=OUT, width=S)
        d.rounded_rectangle([W * 0.14, H * 0.46, W * 0.86, H * 0.92], int(W * 0.03), fill=(196, 202, 214, 255), outline=(120, 126, 140, 255), width=S)


def _washing_machine(d, W, H, active, ph):
    lw = _lw(W, H)
    _box(d, W * 0.04, H * 0.02, W * 0.96, H * 0.99, (244, 246, 250, 255), int(W * 0.05), lw, W)
    d.line([(W * 0.05, H * 0.24), (W * 0.95, H * 0.24)], fill=OUT, width=S)
    for k, x in enumerate((0.14, 0.26)):
        d.ellipse([W * x, H * 0.07, W * (x + 0.08), H * 0.07 + W * 0.08], fill=(150, 156, 170, 255), outline=OUT, width=S)
    d.rounded_rectangle([W * 0.6, H * 0.07, W * 0.86, H * 0.17], int(H * 0.02), fill=(60, 66, 80, 255), outline=OUT, width=S)
    cx, cy, R = W * 0.5, H * 0.62, W * 0.34
    d.ellipse([cx - R, cy - R, cx + R, cy + R], fill=(180, 188, 204, 255), outline=OUT, width=lw)
    d.ellipse([cx - R * 0.82, cy - R * 0.82, cx + R * 0.82, cy + R * 0.82], fill=(130, 200, 240, 255), outline=OUT, width=lw)
    if active:  # هدوم بتلف
        cols = ((230, 70, 80), (250, 210, 70), (90, 160, 230), (255, 255, 255))
        for k, c in enumerate(cols):
            a = ph * math.pi * 2 + k * math.pi / 2
            x, y = cx + math.cos(a) * R * 0.45, cy + math.sin(a) * R * 0.45
            d.ellipse([x - R * 0.25, y - R * 0.25, x + R * 0.25, y + R * 0.25], fill=c + (255,), outline=OUT, width=S)
    else:
        d.arc([cx - R * 0.6, cy - R * 0.6, cx + R * 0.6, cy + R * 0.6], 200, 280, fill=(255, 255, 255, 255), width=lw)


def _stove(d, W, H, active, ph):
    lw = _lw(W, H)
    _box(d, W * 0.04, H * 0.14, W * 0.96, H * 0.99, (200, 204, 214, 255), int(W * 0.03), lw, W)
    _box(d, W * 0.02, H * 0.06, W * 0.98, H * 0.16, (70, 76, 92, 255), int(H * 0.02), lw, W)
    for x in (0.26, 0.74):
        d.ellipse([W * (x - 0.13), H * 0.07, W * (x + 0.13), H * 0.15], fill=(40, 42, 52, 255), outline=(120, 126, 140, 255), width=S)
        if active:
            for k in range(5):
                fx = W * (x - 0.09 + k * 0.045)
                fh = H * (0.05 + 0.025 * math.sin(ph * math.pi * 2 + k))
                d.polygon([(fx - W * 0.016, H * 0.1), (fx + W * 0.016, H * 0.1), (fx, H * 0.1 - fh)], fill=(255, 150, 40, 255))
    for k in range(4):
        d.ellipse([W * (0.2 + k * 0.2), H * 0.2, W * (0.2 + k * 0.2 + 0.07), H * 0.2 + W * 0.07], fill=(60, 66, 80, 255), outline=OUT, width=S)
    d.rounded_rectangle([W * 0.1, H * 0.34, W * 0.9, H * 0.94], int(W * 0.03), fill=(160, 166, 180, 255), outline=OUT, width=lw)
    d.rounded_rectangle([W * 0.2, H * 0.44, W * 0.8, H * 0.8], int(W * 0.02), fill=(255, 190, 80, 255) if active else (40, 42, 54, 255), outline=OUT, width=lw)
    d.rounded_rectangle([W * 0.2, H * 0.37, W * 0.8, H * 0.41], int(H * 0.01), fill=(110, 116, 130, 255))
    if active:  # قدرة على النار
        _box(d, W * 0.12, H * -0.0, W * 0.4, H * 0.07, (150, 156, 170, 255), int(W * 0.02), S, W)


def _microwave(d, W, H, active, ph):
    lw = _lw(W, H)
    _box(d, W * 0.04, H * 0.46, W * 0.96, H * 0.99, (140, 98, 62, 255), int(W * 0.03), lw, W)  # الكاونتر
    d.line([(W * 0.5, H * 0.52), (W * 0.5, H * 0.97)], fill=OUT, width=S)
    for x in (0.44, 0.56):
        d.rectangle([W * x - 2, H * 0.68, W * x + 2, H * 0.78], fill=(230, 200, 120, 255))
    _box(d, W * 0.1, H * 0.12, W * 0.9, H * 0.46, (232, 234, 240, 255), int(W * 0.04), lw, W)
    d.rounded_rectangle([W * 0.16, H * 0.16, W * 0.58, H * 0.42], int(W * 0.02), fill=(255, 226, 130, 255) if active else (50, 56, 72, 255), outline=OUT, width=S)
    if active:
        a = ph * math.pi * 2
        d.ellipse([W * 0.28 + math.cos(a) * W * 0.04, H * 0.24, W * 0.46 + math.cos(a) * W * 0.04, H * 0.36], fill=(250, 250, 250, 255), outline=OUT, width=S)
    for k in range(3):
        d.rectangle([W * 0.66, H * (0.17 + k * 0.08), W * 0.84, H * (0.21 + k * 0.08)], fill=(120, 126, 142, 255))


def _sink(d, W, H, active, ph):
    lw = _lw(W, H)
    _box(d, W * 0.04, H * 0.3, W * 0.96, H * 0.99, (150, 104, 66, 255), int(W * 0.02), lw, W)
    d.line([(W * 0.5, H * 0.36), (W * 0.5, H * 0.96)], fill=OUT, width=S)
    for x in (0.44, 0.56):
        d.rectangle([W * x - 2, H * 0.5, W * x + 2, H * 0.6], fill=(230, 200, 120, 255))
    _box(d, W * 0.0, H * 0.22, W * 1.0, H * 0.32, (222, 226, 234, 255), int(H * 0.03), lw, W)
    d.rounded_rectangle([W * 0.22, H * 0.2, W * 0.78, H * 0.27], int(H * 0.03), fill=(160, 170, 190, 255), outline=OUT, width=S)
    d.line([(W * 0.5, H * 0.22), (W * 0.5, H * 0.04), (W * 0.62, H * 0.04), (W * 0.62, H * 0.1)], fill=(170, 176, 190, 255), width=int(lw * 2.2), joint="curve")
    if active:
        d.rectangle([W * 0.605, H * 0.1, W * 0.635, H * 0.24], fill=(120, 190, 250, 230))
        for k in range(3):
            r = (ph + k / 3) % 1.0
            d.ellipse([W * (0.62 - 0.05 - r * 0.08), H * 0.235, W * (0.62 + 0.05 + r * 0.08), H * 0.265], outline=(255, 255, 255, 230), width=S)


def _tv(d, W, H, active, ph):
    lw = _lw(W, H)
    _box(d, W * 0.1, H * 0.74, W * 0.9, H * 0.99, (140, 98, 62, 255), int(W * 0.02), lw, W)
    _box(d, W * 0.02, H * 0.02, W * 0.98, H * 0.74, (36, 38, 48, 255), int(W * 0.03), lw, W)
    if active:
        cols = ((250, 80, 80), (250, 200, 70), (90, 210, 120), (90, 160, 250), (200, 110, 240))
        x0, x1 = W * 0.06, W * 0.94
        n = 5
        for k in range(n):
            c = cols[(k + int(ph * 5)) % 5]
            d.rectangle([x0 + (x1 - x0) * k / n, H * 0.06, x0 + (x1 - x0) * (k + 1) / n, H * 0.7], fill=c + (255,))
        d.ellipse([W * 0.4, H * 0.24, W * 0.6, H * 0.5], fill=(255, 255, 255, 170))
    else:
        d.rectangle([W * 0.06, H * 0.06, W * 0.94, H * 0.7], fill=(30, 34, 44, 255))
        d.polygon([(W * 0.1, H * 0.1), (W * 0.3, H * 0.1), (W * 0.16, H * 0.34), (W * 0.1, H * 0.34)], fill=(60, 66, 82, 255))


def _sofa(d, W, H, active, ph):
    lw = _lw(W, H)
    c, c2 = (92, 120, 176, 255), (110, 140, 198, 255)
    _box(d, W * 0.06, H * 0.08, W * 0.94, H * 0.66, c, int(H * 0.12), lw, W)
    _box(d, W * 0.0, H * 0.36, W * 0.16, H * 0.86, c2, int(H * 0.1), lw, W)
    _box(d, W * 0.84, H * 0.36, W * 1.0, H * 0.86, c2, int(H * 0.1), lw, W)
    _box(d, W * 0.14, H * 0.46, W * 0.86, H * 0.8, c2, int(H * 0.1), lw, W)
    d.line([(W * 0.5, H * 0.48), (W * 0.5, H * 0.78)], fill=OUT, width=S)
    for x in (0.1, 0.84):
        d.rectangle([W * x, H * 0.86, W * (x + 0.06), H * 0.99], fill=(80, 56, 40, 255))
    _box(d, W * 0.2, H * 0.24, W * 0.32, H * 0.44, (240, 190, 70, 255), int(H * 0.04), S, W)


def _bed(d, W, H, active, ph):
    lw = _lw(W, H)
    _box(d, W * 0.0, H * 0.04, W * 0.08, H * 0.98, (128, 86, 52, 255), int(W * 0.015), lw, W)
    _box(d, W * 0.06, H * 0.42, W * 0.98, H * 0.84, (250, 248, 242, 255), int(H * 0.06), lw, W)
    _box(d, W * 0.34, H * 0.4, W * 0.98, H * 0.86, (92, 150, 210, 255), int(H * 0.06), lw, W)
    d.line([(W * 0.34, H * 0.55), (W * 0.98, H * 0.55)], fill=(220, 236, 250, 255), width=S * 2)
    _box(d, W * 0.1, H * 0.3, W * 0.3, H * 0.5, (255, 255, 255, 255), int(H * 0.08), lw, W)
    d.rectangle([W * 0.08, H * 0.84, W * 0.14, H * 0.99], fill=(98, 66, 40, 255))
    d.rectangle([W * 0.92, H * 0.84, W * 0.98, H * 0.99], fill=(98, 66, 40, 255))


def _bookshelf(d, W, H, active, ph):
    lw = _lw(W, H)
    _box(d, W * 0.04, H * 0.01, W * 0.96, H * 0.99, (150, 104, 66, 255), 0, lw, W)
    cols = [(210, 70, 70), (70, 130, 210), (240, 190, 70), (90, 170, 100), (160, 90, 190), (240, 130, 60)]
    for row in range(4):
        y0, y1 = H * (0.04 + row * 0.235), H * (0.04 + row * 0.235 + 0.2)
        d.rectangle([W * 0.08, y0, W * 0.92, y1], fill=(110, 76, 48, 255))
        x = W * 0.1
        k = row
        while x < W * 0.88:
            bw = W * (0.05 + 0.02 * ((k * 7) % 3))
            bh = (y1 - y0) * (0.7 + 0.08 * ((k * 5) % 4))
            d.rectangle([x, y1 - bh, x + bw, y1], fill=cols[k % 6] + (255,), outline=OUT, width=1)
            x += bw + 2
            k += 1
        d.rectangle([W * 0.06, y1, W * 0.94, y1 + H * 0.02], fill=(128, 86, 52, 255))


def _wardrobe(d, W, H, active, ph):
    lw = _lw(W, H)
    _box(d, W * 0.04, H * 0.01, W * 0.96, H * 0.97, (150, 104, 66, 255), int(W * 0.02), lw, W)
    d.rectangle([W * 0.08, H * 0.97, W * 0.16, H * 0.995], fill=(98, 66, 40, 255))
    d.rectangle([W * 0.84, H * 0.97, W * 0.92, H * 0.995], fill=(98, 66, 40, 255))
    if active:
        d.rectangle([W * 0.1, H * 0.05, W * 0.9, H * 0.93], fill=(60, 44, 40, 255))
        d.line([(W * 0.1, H * 0.14), (W * 0.9, H * 0.14)], fill=(190, 196, 208, 255), width=lw)
        for k, c in enumerate(((220, 80, 90), (90, 150, 220), (250, 210, 80), (110, 190, 120), (240, 140, 70))):
            x = W * (0.16 + k * 0.14)
            d.polygon([(x, H * 0.16), (x + W * 0.1, H * 0.16), (x + W * 0.12, H * 0.62), (x - W * 0.02, H * 0.62)], fill=c + (255,), outline=OUT)
        d.polygon([(W * 0.04, H * 0.01), (W * 0.1, H * 0.05), (W * 0.1, H * 0.93), (W * 0.04, H * 0.97)], fill=(128, 86, 52, 255), outline=OUT)
        d.polygon([(W * 0.96, H * 0.01), (W * 0.9, H * 0.05), (W * 0.9, H * 0.93), (W * 0.96, H * 0.97)], fill=(128, 86, 52, 255), outline=OUT)
    else:
        d.line([(W * 0.5, H * 0.02), (W * 0.5, H * 0.96)], fill=OUT, width=lw)
        for x in (0.44, 0.56):
            d.ellipse([W * x - 3, H * 0.5, W * x + 3, H * 0.5 + 6], fill=(240, 210, 120, 255))
        for x0 in (0.1, 0.56):
            d.rounded_rectangle([W * x0, H * 0.08, W * (x0 + 0.34), H * 0.9], int(W * 0.02), outline=(110, 76, 48, 255), width=S)


def _door(d, W, H, active, ph):
    lw = _lw(W, H)
    _box(d, W * 0.02, H * 0.01, W * 0.98, H * 0.995, (214, 202, 184, 255), 0, lw, W)
    if active:
        d.rectangle([W * 0.1, H * 0.05, W * 0.9, H * 0.995], fill=(40, 36, 52, 255))
        d.polygon([(W * 0.1, H * 0.05), (W * 0.36, H * 0.1), (W * 0.36, H * 0.995), (W * 0.1, H * 0.995)], fill=(150, 104, 66, 255), outline=OUT)
        d.ellipse([W * 0.3, H * 0.55, W * 0.34, H * 0.58], fill=(240, 210, 120, 255))
    else:
        _box(d, W * 0.1, H * 0.05, W * 0.9, H * 0.995, (150, 104, 66, 255), 0, lw, W)
        for y0 in (0.1, 0.55):
            d.rectangle([W * 0.2, H * y0, W * 0.8, H * (y0 + 0.36)], outline=(110, 76, 48, 255), width=S)
        d.ellipse([W * 0.74, H * 0.52, W * 0.8, H * 0.52 + W * 0.06], fill=(240, 210, 120, 255), outline=OUT, width=S)


def _lamp(d, W, H, active, ph):
    lw = _lw(W, H)
    if active:
        d.ellipse([-W * 0.9, H * 0.02, W * 1.9, H * 0.46], fill=(255, 236, 150, 70))
        d.ellipse([-W * 0.4, H * 0.05, W * 1.4, H * 0.34], fill=(255, 236, 150, 90))
    d.rectangle([W * 0.46, H * 0.2, W * 0.54, H * 0.93], fill=(90, 90, 104, 255))
    d.ellipse([W * 0.2, H * 0.92, W * 0.8, H * 0.99], fill=(70, 70, 84, 255), outline=OUT, width=S)
    d.polygon([(W * 0.2, H * 0.2), (W * 0.8, H * 0.2), (W * 0.98, H * 0.02), (W * 0.02, H * 0.02)], fill=(255, 240, 190, 255) if active else (236, 214, 150, 255), outline=OUT)


def _plant(d, W, H, active, ph):
    lw = _lw(W, H)
    for a, l in ((-50, 0.55), (-25, 0.7), (0, 0.8), (25, 0.7), (50, 0.55)):
        r = math.radians(a - 90)
        x1, y1 = W * 0.5 + math.cos(r) * H * l, H * 0.5 + math.sin(r) * H * l
        d.line([(W * 0.5, H * 0.55), (x1, y1)], fill=(60, 130, 70, 255), width=lw * 2)
        d.ellipse([x1 - W * 0.14, y1 - W * 0.14, x1 + W * 0.14, y1 + W * 0.14], fill=(90, 175, 90, 255), outline=OUT, width=S)
    d.polygon([(W * 0.22, H * 0.58), (W * 0.78, H * 0.58), (W * 0.68, H * 0.99), (W * 0.32, H * 0.99)], fill=(196, 104, 70, 255), outline=OUT)
    d.rectangle([W * 0.2, H * 0.56, W * 0.8, H * 0.64], fill=(214, 120, 84, 255), outline=OUT, width=S)


def _trash_can(d, W, H, active, ph):
    lw = _lw(W, H)
    d.polygon([(W * 0.14, H * 0.2), (W * 0.86, H * 0.2), (W * 0.76, H * 0.99), (W * 0.24, H * 0.99)], fill=(130, 140, 156, 255), outline=OUT)
    for x in (0.36, 0.5, 0.64):
        d.line([(W * x, H * 0.3), (W * (0.5 + (x - 0.5) * 0.85), H * 0.9)], fill=(100, 108, 124, 255), width=S)
    if active:
        d.polygon([(W * 0.08, H * 0.05), (W * 0.9, H * 0.0), (W * 0.92, H * 0.1), (W * 0.1, H * 0.16)], fill=(100, 108, 124, 255), outline=OUT)
    else:
        _box(d, W * 0.08, H * 0.1, W * 0.92, H * 0.22, (100, 108, 124, 255), int(H * 0.03), lw, W)


def _atm(d, W, H, active, ph):
    lw = _lw(W, H)
    _box(d, W * 0.06, H * 0.01, W * 0.94, H * 0.99, (70, 90, 150, 255), int(W * 0.05), lw, W)
    d.rounded_rectangle([W * 0.16, H * 0.07, W * 0.84, H * 0.36], int(W * 0.03), fill=(120, 240, 170, 255) if active else (40, 60, 80, 255), outline=OUT, width=lw)
    if active:
        d.rectangle([W * 0.24, H * 0.13, W * 0.76, H * 0.17], fill=(30, 110, 70, 255))
        d.rectangle([W * 0.24, H * 0.21, W * 0.6, H * 0.25], fill=(30, 110, 70, 255))
    for r in range(3):
        for c in range(3):
            d.rounded_rectangle([W * (0.2 + c * 0.1), H * (0.42 + r * 0.055), W * (0.2 + c * 0.1 + 0.07), H * (0.42 + r * 0.055 + 0.04)], 2, fill=(210, 214, 224, 255))
    d.rectangle([W * 0.6, H * 0.43, W * 0.82, H * 0.48], fill=(30, 30, 40, 255))
    d.rectangle([W * 0.18, H * 0.68, W * 0.82, H * 0.78], fill=(30, 30, 40, 255), outline=OUT, width=S)
    if active:
        d.rectangle([W * 0.3, H * (0.7 + 0.1 * ph), W * 0.7, H * (0.76 + 0.1 * ph)], fill=(110, 190, 110, 255), outline=OUT, width=S)


def _vending_machine(d, W, H, active, ph):
    lw = _lw(W, H)
    _box(d, W * 0.04, H * 0.01, W * 0.96, H * 0.99, (214, 52, 60, 255), int(W * 0.04), lw, W)
    d.rectangle([W * 0.1, H * 0.06, W * 0.7, H * 0.78], fill=(255, 246, 210, 255) if active else (150, 170, 190, 255), outline=OUT, width=lw)
    cols = [(240, 190, 60), (90, 170, 230), (110, 200, 110), (230, 90, 120)]
    for r in range(4):
        for c in range(4):
            d.rectangle([W * (0.14 + c * 0.14), H * (0.1 + r * 0.17), W * (0.14 + c * 0.14 + 0.09), H * (0.1 + r * 0.17 + 0.1)], fill=cols[(r + c) % 4] + (255,), outline=OUT, width=1)
    for r in range(3):
        d.rectangle([W * 0.76, H * (0.12 + r * 0.1), W * 0.9, H * (0.12 + r * 0.1 + 0.06)], fill=(230, 234, 242, 255))
    d.rectangle([W * 0.14, H * 0.84, W * 0.8, H * 0.95], fill=(40, 40, 52, 255), outline=OUT, width=S)
    if active:
        d.ellipse([W * 0.3, H * 0.86, W * 0.44, H * 0.94], fill=(214, 48, 52, 255), outline=OUT, width=1)


def _safe(d, W, H, active, ph):
    lw = _lw(W, H)
    _box(d, W * 0.04, H * 0.04, W * 0.96, H * 0.99, (96, 102, 118, 255), int(W * 0.04), lw, W)
    if active:
        d.rectangle([W * 0.14, H * 0.14, W * 0.86, H * 0.9], fill=(36, 38, 48, 255))
        for k in range(3):
            d.rounded_rectangle([W * (0.2 + k * 0.04), H * (0.5 - k * 0.12), W * (0.7 + k * 0.04), H * (0.7 - k * 0.12)], int(H * 0.03), fill=(100, 180, 108, 255), outline=OUT, width=S)
        d.polygon([(W * 0.04, H * 0.04), (W * 0.16, H * 0.14), (W * 0.16, H * 0.9), (W * 0.04, H * 0.99)], fill=(130, 136, 152, 255), outline=OUT)
    else:
        d.rounded_rectangle([W * 0.14, H * 0.14, W * 0.86, H * 0.9], int(W * 0.03), fill=(116, 122, 140, 255), outline=OUT, width=lw)
        d.ellipse([W * 0.34, H * 0.3, W * 0.66, H * 0.3 + W * 0.32], fill=(170, 176, 190, 255), outline=OUT, width=lw)
        d.line([(W * 0.5, H * 0.34), (W * 0.5, H * 0.3 + W * 0.14)], fill=OUT, width=lw)
        d.rectangle([W * 0.74, H * 0.4, W * 0.8, H * 0.6], fill=(214, 220, 232, 255), outline=OUT, width=S)


def _piano(d, W, H, active, ph):
    lw = _lw(W, H)
    _box(d, W * 0.02, H * 0.02, W * 0.98, H * 0.66, (40, 40, 52, 255), int(H * 0.04), lw, W)
    d.rectangle([W * 0.06, H * 0.08, W * 0.94, H * 0.3], fill=(60, 62, 78, 255))
    _box(d, W * 0.0, H * 0.62, W * 1.0, H * 0.78, (250, 250, 250, 255), 0, lw, W)
    n = 18
    for k in range(n):
        x = W * k / n
        d.line([(x, H * 0.62), (x, H * 0.78)], fill=(150, 150, 160, 255), width=1)
        if k % 7 not in (2, 6) and k < n - 1:
            d.rectangle([x + W / n * 0.65, H * 0.62, x + W / n * 1.35, H * 0.72], fill=(30, 30, 38, 255))
    if active:
        k = int(ph * n) % n
        d.rectangle([W * k / n + 1, H * 0.7, W * (k + 1) / n - 1, H * 0.78], fill=(255, 220, 120, 255))
    d.rectangle([W * 0.06, H * 0.78, W * 0.14, H * 0.99], fill=(40, 40, 52, 255))
    d.rectangle([W * 0.86, H * 0.78, W * 0.94, H * 0.99], fill=(40, 40, 52, 255))


def _bench(d, W, H, active, ph):
    lw = _lw(W, H)
    for y in (0.1, 0.32):
        _box(d, W * 0.02, H * y, W * 0.98, H * (y + 0.18), (170, 118, 70, 255), int(H * 0.03), lw, W)
    _box(d, W * 0.0, H * 0.54, W * 1.0, H * 0.7, (190, 136, 84, 255), int(H * 0.03), lw, W)
    for x in (0.08, 0.84):
        d.rectangle([W * x, H * 0.7, W * (x + 0.07), H * 0.99], fill=(70, 74, 88, 255), outline=OUT, width=S)
        d.rectangle([W * x, H * 0.1, W * (x + 0.07), H * 0.54], fill=(70, 74, 88, 255), outline=OUT, width=S)


def _fireplace(d, W, H, active, ph):
    lw = _lw(W, H)
    _box(d, W * 0.02, H * 0.04, W * 0.98, H * 0.99, (176, 96, 76, 255), 0, lw, W)
    for r in range(8):
        for c in range(7):
            ox = (W * 0.07) if r % 2 else 0
            d.rectangle([W * (0.04 + c * 0.14) + ox, H * (0.06 + r * 0.115), W * (0.04 + c * 0.14 + 0.13) + ox, H * (0.06 + r * 0.115 + 0.1)], outline=(130, 66, 54, 255), width=1)
    _box(d, W * 0.0, H * 0.0, W * 1.0, H * 0.1, (120, 86, 60, 255), 0, lw, W)
    d.rectangle([W * 0.22, H * 0.28, W * 0.78, H * 0.95], fill=(30, 24, 30, 255), outline=OUT, width=lw)
    d.rectangle([W * 0.3, H * 0.86, W * 0.7, H * 0.93], fill=(110, 76, 48, 255), outline=OUT, width=S)
    for k in range(5):
        fx = W * (0.32 + k * 0.09)
        fh = H * (0.28 + 0.06 * math.sin(ph * math.pi * 2 + k * 1.3))
        d.polygon([(fx - W * 0.05, H * 0.86), (fx + W * 0.05, H * 0.86), (fx, H * 0.86 - fh)], fill=(255, 140, 40, 255))
        d.polygon([(fx - W * 0.03, H * 0.86), (fx + W * 0.03, H * 0.86), (fx, H * 0.86 - fh * 0.6)], fill=(255, 220, 90, 255))


def _counter(d, W, H, active, ph):
    lw = _lw(W, H)
    _box(d, W * 0.02, H * 0.5, W * 0.98, H * 0.99, (150, 104, 66, 255), int(H * 0.02), lw, W)
    _box(d, W * 0.0, H * 0.42, W * 1.0, H * 0.52, (222, 226, 234, 255), int(H * 0.02), lw, W)
    _box(d, W * 0.52, H * 0.18, W * 0.86, H * 0.42, (214, 218, 228, 255), int(H * 0.03), lw, W)
    d.rectangle([W * 0.56, H * 0.22, W * 0.82, H * 0.32], fill=(120, 240, 170, 255) if active else (50, 70, 80, 255), outline=OUT, width=S)
    for k in range(4):
        d.rectangle([W * (0.58 + k * 0.06), H * 0.35, W * (0.58 + k * 0.06 + 0.04), H * 0.39], fill=(120, 126, 142, 255))
    d.rectangle([W * 0.2, H * 0.28, W * 0.34, H * 0.42], fill=(236, 190, 90, 255), outline=OUT, width=S)


def _gold_ingot(d, x, y, w, h):
    top = h * 0.34
    d.polygon([(x + w * 0.18, y), (x + w, y), (x + w * 0.86, y + top), (x, y + top)], fill=(255, 232, 140, 255), outline=OUT)
    d.polygon([(x + w, y), (x + w, y + h * 0.66), (x + w * 0.86, y + h), (x + w * 0.86, y + top)], fill=(176, 126, 30, 255), outline=OUT)
    d.rectangle([x, y + top, x + w * 0.86, y + h], fill=(240, 188, 52, 255), outline=OUT, width=max(S, int(h * 0.04)))
    d.polygon([(x + w * 0.06, y + top + h * 0.05), (x + w * 0.2, y + top + h * 0.05), (x + w * 0.1, y + h * 0.9), (x + w * 0.0, y + h * 0.9)], fill=(255, 244, 190, 110))


def _star(d, cx, cy, r, col):
    d.polygon([(cx, cy - r), (cx + r * 0.25, cy - r * 0.25), (cx + r, cy), (cx + r * 0.25, cy + r * 0.25), (cx, cy + r),
               (cx - r * 0.25, cy + r * 0.25), (cx - r, cy), (cx - r * 0.25, cy - r * 0.25)], fill=col)


def _gold_pile(d, W, H, active, ph):
    bw, bh = W * 0.3, H * 0.22
    rows = [(3, 0.77), (2, 0.55), (1, 0.33)]
    for n, y in rows:
        x0 = W * 0.5 - n * bw * 0.5 - (n - 1) * W * 0.01
        for k in range(n):
            _gold_ingot(d, x0 + k * (bw + W * 0.01), H * y, bw, bh)
    if active:
        for k, (x, y) in enumerate(((0.2, 0.55), (0.78, 0.45), (0.5, 0.2), (0.34, 0.8), (0.7, 0.8))):
            r = H * (0.03 + 0.05 * abs(math.sin((ph + k * 0.2) * math.pi)))
            _star(d, W * x, H * y, r, (255, 255, 235, 255))


def _cash_pile(d, W, H, active, ph):
    from engine.props import _BILL_COLORS, _font
    cols = [_BILL_COLORS[v][0] for v in (100, 50, 200, 20, 10)]
    for si, (cx, n) in enumerate(((0.24, 3), (0.52, 5), (0.8, 2))):
        bw, bh = W * 0.24, H * 0.13
        for k in range(n):
            y = H * 0.98 - (k + 1) * bh
            c = cols[(si + k) % 5]
            d.rounded_rectangle([W * cx - bw / 2, y, W * cx + bw / 2, y + bh], int(bh * 0.2), fill=c + (255,), outline=OUT, width=S)
            d.rectangle([W * cx - bw * 0.12, y, W * cx + bw * 0.12, y + bh], fill=(250, 244, 226, 255), outline=OUT, width=1)
            d.text((W * cx, y + bh * 0.52), "FS", font=_font(int(bh * 0.42)), fill=(80, 60, 40, 255), anchor="mm")
    if active:
        for k, (x, y) in enumerate(((0.24, 0.4), (0.52, 0.12), (0.8, 0.5), (0.4, 0.3))):
            _star(d, W * x, H * y, H * (0.03 + 0.045 * abs(math.sin((ph + k * 0.25) * math.pi))), (255, 255, 235, 255))


# الاسم: وصف للـ AI، الارتفاع كنسبة من طول الشخصية، عرض/ارتفاع، دالة الرسم، animated=بتتحرك لما تكون active
OBJECTS: dict[str, dict] = {
    "fridge": {"hint": "تلاجة (مطبخ، أكل، فتح التلاجة)", "h": 1.12, "ar": 0.5, "draw": _fridge, "anim": False},
    "dishwasher": {"hint": "غسالة أطباق (مطبخ، غسيل صحون)", "h": 0.64, "ar": 0.95, "draw": _dishwasher, "anim": False},
    "washing_machine": {"hint": "غسالة هدوم (غسيل، مصلحة)", "h": 0.64, "ar": 0.95, "draw": _washing_machine, "anim": True},
    "stove": {"hint": "بوتاجاز/موقد وفرن (طبخ)", "h": 0.66, "ar": 0.95, "draw": _stove, "anim": True},
    "microwave": {"hint": "ميكروويف على كاونتر (تسخين أكل)", "h": 0.66, "ar": 0.9, "draw": _microwave, "anim": True},
    "sink": {"hint": "حوض مطبخ بحنفية (غسيل، مياه)", "h": 0.74, "ar": 1.0, "draw": _sink, "anim": True},
    "tv": {"hint": "تلفزيون على ترابيزة (فرجة، أخبار)", "h": 0.72, "ar": 1.3, "draw": _tv, "anim": True},
    "sofa": {"hint": "كنبة (صالون، راحة)", "h": 0.5, "ar": 2.2, "draw": _sofa, "anim": False},
    "bed": {"hint": "سرير (نوم، أوضة نوم)", "h": 0.5, "ar": 2.1, "draw": _bed, "anim": False},
    "bookshelf": {"hint": "مكتبة كتب (مذاكرة، بحث)", "h": 1.1, "ar": 0.8, "draw": _bookshelf, "anim": False},
    "wardrobe": {"hint": "دولاب هدوم (لبس، تغيير هدوم)", "h": 1.15, "ar": 0.78, "draw": _wardrobe, "anim": False},
    "door": {"hint": "باب (دخول، خروج، خبط)", "h": 1.2, "ar": 0.5, "draw": _door, "anim": False},
    "lamp": {"hint": "أباجورة/لمبة أرضية (إضاءة)", "h": 1.0, "ar": 0.36, "draw": _lamp, "anim": False},
    "plant": {"hint": "نبتة زرع في أصيص (ديكور)", "h": 0.7, "ar": 0.62, "draw": _plant, "anim": False},
    "trash_can": {"hint": "صندوق زبالة", "h": 0.34, "ar": 0.8, "draw": _trash_can, "anim": False},
    "atm": {"hint": "ماكينة صراف آلي ATM (سحب فلوس)", "h": 1.0, "ar": 0.6, "draw": _atm, "anim": True},
    "vending_machine": {"hint": "ماكينة بيع مشروبات وسناكس", "h": 1.1, "ar": 0.7, "draw": _vending_machine, "anim": False},
    "safe": {"hint": "خزنة فلوس (سرقة، سر، ثروة)", "h": 0.46, "ar": 1.0, "draw": _safe, "anim": False},
    "piano": {"hint": "بيانو (موسيقى)", "h": 0.78, "ar": 1.7, "draw": _piano, "anim": True},
    "bench": {"hint": "دكة/مقعد حديقة (جلوس بره)", "h": 0.42, "ar": 2.3, "draw": _bench, "anim": False},
    "fireplace": {"hint": "مدفأة حطب (شتا، دفا)", "h": 0.9, "ar": 1.25, "draw": _fireplace, "anim": True},
    "gold_pile": {"hint": "كومة سبائك دهب (ثروة، كنز، سرقة دهب)", "h": 0.5, "ar": 1.5, "draw": _gold_pile, "anim": True},
    "cash_pile": {"hint": "أكوام فلوس ورق (ملايين، رشوة، ثروة)", "h": 0.5, "ar": 1.45, "draw": _cash_pile, "anim": True},
    "counter": {"hint": "كاونتر بيع بكاشير (محل، دفع)", "h": 0.62, "ar": 1.5, "draw": _counter, "anim": False},
}
OBJECT_NAMES = list(OBJECTS)
OBJECT_HINTS = {k: v["hint"] for k, v in OBJECTS.items()}
OBJECT_POSITIONS = ["left", "center", "right"]
_SLOT = {"left": 0.14, "center": 0.5, "right": 0.86}

# أغراض موجودة أصلاً مرسومة في الخلفية (مفيش لزوم نكرّرها)
BG_HAS = {
    "kitchen": {"fridge", "stove", "sink", "microwave"},
    "living_room": {"sofa", "tv"},
    "bedroom": {"bed", "wardrobe"},
    "library": {"bookshelf"},
}


@lru_cache(maxsize=200)
def object_image(name: str, height: int, active: bool, phase: int) -> Image.Image:
    spec = OBJECTS[name]
    h = max(16, int(height))
    w = max(12, int(h * spec["ar"]))
    big = Image.new("RGBA", (w * S, h * S), (0, 0, 0, 0))
    spec["draw"](ImageDraw.Draw(big, "RGBA"), w * S, h * S, active, phase / 8.0)
    return big.resize((w, h), Image.Resampling.LANCZOS)


def pick_slots(objects: list[dict], char_fracs: list[float]) -> list[float]:
    """مكان كل غرض (نسبة من عرض الشاشة): بيحترم position، ولو شخصية واقفة عليه بياخد أقرب مكان فاضي."""
    taken = list(char_fracs)
    out = []
    for o in objects:
        want = _SLOT.get(o.get("position"), 0.86)
        if all(abs(want - t) >= 0.2 for t in taken):
            pos = want
        else:  # مكانها مشغول بشخصية: أبعد مكان عن الكل
            pos = max(_SLOT.values(), key=lambda x: min([abs(x - t) for t in taken] + [9]))
        out.append(pos)
        taken.append(pos)
    return out


def draw_objects(canvas: Image.Image, objects: list[dict], char_fracs: list[float], floor_y: int, char_h: int, t: float,
                 tint: tuple | None = None) -> None:
    """بيرسم أغراض المشهد على الأرض (تحت خط الشخصيات) قبل الشخصيات."""
    w = canvas.width
    objs = [o for o in objects if o.get("name") in OBJECTS][:2]
    for o, fx in zip(objs, pick_slots(objs, char_fracs)):
        spec = OBJECTS[o["name"]]
        active = bool(o.get("active"))
        phase = int(t * 6) % 8 if (active and spec["anim"]) else 0
        img = object_image(o["name"], char_h * spec["h"], active, phase)
        if tint:  # نفس إضاءة الخلفية اللي على الشخصيات (ليل = أغمق)
            rgb = ImageChops.multiply(img.convert("RGB"), Image.new("RGB", img.size, tint))
            rgb.putalpha(img.getchannel("A"))
            img = rgb
        canvas.paste(img, (int(w * fx - img.width / 2), int(floor_y - img.height)), img)


# ---- استنتاج الأغراض من التعليق لو Gemini نسي
_KW: list[tuple[str, str]] = [
    ("gold_pile", r"سبائك|كومة (?:ال)?(?:دهب|ذهب)|خزنة (?:ال)?(?:دهب|ذهب)"),
    ("cash_pile", r"كومة (?:ال)?فلوس|ملايين|مليون|فلوس كتير|حزم (?:ال)?فلوس"),
    ("dishwasher", r"غسالة (?:ال)?(?:أطباق|اطباق|صحون)|غسالة الصحون"),
    ("washing_machine", r"غسالة|غسّالة"),
    ("fridge", r"ثلاجة|تلاجة|الفريزر"),
    ("stove", r"بوتاجاز|بوتجاز|موقد|البوتاجاز|الفرن"),
    ("microwave", r"ميكروويف|ميكرويف"),
    ("sink", r"الحوض|حوض|مغسلة|الحنفية|حنفية"),
    ("tv", r"تلفزيون|تليفزيون|التلفزيون|التليفزيون|الريسيفر"),
    ("sofa", r"كنبة|الكنبة|أريكة|اريكة"),
    ("bed", r"سرير|السرير"),
    ("wardrobe", r"دولاب|الدولاب|خزانة هدوم|خزانة الملابس"),
    ("bookshelf", r"رف الكتب|مكتبة الكتب|رفوف الكتب"),
    ("door", r"الباب|باب|خبط على"),
    ("atm", r"صراف|ماكينة (?:ال)?فلوس|ATM"),
    ("vending_machine", r"ماكينة (?:ال)?مشروبات|ماكينة بيع|ماكينة السناكس"),
    ("safe", r"خزنة|الخزنة"),
    ("piano", r"بيانو"),
    ("fireplace", r"مدفأة|المدفأة|مدفاة"),
    ("counter", r"كاشير|الكاشير|كاونتر|الكاونتر"),
    ("lamp", r"أباجورة|اباجورة|لمبة"),
    ("bench", r"دكة|دكّة|مقعد الحديقة"),
    ("trash_can", r"صندوق الزبالة|سلة المهملات|الزبالة"),
    ("plant", r"نبتة|الزرع|أصيص"),
]
_ACTIVE_RX = re.compile(r"فتح|يفتح|بيفتح|فتحت|شغّل|شغل|يشغل|بيشغل|يستخدم|بيستخدم|بيسحب|يسحب|بيطبخ|يطبخ|يغسل|بيغسل|بيتفرج|يتفرج|بيعزف|يعزف|دخل")


def infer_object(text: str) -> tuple[str, bool]:
    for name, rx in _KW:
        if re.search(rx, text or ""):
            return name, bool(_ACTIVE_RX.search(text or ""))
    return "none", False
