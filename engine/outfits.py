"""أزياء الشخصيات حسب سيناريو القصة (غنى، سجن، شغل...).

الأولوية:
1) صورة جاهزة بإيدك:  characters/<الشخصية>/outfits/<الزي>/<نفس اسم الملف>.png  (مثلاً outfits/prison/neutral.png)
2) لو مفيش: تلوين تلقائي لهدوم الشخصية الأصلية (الراس واليدين والجلد والحواف وخط الأرض ما بيتغيروش).
"""
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

HEAD = 0.27      # أعلى نسبة من الارتفاع = الراس (ما بيتلونش)
HIP_LINE = 0.60  # الخصر: فوقه جسم/دراعات، تحته رجلين
FEET = 0.06      # آخر نسبة = الجزمة (ما بتتلونش)
MAX_H = 512      # أقصى ارتفاع لصورة الزي المتولّد تلقائياً

# الأزياء المتاحة (الاسم → وصف عربي للـ AI + مواصفات التلوين)
OUTFITS: dict[str, dict] = {
    "prison": {"hint": "زي السجن المخطط أبيض وأسود (بعد القبض عليه/الحبس/السجن)", "mode": "stripes",
               "light": (238, 238, 240), "dark": (28, 28, 34)},
    "rich": {"hint": "بدلة سودا فخمة بكرافتة دهبية (لما الشخصية تبقى غنية/ثرية/مليونير)",
             "upper": (20, 20, 32), "lower": (20, 20, 32), "accent": "gold_tie"},
    "office": {"hint": "بدلة رسمية رمادية بكرافتة حمرا (شغل مكتبي، مدير، موظف، اجتماع رسمي)",
               "upper": (74, 84, 106), "lower": (52, 58, 76), "accent": "red_tie"},
    "worker": {"hint": "ملابس عامل بسترة برتقالية عاكسة (مصنع، بناء، شغل يدوي)",
               "upper": (240, 122, 24), "lower": (44, 62, 112), "accent": "vest_bands"},
    "doctor": {"hint": "زي طبي أبيض وأزرق (مستشفى، دكتور، ممرض، معمل)",
               "upper": (244, 246, 250), "lower": (66, 148, 176)},
    "chef": {"hint": "زي شيف أبيض بأزرار (مطبخ، مطعم)",
             "upper": (246, 246, 246), "lower": (58, 58, 70), "accent": "buttons"},
    "poor": {"hint": "ملابس قديمة مرقّعة (فقر، إفلاس، تشرد، ضيق حال)",
             "upper": (122, 106, 90), "lower": (84, 80, 76), "accent": "patches"},
    "sport": {"hint": "ترنج رياضي أحمر (رياضة، سباق، تمرين)",
              "upper": (206, 34, 44), "lower": (30, 30, 42)},
}
OUTFIT_NAMES = ["default"] + list(OUTFITS)
OUTFIT_HINTS = {"default": "الزي الأصلي للشخصية (الأصل، وأغلب المشاهد)"} | {k: v["hint"] for k, v in OUTFITS.items()}

_GOLD, _GOLD_D = (214, 175, 55, 255), (132, 98, 16, 255)
_RED, _RED_D = (192, 32, 44, 255), (110, 14, 22, 255)


def _median(L: Image.Image, mask: Image.Image) -> int:
    hist = L.histogram(mask)
    total = sum(hist)
    if total < 20:
        return 128
    acc = 0
    for i, c in enumerate(hist):
        acc += c
        if acc >= total / 2:
            return max(30, i)
    return 128


def _shade(L: Image.Image, med: int) -> tuple[Image.Image, Image.Image]:
    lo = L.point(lambda p: int(255 * min(1.0, max(0.3, p / med))))
    hl = L.point(lambda p: int(120 * max(0.0, min(0.5, p / med - 1.0))))
    return lo, hl


