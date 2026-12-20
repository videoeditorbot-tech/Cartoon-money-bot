"""أزياء الشخصيات حسب سيناريو القصة (غنى، سجن، شغل...).

الأولوية:
1) صورة جاهزة بإيدك:  characters/<الشخصية>/outfits/<الزي>/<نفس اسم الملف>.png  (مثلاً outfits/prison/neutral.png)
2) لو مفيش: تلوين تلقائي لهدوم الشخصية الأصلية (الراس واليدين والجلد والحواف وخط الأرض ما بيتغيروش).
"""
import logging
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

HEAD = 0.27      # أعلى نسبة من الارتفاع = الراس (ما بيتلونش)
HIP_LINE = 0.75  # الخصر الافتراضي (لو التحليل فشل): فوقه جسم/دراعات، تحته رجلين (كان 0.60 وبيقطع الهودي من النص)
FEET = 0.06      # آخر نسبة = الجزمة (ما بتتلونش)
MAX_H = 512      # أقصى ارتفاع لصورة الزي المتولّد تلقائياً
SKIN_TOL = 70    # أقصى فرق لوني (مجموع R+G+B) عن لون جلد الشخصية عشان يتحسب جلد
HEAD_TOL = 54    # نفس الفكرة لألوان الراس (شعر/لحية/حجاب) اللي نازلة تحت الدقن
AN_H = 200       # ارتفاع الصورة المصغّرة اللي بنحلل عليها الشخصية
log = logging.getLogger(__name__)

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
# اللي ما بيلبسوش أزياء: حيوانات، عربيات، روبوتات (الروبوت كان بياخد كرافتة وبدلة!)
NO_OUTFIT = ("car_", "bird_", "cat_", "dog_", "bear_", "panda", "pig_", "rabbit_", "frog_", "robot_")


def can_wear(name: str) -> bool:
    return not str(name).startswith(NO_OUTFIT)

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


def _near(rgb: Image.Image, ref: tuple, tol: int) -> Image.Image:
    """قناع للبكسلات اللي لونها قريب من ref (فرق R+G+B أقل من tol). أدق من تقدير الجلد بالـ hue (كان بيعتبر البرتقالي والبني والأحمر جلد)."""
    d = ImageChops.difference(rgb, Image.new("RGB", rgb.size, tuple(int(c) for c in ref)))
    r, g, b = d.split()
    return ImageChops.add(ImageChops.add(r, g), b).point(lambda p: 255 if p < tol else 0)


