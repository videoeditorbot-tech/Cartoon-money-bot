"""
يصلّح أصلين في story_assets:
1) bg_countdown.png : يعيد رسم الخلفية بدون رقم 05:00 مطبوع (الرقم دلوقتي بيترسم ديناميكياً في renderer.py).
2) bg_attic.png     : يخلّي الصندوق الصغير في العلية يطابق صندوق اللقطة القريبة (قفل بفتحة مفتاح + رموز مضيئة).

الاستخدام:  python tools/fix_assets.py [assets_dir]
بيعمل نسخة احتياطية بامتداد .orig.png مرة واحدة فقط.
"""
import math
import shutil
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

SS = 3  # supersampling للحواف الناعمة


def _backup(p: Path) -> None:
    bak = p.with_suffix(".orig.png")
    if not bak.exists():
        shutil.copy2(p, bak)


def make_countdown_bg(path: Path) -> None:
    W, H = 1600, 900
    cx, cy, R = W // 2, H // 2, 335
    # خلفية: تدرّج دائري أحمر غامق
    bg = Image.new("RGB", (W, H))
    px = bg.load()
    for y in range(H):
        for x in range(W):
            d = math.hypot(x - cx, (y - cy) * 1.1)
            t = min(1.0, d / 780.0)
            k = (1 - t) ** 1.7
            px[x, y] = (int(9 + 66 * k), int(1 + 7 * k), int(5 + 13 * k))
    # الإطار (ساعة): دائرة + علامات 60 ثانية + قوس
    big = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(big)
    c = (cx * SS, cy * SS)
    ring = (235, 72, 84, 255)
    d.ellipse([c[0] - R * SS, c[1] - R * SS, c[0] + R * SS, c[1] + R * SS], outline=ring, width=7 * SS)
    for i in range(60):
        a = math.radians(i * 6 - 90)
        major = i % 5 == 0
        r1, r2 = (R - 46) if major else (R - 28), R - 12
        w = (6 if major else 3) * SS
        d.line([c[0] + r1 * SS * math.cos(a), c[1] + r1 * SS * math.sin(a),
                c[0] + r2 * SS * math.cos(a), c[1] + r2 * SS * math.sin(a)], fill=ring, width=w)
    ra = R + 14  # قوس خارجي فاتح (زخرفة) من 12 ل 8 تقريباً
    d.arc([c[0] - ra * SS, c[1] - ra * SS, c[0] + ra * SS, c[1] + ra * SS], start=-90, end=205,
          fill=(245, 215, 215, 235), width=6 * SS)
    big = big.resize((W, H), Image.Resampling.LANCZOS)
    glow = big.filter(ImageFilter.GaussianBlur(10))
    bg.paste(glow, (0, 0), glow)
    bg.paste(big, (0, 0), big)
    # خطوط مسح خفيفة (CRT)
    sc = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sd = ImageDraw.Draw(sc)
    for y in range(0, H, 4):
        sd.line([(0, y), (W, y)], fill=(0, 0, 0, 38))
    bg.paste(sc, (0, 0), sc)
    bg.save(path, "PNG", optimize=True)


def fix_attic_chest(attic_p: Path, closeup_p: Path) -> None:
    im = Image.open(attic_p).convert("RGB")
    d = ImageDraw.Draw(im, "RGBA")
    # مكان الصندوق في العلية (إحداثيات 1600x900): الغطاء ~ (1170..1450, 470..560)
    # القفل المربع الرمادي الأصلي بيتبدّل بلوحة قفل بفتحة مفتاح
    lock_c = (1310, 590)
    pw, ph = 46, 40
    d.rounded_rectangle([lock_c[0] - pw // 2, lock_c[1] - ph // 2, lock_c[0] + pw // 2, lock_c[1] + ph // 2],
                        radius=6, fill=(118, 124, 134, 255), outline=(60, 64, 72, 255), width=3)
    d.ellipse([lock_c[0] - 6, lock_c[1] - 9, lock_c[0] + 6, lock_c[1] + 3], fill=(18, 18, 22, 255))
    d.polygon([(lock_c[0] - 3, lock_c[1] + 1), (lock_c[0] + 3, lock_c[1] + 1),
               (lock_c[0] + 5, lock_c[1] + 14), (lock_c[0] - 5, lock_c[1] + 14)], fill=(18, 18, 22, 255))
    # رموز مضيئة (نفس شكل اللقطة القريبة) يمين ويسار القفل
    glyph = (70, 235, 170, 230)

    def rune(x, y, s=1.0):
        pts = [(x - 9 * s, y + 10 * s), (x, y - 12 * s), (x + 9 * s, y + 10 * s)]
        d.line(pts, fill=glyph, width=3)
        d.line([(x - 6 * s, y + 3 * s), (x + 6 * s, y + 3 * s)], fill=glyph, width=3)

    for gx in (1232, 1262, 1358, 1388):
        rune(gx, lock_c[1], 0.9)
    im.save(attic_p, "PNG", optimize=True)


if __name__ == "__main__":
    root = Path(sys.argv[1] if len(sys.argv) > 1 else "assets") / "backgrounds"
    for name in ("bg_countdown.png", "bg_attic.png"):
        _backup(root / name)
    make_countdown_bg(root / "bg_countdown.png")
    fix_attic_chest(root / "bg_attic.png", root / "bg_box_closeup.png")
    print("done")