def _chin_row(skin: Image.Image, x0: int, x1: int, y0: int, bh: int) -> int | None:
    """آخر صف جلد (الدقن) في منتصف الراس، عشان الهدوم والكرافتة يبدأوا تحت الوش مهما كان حجم الراس."""
    bw = x1 - x0
    ya, yb = y0, y0 + int(bh * 0.5)
    if bw < 8 or yb - ya < 8:
        return None
    strip = skin.crop((x0 + int(bw * 0.3), ya, x1 - int(bw * 0.3), yb))
    h = strip.height
    rows = list(strip.resize((1, h), Image.BOX).getdata())
    gap_max, last, gap, seen = max(2, int(bh * 0.03)), None, 0, False
    for i, v in enumerate(rows):
        if v > 13:  # >5% من عرض الشريط جلد
            seen, last, gap = True, i, 0
        elif seen:
            gap += 1
            if gap > gap_max:
                break
    return None if last is None else ya + last


def _draw_accent(name: str, d: ImageDraw.ImageDraw, ux0: int, ux1: int, top: int, hip: int, bh: int,
                 lx0: int, lx1: int, bot: int) -> None:
    cx, uw, uh = (ux0 + ux1) // 2, max(1, ux1 - ux0), max(1, hip - top)
    if name in ("gold_tie", "red_tie"):
        fill, line = (_GOLD, _GOLD_D) if name == "gold_tie" else (_RED, _RED_D)
        tw = max(3, int(uw * 0.05))
        ny = top + int(uh * 0.03) + int(tw * 0.6)
        d.polygon([(cx - tw, ny), (cx + tw, ny), (cx + int(tw * 1.5), ny + int(uh * 0.62)),
                   (cx, ny + int(uh * 0.78)), (cx - int(tw * 1.5), ny + int(uh * 0.62))], fill=fill, outline=line)
        d.ellipse([cx - tw, ny - int(tw * 0.6), cx + tw, ny + int(tw * 1.3)], fill=fill, outline=line)
    elif name == "vest_bands":
        th = max(2, int(bh * 0.022))
        for f in (0.38, 0.68):
            y = top + int(uh * f)
            d.rectangle([ux0 + int(uw * 0.2), y, ux1 - int(uw * 0.2), y + th], fill=(232, 234, 240, 255))
    elif name == "buttons":
        r = max(2, int(bh * 0.013))
        for f in (0.28, 0.52, 0.76):
            y = top + int(uh * f)
            d.ellipse([cx - r, y - r, cx + r, y + r], fill=(40, 40, 48, 255))
    elif name == "patches":
        ps = max(4, int(bh * 0.05))
        x, y = cx - int(uw * 0.18), top + int(uh * 0.45)
        d.rectangle([x, y, x + ps, y + ps], fill=(158, 126, 74, 255), outline=(92, 70, 40, 255))
        x2, y2 = lx0 + int((lx1 - lx0) * 0.2), hip + int((bot - hip) * 0.4)
        d.rectangle([x2, y2, x2 + ps, y2 + ps], fill=(102, 112, 134, 255), outline=(60, 68, 88, 255))