def _top_colors(rgb: Image.Image, alpha: Image.Image, box: tuple, skip=None, min_share: float = 0.0,
                q: int = 16, limit: int = 4) -> list[tuple[tuple, float]]:
    """أكتر ألوان تكرارًا في مستطيل (مجمّعة في سلات)، بترجّع [(لون متوسط، نسبته)]."""
    box = (max(0, box[0]), max(0, box[1]), min(rgb.width, box[2]), min(rgb.height, box[3]))
    if box[2] <= box[0] or box[3] <= box[1]:
        return []
    px, al = list(rgb.crop(box).getdata()), list(alpha.crop(box).getdata())
    bins: dict = {}
    total = 0
    for (r, g, b), a in zip(px, al):
        if a < 200:
            continue
        total += 1
        if skip and skip(r, g, b):
            continue
        k = (r // q, g // q, b // q)
        s = bins.setdefault(k, [0, 0, 0, 0])
        s[0] += 1
        s[1] += r
        s[2] += g
        s[3] += b
    out = []
    for n, sr, sg, sb in sorted(bins.values(), reverse=True)[:limit]:
        if total and n / total >= min_share:
            out.append(((sr // n, sg // n, sb // n), n / total))
    return out


def _l1(a: tuple, b: tuple) -> int:
    return abs(a[0] - b[0]) + abs(a[1] - b[1]) + abs(a[2] - b[2])


def _default_params() -> dict:
    return {"skin": (240, 200, 160), "head": [], "chin": HEAD, "hip": HIP_LINE, "tie": None, "head_depth": HEAD,
            "hand_r": (0.8, 0.66), "hand_l": (0.2, 0.66), "mouth": (0.5, 0.25), "ear_r": (0.62, 0.18), "head_top": 0.02, "unit": 0.95}


@lru_cache(maxsize=64)
def _analyze_path(path_str: str) -> dict:
    """بيحلل صورة الشخصية (neutral.png) مرة واحدة ويرجّع: لون الجلد، ألوان الراس (شعر/لحية/حجاب)،
    صف الدقن، وخط الخصر الحقيقي (من تغيّر لون الهدوم). بنستخدم نفس القيم لكل تعابير/خطوات المشي عشان الزي ما يهتزّش بين الفريمات."""
    try:
        return _analyze(Image.open(path_str).convert("RGBA"))
    except Exception as e:  # noqa: BLE001
        log.warning("outfits: تعذّر تحليل %s: %s", path_str, e)
        return _default_params()


def _analyze(img: Image.Image) -> dict:
    if img.height > AN_H:
        img = img.resize((max(1, round(img.width * AN_H / img.height)), AN_H), Image.Resampling.NEAREST)
    rgb, alpha = img.convert("RGB"), img.getchannel("A")
    bbox = alpha.point(lambda p: 255 if p > 128 else 0).getbbox()
    if not bbox:
        return _default_params()
    x0, y0, x1, y1 = bbox
    bw, bh = x1 - x0, y1 - y0
    cx = (x0 + x1) // 2
    P = _default_params()

    # 1) لون الجلد: أكتر لون "شبه جلد" (درجات بيج/بني/وردي فاتحة) في منتصف الوش. الشعر الأشقر/البنفسجي بيتتجاهل.
    def _skinlike(r, g, b):
        mx, mn = max(r, g, b), min(r, g, b)
        if mx < 90 or not (r >= g >= b):
            return False
        return 0.12 <= (mx - mn) / mx <= 0.70

    wx = max(2, int(bw * 0.12))
    sk = _top_colors(rgb, alpha, (cx - wx, y0 + int(bh * 0.06), cx + wx, y0 + int(bh * 0.45)),
                     skip=lambda r, g, b: not _skinlike(r, g, b), limit=4)
    if sk:
        # شعر بني ممكن يعدّي كـ"شبه جلد": نختار الأفتح من الألوان الكبيرة (الجلد دايمًا أفتح من الشعر البني)
        big = [c for c, sh in sk if sh >= 0.3 * sk[0][1]]
        P["skin"] = max(big, key=lambda c: max(c))
    skin = _near(rgb, P["skin"], SKIN_TOL)

    # 2) الدقن = آخر صف من أول كتلة جلد عريضة (الوش). رقبة الهودي (رقعة جلد صغيرة تحت الطوق) ما بتتحسبش.
    ya, yb = y0, y0 + int(bh * 0.60)
    widths = list(skin.crop((0, ya, rgb.width, yb)).resize((1, max(1, yb - ya)), Image.BOX).getdata())
    mx = max(widths) if widths else 0
    gap_max, last, gap, seen = max(3, int(bh * 0.08)), None, 0, False
    for i, v in enumerate(widths):
        if mx > 0 and v >= mx * 0.4:
            seen, last, gap = True, i, 0
        elif seen:
            gap += 1
            if gap > gap_max:
                break
    if last is not None:
        P["chin"] = (ya + last - y0) / bh

    # 3) ألوان الراس (شعر طويل، لحية، حجاب...) غير الجلد، عشان ما يتلوّنوش لو نزلوا تحت الدقن
    chin_row = y0 + int(bh * P["chin"])
    heads = [c for c, _ in _top_colors(rgb, alpha, (x0, y0, x1, chin_row + 1), min_share=0.04, q=24, limit=4)
             if _l1(c, P["skin"]) >= SKIN_TOL]
    # لون الهدوم الأصلي (منتصف الجذع): لو لون شعر/حجاب قريب منه جدًا (شعر أشقر + هودي برتقالي) نشيله من القايمة، وإلا الهدوم كلها كانت هتتحسب شعر
    cl = _top_colors(rgb, alpha, (cx - max(2, int(bw * 0.15)), y0 + int(bh * 0.40), cx + max(2, int(bw * 0.15)), y0 + int(bh * 0.52)),
                     skip=lambda r, g, b: (r + g + b) < 105 or _l1((r, g, b), P["skin"]) < SKIN_TOL, limit=1)
    P["head"] = [c for c in heads if not cl or _l1(c, cl[0][0]) >= 60]

    # أقصى نزول للشعر الطويل/الحجاب/اللحية تحت الدقن (بعده أي لون شبهه هو هدوم مش شعر، زي جيب هودي بنفس لون الشعر)
    P["head_depth"] = P["chin"]
    if P["head"]:
        hm = Image.new("L", rgb.size, 0)
        for c in P["head"]:
            hm = ImageChops.lighter(hm, _near(rgb, c, HEAD_TOL))
        cnt = list(hm.resize((1, rgb.height), Image.BOX).getdata())  # متوسط عرض الصف (0..255) اللي لونه من ألوان الراس
        gap, last = 0, chin_row
        for y in range(chin_row, min(rgb.height, y1)):
            if cnt[y] >= 255 * 0.08:  # 8% من عرض الصف على الأقل (الشعر/الحجاب مساحة عريضة، أما خط الرسم الرفيع فلأ)
                gap, last = 0, y
            else:
                gap += 1
                if gap > max(3, int(bh * 0.03)):
                    break
        P["head_depth"] = max(P["chin"], (last - y0) / bh)

    # 4) خط الخصر: آخر تغيّر لوني قوي في منتصف الجسم (بين الجزء العلوي والبنطلون)
    bx0, bx1 = cx - max(3, int(bw * 0.18)), cx + max(3, int(bw * 0.18))
    r_lo, r_hi = y0 + int(bh * 0.50), y0 + int(bh * 0.85)
    px, al = rgb.load(), alpha.load()
    prof: dict[int, tuple | None] = {}
    for y in range(r_lo - 4, r_hi + 4):
        s = n = 0
        sr = sg = sb = 0
        for x in range(max(0, bx0), min(rgb.width, bx1)):
            r, g, b = px[x, y]
            if al[x, y] < 200 or (r + g + b) < 105:
                continue
            c = (r, g, b)
            if _l1(c, P["skin"]) < SKIN_TOL or any(_l1(c, h) < HEAD_TOL for h in P["head"]):
                continue
            sr, sg, sb, n = sr + r, sg + g, sb + b, n + 1
        prof[y] = (sr // n, sg // n, sb // n) if n >= 4 else None
    best = None
    for y in range(r_lo, r_hi):
        up = [prof[k] for k in range(y - 4, y) if prof.get(k)]
        dn = [prof[k] for k in range(y, y + 4) if prof.get(k)]
        if not up or not dn:
            continue
        m = lambda L: tuple(sum(c[i] for c in L) // len(L) for i in range(3))  # noqa: E731
        if _l1(m(up), m(dn)) > 60:
            best = y
    if best is not None:
        P["hip"] = (best - y0) / bh

    # 5) كرافتة حمرا أصلية في الشخصية؟ (عشان نمسحها لما نلبس زي تاني بدل ما تفضل تظهر تحت الجديدة)
    tie = _top_colors(rgb, alpha, (cx - max(2, int(bw * 0.06)), chin_row + 1, cx + max(2, int(bw * 0.06)), y0 + int(bh * P["hip"])),
                      skip=lambda r, g, b: not (r > 150 and g < 90 and b < 110), limit=1)
    P["tie"] = tie[0][0] if tie and tie[0][1] > 0.25 else None

    # 6) هندسة للأغراض (تليفون/أكل...): مكان الإيدين والبق والودن وأعلى الراس، كنسب من الصورة كلها (نفس النسب لكل الفريمات)
    Wf, Hf = float(rgb.width), float(rgb.height)
    gy0, gy1 = chin_row + int(bh * 0.06), y0 + int(bh * P["hip"])
    sp = skin.load()
    for side, name in ((1, "hand_r"), (-1, "hand_l")):
        pts = [(x, y) for y in range(gy0, min(rgb.height, gy1 + int(bh * 0.08)))
               for x in (range(cx + 1, x1 + 1) if side == 1 else range(x0, cx))
               if x < rgb.width and sp[x, y]]
        if pts:
            low = max(y for _, y in pts)
            sel = [(x, y) for x, y in pts if y >= low - int(bh * 0.05)]
            P[name] = (sum(x for x, _ in sel) / len(sel) / Wf, sum(y for _, y in sel) / len(sel) / Hf)
        else:
            P[name] = ((cx + side * bw * 0.42) / Wf, (y0 + bh * 0.66) / Hf)
    face_w = (mx / 255.0 * rgb.width) if mx else bw * 0.4
    P["mouth"] = (cx / Wf, (y0 + bh * P["chin"] * 0.84) / Hf)
    P["ear_r"] = ((cx + face_w / 2) / Wf, (y0 + bh * P["chin"] * 0.55) / Hf)
    P["head_top"] = y0 / Hf
    P["unit"] = bh / Hf  # ارتفاع الشخصية كنسبة من الصورة (مقياس حجم الأغراض)
    return P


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


def apply_outfit(img: Image.Image, outfit: str, params: dict | None = None) -> Image.Image:
    spec = OUTFITS.get(outfit)
    if not spec:
        return img
    img = img.convert("RGBA")
    alpha = img.getchannel("A")
    bbox = alpha.getbbox()
    if not bbox:
        return img
    params = params or _analyze(img)
    x0, y0, x1, y1 = bbox
    bw, bh = x1 - x0, y1 - y0
    W, H = img.size
    hip, bot = y0 + int(bh * params["hip"]), y1 - int(bh * FEET)
    solid = alpha.point(lambda p: 255 if p > 128 else 0)
    rgb = img.convert("RGB")

    # الجلد (ما يتلمسش) بقرب اللون من جلد الشخصية نفسها + توسيع بسيط عشان ما يفضلش هالة حوالين الإيدين
    skin = _near(rgb, params["skin"], SKIN_TOL).filter(ImageFilter.MaxFilter(3))

    # بداية الهدوم = تحت الدقن الفعلية (الراس الكبيرة كانت بتخلي الكرافتة تطلع على الفم)
    top = y0 + int(bh * params["chin"]) + max(1, int(bh * 0.01))
    top = max(y0 + int(bh * 0.12), min(top, hip - 4))

    up = Image.new("L", (W, H), 0)
    ImageDraw.Draw(up).rectangle([x0, top, x1, hip - 1], fill=255)
    lo = Image.new("L", (W, H), 0)
    ImageDraw.Draw(lo).rectangle([x0, hip, x1, bot], fill=255)

    # حافة الشخصية (خط الرسم الخارجي)
    k = 2 * max(1, bh // 220) + 1
    edge = ImageChops.subtract(solid, solid.filter(ImageFilter.MinFilter(k)))
    paint = ImageChops.subtract(solid, ImageChops.lighter(skin, edge))

    # الشعر الطويل/اللحية/الحجاب النازلين تحت الدقن + خطوط الرسم الغامقة بالجزء العلوي: يفضلوا زي ما هم
    keep = Image.new("L", (W, H), 0)
    for c in params["head"]:
        keep = ImageChops.lighter(keep, _near(rgb, c, HEAD_TOL))
    depth = Image.new("L", (W, H), 0)
    ImageDraw.Draw(depth).rectangle([x0, top, x1, max(top, min(hip - 1, y0 + int(bh * params.get("head_depth", 1.0)) + 2))], fill=255)
    paint = ImageChops.subtract(paint, ImageChops.multiply(keep, depth))
    m_up, m_lo = ImageChops.multiply(paint, up), ImageChops.multiply(paint, lo)

    # تظليل الأصل يتحافظ عليه (التفاصيل والخطوط الداخلية والإضاءة)
    L = img.convert("L")
    if params.get("tie"):  # الكرافتة الأصلية تتسطّح لنفس درجة الجاكيت عشان ما تفضلش ظاهرة كشبح تحت الزي الجديد
        L = Image.composite(Image.new("L", (W, H), _median(L, m_up)), L, ImageChops.multiply(_near(rgb, params["tie"], 80), up))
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
    out = Image.composite(col, rgb, ImageChops.lighter(m_up, m_lo)).convert("RGBA")
    out.putalpha(alpha)

    if spec.get("accent"):
        layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ub = ImageChops.multiply(solid, up).getbbox() or (x0, top, x1, hip)
        # الرجلين بس (نص البنطلون السفلي): عشان الرقعة ما تقعش على طرف الجاكيت/الهودي
        leg_rows = Image.new("L", (W, H), 0)
        ImageDraw.Draw(leg_rows).rectangle([x0, hip + (bot - hip) // 2, x1, bot], fill=255)
        lb = ImageChops.multiply(solid, leg_rows).getbbox() or (x0, hip, x1, bot)
        _draw_accent(spec["accent"], ImageDraw.Draw(layer), ub[0], ub[2], top, hip, bh, lb[0], lb[2], bot)
        layer.putalpha(ImageChops.multiply(layer.getchannel("A"), ImageChops.subtract(solid, skin)))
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
                neutral = p.parent / "neutral.png"  # نفس التحليل لكل فريمات الشخصية (تعابير/مشي) عشان الزي ما يهتزّش
                params = _analyze_path(str(neutral)) if neutral.exists() else None
                return apply_outfit(img, outfit, params)
            except Exception:  # noqa: BLE001
                log.exception("outfits: فشل تلوين %s بزي %s، هيتعرض الزي الأصلي", path_str, outfit)
    return Image.open(p).convert("RGBA")



def char_geometry(path_str: str) -> dict:
    """هندسة الشخصية (إيدين/بق/ودن...) من neutral.png بتاعها، بتستخدمها engine/props.py لتركيب الأغراض."""
    p = Path(path_str)
    neutral = p.parent / "neutral.png" if p.name != "neutral.png" else p
    return _analyze_path(str(neutral)) if neutral.exists() else _default_params()
