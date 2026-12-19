"""
يولّد صور المشي (walk_1/walk_2) والجري (run_1/run_2) لأي شخصية من صورة neutral.png بتاعتها
(بيقسم الجسم عند الورك ويحرّك الرجلين ويميّل/يرفع الجسم)، بنفس تنسيق شخصية hero.

الاستخدام (من فولدر البوت):
    python -m engine.walk_frames                     # كل الشخصيات اللي ناقصها مشي/جري
    python -m engine.walk_frames doctor mother       # شخصيات محددة
    python -m engine.walk_frames --force hero        # يعيد التوليد حتى لو الملفات موجودة
    python -m engine.walk_frames --assets /path/to/assets

والبوت نفسه بيستدعيها تلقائياً: أي شخصية فيها neutral.png ومفيهاش مشي/جري بتتولّد لها الصور أول مرة تمشي فيها.

الملفات اللي بتتعمل: assets/characters/<name>/walk_1.png walk_2.png run_1.png run_2.png
(الملفات الموجودة بتتسيب زي ما هي إلا مع --force).
"""
import argparse
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter


def _alpha_bbox(img: Image.Image):
    return img.getchannel("A").getbbox()


def _hip_line(img: Image.Image, bbox) -> int:
    """يلاقي مستوى الورك: أول صف (من الرجلين لفوق) عرضه يبقى أعرض بوضوح من عرض الرجلين."""
    a = img.getchannel("A").point(lambda v: 255 if v > 40 else 0)
    x0, y0, x1, y1 = bbox
    h = y1 - y0
    widths = []
    for y in range(y0, y1):
        row = a.crop((x0, y, x1, y + 1)).getbbox()
        widths.append((row[2] - row[0]) if row else 0)
    ref_rows = widths[int(h * 0.80):int(h * 0.92)] or widths[-10:]
    ref = sorted(ref_rows)[len(ref_rows) // 2] or 1
    for rel in range(int(h * 0.80), int(h * 0.50), -1):
        if widths[rel] > ref * 1.28:
            return y0 + min(h - 1, rel + 4)
    return y0 + int(h * 0.74)


def _rotate_part(part: Image.Image, angle: float, pivot: tuple[float, float]) -> tuple[Image.Image, tuple[int, int]]:
    """يدوّر part حوالين pivot ويرجّع (الصورة المدوّرة، إزاحة اللصق بحيث pivot يفضل في مكانه)."""
    w, h = part.size
    pad = int(max(w, h) * 0.6)
    canvas = Image.new("RGBA", (w + pad * 2, h + pad * 2), (0, 0, 0, 0))
    canvas.alpha_composite(part, (pad, pad))
    rot = canvas.rotate(angle, resample=Image.Resampling.BICUBIC, center=(pivot[0] + pad, pivot[1] + pad))
    return rot, (-pad, -pad)


def _speed_lines(size, bbox, count=4) -> Image.Image:
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    x0, y0, x1, y1 = bbox
    h = y1 - y0
    for i in range(count):
        y = y0 + int(h * (0.18 + 0.2 * i))
        ln = int((x1 - x0) * (0.22 + 0.06 * (i % 2)))
        xs = x0 - 6 - 14 * (i % 2)
        d.line([(xs - ln, y), (xs, y)], fill=(255, 255, 255, 190), width=5)
    return layer.filter(ImageFilter.GaussianBlur(0.6))


def make_pose(src: Image.Image, *, l_ang: float, r_ang: float, lean: float, bob: int, speed_lines: bool = False,
              legs_src: Image.Image | None = None, hip: int | None = None) -> Image.Image:
    """
    l_ang / r_ang: زاوية كل رجل (درجات): السالب للشمال = بتفتح لبرّه، الموجب لليمين = بتفتح لبرّه.
    lean: ميلان الجسم الأعلى (درجات). bob: رفع الجسم لفوق (بكسل).
    legs_src: صورة نجيب منها الرجلين (neutral) بينما src هو الجسم الأعلى (ممكن walk_N بحركة دراعين).
    hip: مستوى الورك لو معروف (بيتحسب من legs_src/neutral عشان يفضل ثابت بين الأوضاع).
    """
    src = src.convert("RGBA")
    legs_img = (legs_src or src).convert("RGBA")
    W, H = src.size
    bbox = _alpha_bbox(legs_img)
    if not bbox:
        return src
    x0, y0, x1, y1 = bbox
    if hip is None:
        hip = _hip_line(legs_img, bbox)
    cx = (x0 + x1) // 2

    upper = src.crop((0, 0, W, hip))
    legs = legs_img.crop((0, hip, W, H))
    left = legs.copy(); left.paste((0, 0, 0, 0), (cx, 0, W, legs.height))
    right = legs.copy(); right.paste((0, 0, 0, 0), (0, 0, cx, legs.height))
    left_c = (x0 + (cx - x0) / 2, 0)           # نقطة الورك للرجل الشمال (فوق الجزء)
    right_c = (cx + (x1 - cx) / 2, 0)

    out = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    # رقعة "المنطقة بين الرجلين": بلون البنطلون عشان ما يظهرش فراغ لما الرجلين يتفتحوا
    probe_x, probe_y = int(left_c[0]), min(H - 1, hip + max(8, (y1 - hip) // 5))
    pant = legs_img.getpixel((probe_x, probe_y))
    if pant[3] > 200:
        pw = int((x1 - x0) * 0.2)
        d = ImageDraw.Draw(out)
        d.polygon([(cx - pw, hip - 3 - bob), (cx + pw, hip - 3 - bob), (cx, hip + int(pw * 1.25) - bob)], fill=pant)
        ink = min((legs_img.getpixel((px, probe_y)) for px in range(x0, x1) if legs_img.getpixel((px, probe_y))[3] > 200),
                  key=lambda c: sum(c[:3]), default=(30, 30, 40, 255))
        d.line([(cx - pw, hip - 3 - bob), (cx, hip + int(pw * 1.25) - bob), (cx + pw, hip - 3 - bob)], fill=ink, width=5)
    # الرجلين: يتدوّروا حوالين الورك، والرجل اللي طالعة لقدّام بتتشال شوية
    for part, piv, ang in ((left, left_c, l_ang), (right, right_c, r_ang)):
        rot, off = _rotate_part(part, ang, piv)
        lift = int(abs(math.sin(math.radians(ang))) * 14)  # الرجل اللي بتتفتح أكتر بتترفع (خطوة)
        out.alpha_composite(rot, (off[0], hip + off[1] - lift - bob))
    # الجسم الأعلى: ميلان حوالين الورك + رفع
    rot_u, off_u = _rotate_part(upper, lean, (cx, hip))
    out.alpha_composite(rot_u, (off_u[0], off_u[1] - bob))
    if speed_lines:
        out = Image.alpha_composite(_speed_lines((W, H), bbox), out)
    # قصّ زيادات خارج الإطار
    return out.crop((0, 0, W, H))


def build_for(char_dir: Path, force: bool = False) -> list[str]:
    base = char_dir / "neutral.png"
    if not base.exists():
        return []
    src = Image.open(base).convert("RGBA")
    # لو فيه walk_1/2 يدوية نستخدمها كجسم أعلى للجري (حركة دراعين أحسن)، والرجلين دايماً من neutral
    w1, w2 = char_dir / "walk_1.png", char_dir / "walk_2.png"
    hip = _hip_line(src, _alpha_bbox(src) or (0, 0, *src.size))
    made: list[str] = []
    up1 = Image.open(w1).convert("RGBA") if w1.exists() else src
    up2 = Image.open(w2).convert("RGBA") if w2.exists() else src
    recipes = {
        "walk_1": (src, dict(l_ang=-11, r_ang=3, lean=1.5, bob=0)),
        "walk_2": (src, dict(l_ang=-3, r_ang=11, lean=-1.5, bob=0)),
        "run_1": (up1, dict(l_ang=-30, r_ang=8, lean=6, bob=14, speed_lines=True)),
        "run_2": (up2, dict(l_ang=-8, r_ang=30, lean=-6, bob=2, speed_lines=True)),
    }
    for name, (img, kw) in recipes.items():
        dst = char_dir / f"{name}.png"
        if dst.exists() and not force:
            continue
        make_pose(img, legs_src=src, hip=hip, **kw).save(dst, "PNG", optimize=True)
        made.append(name)
    return made


from functools import lru_cache


@lru_cache(maxsize=128)
def ensure_motion_frames(folder: str) -> tuple:
    """يولّد walk/run الناقصين لشخصية واحدة مرة واحدة (cache). مش بيلمس الملفات الموجودة. آمن لو فشل."""
    try:
        return tuple(build_for(Path(folder)))
    except Exception:  # noqa: BLE001
        return ()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("names", nargs="*", help="أسماء الشخصيات (فاضي = الكل)")
    ap.add_argument("--assets", default="assets")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    root = Path(a.assets) / "characters"
    dirs = [root / n for n in a.names] if a.names else sorted(p for p in root.iterdir() if p.is_dir())
    for d in dirs:
        made = build_for(d, a.force)
        print(f"{d.name}: " + (", ".join(made) if made else "مفيش جديد (موجود أو من غير neutral.png)"))


if __name__ == "__main__":
    main()