def apply_outfit(img: Image.Image, outfit: str) -> Image.Image:
    spec = OUTFITS.get(outfit)
    if not spec:
        return img
    img = img.convert("RGBA")
    alpha = img.getchannel("A")
    bbox = alpha.getbbox()
    if not bbox:
        return img
    x0, y0, x1, y1 = bbox
    bw, bh = x1 - x0, y1 - y0
    W, H = img.size
    hip, bot = y0 + int(bh * HIP_LINE), y1 - int(bh * FEET)
    solid = alpha.point(lambda p: 255 if p > 128 else 0)

    # لون الجلد (ما يتلمسش)
    h, s, v = img.convert("RGB").convert("HSV").split()
    skin = ImageChops.multiply(
        ImageChops.multiply(h.point(lambda p: 255 if (p <= 38 or p >= 246) else 0),
                            s.point(lambda p: 255 if 35 <= p <= 205 else 0)),
        v.point(lambda p: 255 if p >= 70 else 0))

    # بداية الهدوم = تحت الدقن الفعلية (الراس الكبيرة في الكرتون كانت بتخلي الكرافتة تطلع على الفم)
    top = y0 + int(bh * HEAD)
    chin = _chin_row(skin, x0, x1, y0, bh)
    if chin is not None:
        top = min(max(top, chin + max(1, int(bh * 0.01))), y0 + int(bh * 0.45), hip - 4)

    up = Image.new("L", (W, H), 0)
    ImageDraw.Draw(up).rectangle([x0, top, x1, hip - 1], fill=255)
    lo = Image.new("L", (W, H), 0)
    ImageDraw.Draw(lo).rectangle([x0, hip, x1, bot], fill=255)

    # حافة الشخصية (خط الرسم الخارجي)
    k = 2 * max(1, bh // 220) + 1
    edge = ImageChops.subtract(solid, solid.filter(ImageFilter.MinFilter(k)))
    paint = ImageChops.subtract(solid, ImageChops.lighter(skin, edge))
    m_up, m_lo = ImageChops.multiply(paint, up), ImageChops.multiply(paint, lo)

    # تظليل الأصل يتحافظ عليه (التفاصيل والخطوط الداخلية والإضاءة)
    L = img.convert("L")
    lo_u, hl_u = _shade(L, _median(L, m_up))
    lo_l, hl_l = _shade(L, _median(L, m_lo))
    sl, hl = Image.composite(lo_u, lo_l, up), Image.composite(hl_u, hl_l, up)

    if spec.get("mode") == "stripes":
        pal = Image.new("RGB", (W, H), spec["dark"])
        d = ImageDraw.Draw(pal)
        period, y, i = max(3, int(bh * 0.045)), top, 0
        while y < bot:
            if i % 2 == 0:
                d.rectangle([0, y, W, y + period - 1], fill=spec["light"])
            y += period
            i += 1
    else:
        pal = Image.new("RGB", (W, H), spec["lower"])
        ImageDraw.Draw(pal).rectangle([0, top, W, hip - 1], fill=spec["upper"])
    col = ImageChops.multiply(pal, Image.merge("RGB", (sl, sl, sl)))
    col = ImageChops.add(col, Image.merge("RGB", (hl, hl, hl)))
    out = Image.composite(col, img.convert("RGB"), ImageChops.lighter(m_up, m_lo)).convert("RGBA")
    out.putalpha(alpha)

    if spec.get("accent"):
        layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ub = ImageChops.multiply(solid, up).getbbox() or (x0, top, x1, hip)
        lb = ImageChops.multiply(solid, lo).getbbox() or (x0, hip, x1, bot)
        _draw_accent(spec["accent"], ImageDraw.Draw(layer), ub[0], ub[2], top, hip, bh, lb[0], lb[2], bot)
        layer.putalpha(ImageChops.multiply(layer.getchannel("A"), solid))
        out.alpha_composite(layer)
    return out


@lru_cache(maxsize=4)  # صغير عن قصد: الصور كاملة الحجم تقيلة، والـ renderer بيحتفظ بالنسخ المصغّرة
def load_outfit_image(path_str: str, outfit: str = "") -> Image.Image:
    """بيرجّع صورة الشخصية بالزي المطلوب (للقراءة فقط: ما تعدّلش عليها)."""
    p = Path(path_str)
    if outfit and outfit != "default":
        custom = p.parent / "outfits" / outfit / p.name
        if custom.exists():
            return Image.open(custom).convert("RGBA")
        if outfit in OUTFITS:
            try:
                img = Image.open(p).convert("RGBA")
                if img.height > MAX_H:  # أكبر شخصية على الشاشة ≈ 374px، فمفيش لزوم نلوّن صورة أكبر (توفير رام)
                    img = img.resize((max(1, round(img.width * MAX_H / img.height)), MAX_H), Image.Resampling.LANCZOS)
                return apply_outfit(img, outfit)
            except Exception:  # noqa: BLE001
                pass
    return Image.open(p).convert("RGBA")
