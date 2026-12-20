import math
import os
import subprocess
import tempfile
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

try:
    from engine.walk_frames import ensure_motion_frames
except Exception:  # noqa: BLE001
    def ensure_motion_frames(folder: str) -> tuple:  # type: ignore
        return ()

# دعم النص العربي (اختياري لكن مهم جداً للكابشن): pip install arabic-reshaper python-bidi
try:
    import arabic_reshaper
    from bidi.algorithm import get_display

    _HAS_ARABIC = True
except Exception:  # noqa: BLE001
    _HAS_ARABIC = False

from engine import outfits, props, scene_objects, seating

BG_MARGIN = 1.25  # الخلفية أكبر من الإطار بـ 25% لحركة الـ Parallax


class RenderCancelled(Exception):
    """يُرفع عند طلب إيقاف الإنتاج أثناء رسم مشهد."""


# ---------------------------------------------------------------- audio
def get_audio_duration(audio_path: str, fallback: float = 5.0) -> float:
    """معرفة مدة ملف الصوت بالثواني عبر ffprobe."""
    try:
        cmd = [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            audio_path,
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, check=True)
        return max(float(res.stdout.strip()), 1.0)
    except Exception:  # noqa: BLE001
        return max(fallback, 1.0)


# ---------------------------------------------------------------- caches
@lru_cache(maxsize=4)
def _load_background(path_str: str, res_w: int, res_h: int) -> Image.Image:
    """الخلفية تتحمّل وتتحجّم مرة واحدة فقط (RGB بدون ألفا = أسرع)."""
    p = Path(path_str)
    if p.exists():
        img = Image.open(p).convert("RGB")
    else:
        img = Image.new("RGB", (res_w, res_h), (40, 44, 52))
    return img.resize((int(res_w * BG_MARGIN), int(res_h * BG_MARGIN)), Image.Resampling.BILINEAR)


@lru_cache(maxsize=64)
def _load_sprite(path_str: str, target_h: int, outfit: str = "") -> Image.Image:
    img = outfits.load_outfit_image(path_str, outfit)
    aspect = img.width / max(1, img.height)
    return img.resize((max(1, int(target_h * aspect)), target_h), Image.Resampling.BILINEAR)


@lru_cache(maxsize=64)
def _sit_sprite(path_str: str, target_h: int, outfit: str = "") -> Image.Image:
    base = seating.make_sit_sprite(path_str, outfit)
    aspect = base.width / max(1, base.height)
    return base.resize((max(1, int(target_h * aspect)), target_h), Image.Resampling.BILINEAR)


@lru_cache(maxsize=64)
def _placeholder_sprite(char_name: str, emotion: str, action: str, target_h: int) -> Image.Image:
    box = Image.new("RGBA", (220, 340), (70, 130, 220, 255))
    draw = ImageDraw.Draw(box)
    draw.rectangle([10, 10, 210, 330], outline=(255, 255, 255, 255), width=4)
    draw.text((25, 140), f"{char_name}\n{emotion}\n{action}", fill=(255, 255, 255, 255))
    aspect = box.width / box.height
    return box.resize((max(1, int(target_h * aspect)), target_h), Image.Resampling.BILINEAR)


@lru_cache(maxsize=64)
def _face_on_neutral(folder_str: str, emotion: str, target_h: int, outfit: str = "") -> Image.Image:
    """
    إصلاح "الدراع الزيادة": صور التعبيرات (thinking/shock/happy/talk...) فيها دراع مرفوع مرسوم جوّاها،
    ولما الشخصية تمسك غرض (لوح/تليفون...) الكود بيرسم دراع جديد فوقها فبيبان 3 إيدين.
    الحل: جسم الشخصية من neutral.png (دراعها نازل) + الوش بتاع التعبير بس.
    الوش بيتحدد من بشرة الوش المتصلة بالبق (مش من شكل الراس كله) عشان الشعر الطويل/الدراع المرفوع ما يتسحبوش معاه.
    """
    folder = Path(folder_str)
    neutral = outfits.load_outfit_image(str(folder / "neutral.png"), outfit)
    emo = outfits.load_outfit_image(str(folder / f"{emotion}.png"), outfit)
    if emo.size != neutral.size:
        emo = emo.resize(neutral.size, Image.Resampling.BILINEAR)
    geom = outfits.char_geometry(str(folder / "neutral.png"))
    W, H = neutral.size

    sc = 300 / H if H > 300 else 1.0          # التحليل على نسخة صغيرة (أسرع)، وبعدين الماسك يكبر
    sw, sh = max(1, int(W * sc)), max(1, int(H * sc))
    small = emo.resize((sw, sh), Image.Resampling.BILINEAR)
    skin = tuple(int(c) for c in geom["skin"][:3])
    diff = ImageChops.difference(small.convert("RGB"), Image.new("RGB", (sw, sh), skin))
    r, g, b = diff.split()
    dist = ImageChops.add(ImageChops.add(r, g), b)
    skin_m = ImageChops.multiply(dist.point(lambda v: 255 if v < 70 else 0),
                                 small.getchannel("A").point(lambda v: 255 if v > 200 else 0))

    mx, my = int(geom["mouth"][0] * sw), int(geom["mouth"][1] * sh)
    seed = None
    for rad in range(0, max(6, sh // 12)):    # أقرب بكسل بشرة للبق
        for dy in range(-rad, rad + 1):
            for dx in range(-rad, rad + 1):
                x, y = mx + dx, my + dy
                if 0 <= x < sw and 0 <= y < sh and skin_m.getpixel((x, y)) == 255:
                    seed = (x, y)
                    break
            if seed:
                break
        if seed:
            break
    if seed is None:
        return _load_sprite(str(folder / f"{emotion}.png"), target_h, outfit)

    flood = skin_m.copy()
    ImageDraw.floodfill(flood, seed, 128)     # بشرة الوش المتصلة فقط (الإيد المرفوعة مفصولة عنه)
    face = flood.point(lambda v: 255 if v == 128 else 0)
    k_close = (sh // 14) | 1                  # يقفل فتحات العيون والبق
    face = face.filter(ImageFilter.MaxFilter(k_close)).filter(ImageFilter.MinFilter(k_close))
    face = face.filter(ImageFilter.MaxFilter((sh // 12) | 1))  # يشمل الحواجب وحافة الشعر والخط الخارجي
    mask = face.resize((W, H), Image.Resampling.BILINEAR)
    mask = ImageChops.multiply(mask, emo.getchannel("A"))

    out = neutral.copy()
    patch = emo.copy()
    patch.putalpha(mask)
    out.alpha_composite(patch)
    aspect = out.width / max(1, out.height)
    return out.resize((max(1, int(target_h * aspect)), target_h), Image.Resampling.BILINEAR)


def _prop_uses_arms(prop: str) -> bool:
    return bool(prop) and prop != "none" and prop in props.PROPS


def resolve_character_sprite(
    assets_dir: Path, char_name: str, emotion: str, action: str,
    frame_idx: int, fps: int, target_h: int, outfit: str = "", prop: str = "",
) -> Image.Image:
    """
    ترتيب البحث: walk_N.png ← <emotion>.png ← neutral.png ← مربع بديل.
    الصور بتتحمّل وتتحجّم مرة واحدة (cache) بدل كل فريم.
    """
    folder = assets_dir / "characters" / char_name
    if not outfits.can_wear(char_name):
        outfit = ""  # الأزياء للبشر فقط (مش الحيوانات ولا العربيات ولا الروبوتات)

    if action == "sit" and seating.is_humanoid(char_name):
        for nm in (f"{emotion}.png", "neutral.png"):
            if (folder / nm).exists():
                return _sit_sprite(str(folder / nm), target_h, outfit)

    if action in ("walk", "run"):
        # الأفضلية لصور الجري/المشي الجاهزة؛ لو ناقصة وفيه neutral.png بتتولّد تلقائياً (مرة واحدة) من engine/walk_frames
        if not (folder / "walk_1.png").exists() or not (folder / "run_1.png").exists():
            if (folder / "neutral.png").exists():
                ensure_motion_frames(str(folder))
        prefixes = ("run", "walk") if action == "run" else ("walk",)
        step = (frame_idx // max(1, fps // (8 if action == "run" else 4))) % 2 + 1
        for prefix in prefixes:
            p = folder / f"{prefix}_{step}.png"
            if p.exists():
                return _load_sprite(str(p), target_h, outfit)

    # شخصية بشرية ماسكة غرض + تعبير فيه دراع مرفوع: راس التعبير على جسم neutral (من غير دراع زيادة)
    if (_prop_uses_arms(prop) and emotion != "neutral" and outfits.can_wear(char_name)
            and (folder / "neutral.png").exists() and (folder / f"{emotion}.png").exists()):
        try:
            return _face_on_neutral(str(folder), emotion, target_h, outfit)
        except Exception:  # noqa: BLE001  # لو فشل نرجع للسلوك القديم
            pass

    p = folder / f"{emotion}.png"
    if p.exists():
        return _load_sprite(str(p), target_h, outfit)

    p = folder / "neutral.png"
    if p.exists():
        return _load_sprite(str(p), target_h, outfit)

    return _placeholder_sprite(char_name, emotion, action, target_h)


# ---------------------------------------------------------------- motion
def compute_position(pos_name: str, canvas_w: int, canvas_h: int, sprite_w: int,
                     sprite_h: int, progress: float, action: str,
                     move_progress: float | None = None, x_frac: float | None = None) -> tuple[int, int]:
    """move_progress: تقدّم المشي (0..1) مستقل عن مدة المشهد؛ لو None يُحسب من progress زي الأول."""
    y_base = int(canvas_h * 0.88) - sprite_h

    if pos_name == "left_to_center" or action in ("walk", "run"):
        start_x = -sprite_w // 2
        end_x = int(canvas_w * (x_frac if x_frac is not None else 0.42)) - sprite_w // 2
        mp = min(1.0, progress * 1.15) if move_progress is None else min(1.0, move_progress)
        x = int(start_x + (end_x - start_x) * mp)
    elif x_frac is not None:  # مكان محسوب من توزيع المشهد (بدون تداخل)
        x = int(canvas_w * x_frac) - sprite_w // 2
    elif pos_name == "left":
        x = int(canvas_w * 0.22) - sprite_w // 2
    elif pos_name == "right":
        x = int(canvas_w * 0.78) - sprite_w // 2
    else:
        x = int(canvas_w * 0.5) - sprite_w // 2

    y = y_base
    if action == "run":
        y += int(abs(math.sin(progress * math.pi * 14)) * -16)
    elif action == "walk":
        y += int(abs(math.sin(progress * math.pi * 8)) * -10)
    elif action == "idle":
        y += int(math.sin(progress * math.pi * 2) * 3)
    elif action == "idle_shake":
        x += int(math.sin(progress * math.pi * 24) * 6)
    elif action == "pop_in":
        pop_p = min(1.0, progress * 4)
        x = int((x - 120) + 120 * pop_p)

    return x, y


def apply_camera(frame: Image.Image, camera_mode: str, progress: float) -> Image.Image:
    """
    الكاميرا بعملية resize واحدة بـ box (قص + تحجيم مع بعض)
    بدل تكبير الصورة كلها ثم قصها — أسرع بكتير.
    """
    w, h = frame.size
    zoom, ox, oy = 1.0, 0.0, 0.0

    if camera_mode == "zoom_in_slow":
        zoom = 1.0 + 0.15 * progress
    elif camera_mode == "snap_zoom_face":
        snap_p = min(1.0, progress * 3.0)
        zoom = 1.0 + 0.25 * snap_p
        oy = -h * 0.06 * snap_p
    elif camera_mode == "pan_right":
        zoom = 1.12
        ox = w * 0.08 * progress
    elif camera_mode == "pan_left":
        zoom = 1.12
        ox = -w * 0.08 * progress

    if zoom <= 1.0 and ox == 0 and oy == 0:
        return frame

    cw, ch = w / zoom, h / zoom
    x0 = min(max(w / 2 + ox - cw / 2, 0.0), w - cw)
    y0 = min(max(h / 2 + oy - ch / 2, 0.0), h - ch)
    return frame.resize((w, h), Image.Resampling.BILINEAR, box=(x0, y0, x0 + cw, y0 + ch))


# ---------------------------------------------------------------- caption
_SYSTEM_FONTS = [
    "/usr/share/fonts/truetype/noto/NotoSansArabic-Bold.ttf",
    "/usr/share/fonts/truetype/noto/NotoNaskhArabic-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
]


def _font_priority(p: Path) -> tuple:
    n = p.name.lower()
    # الخطوط العربية الأول (Cairo / Noto Arabic / Tajawal ...) وبعدها الباقي
    arabic = any(k in n for k in ("cairo", "arabic", "tajawal", "almarai", "amiri", "kufi", "naskh"))
    bold = "bold" in n
    return (0 if arabic else 1, 0 if bold else 1, n)


@lru_cache(maxsize=8)
def _get_font(assets_dir: str, size: int):
    """يفضّل أي خط عربي في assets/fonts/ (مثل Cairo-Bold.ttf)."""
    fonts_dir = Path(assets_dir) / "fonts"
    candidates: list[Path] = []
    if fonts_dir.exists():
        found = list(fonts_dir.glob("*.ttf")) + list(fonts_dir.glob("*.otf"))
        candidates += sorted(found, key=_font_priority)
    candidates += [Path(p) for p in _SYSTEM_FONTS]
    # لو بنشكّل العربي بنفسنا (reshaper+bidi) لازم نقفل محرك Raqm عشان ما يتعكسش النص مرتين
    kwargs = {"layout_engine": ImageFont.Layout.BASIC} if _HAS_ARABIC and hasattr(ImageFont, "Layout") else {}
    for p in candidates:
        try:
            return ImageFont.truetype(str(p), size, **kwargs)
        except Exception:  # noqa: BLE001
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


_RESHAPER = None


def _get_reshaper():
    """خط Cairo ما فيهوش الأشكال المنفصلة (isolated) في نطاق FExx، فبنخلّي المكتبة تستخدم الحرف الأصلي بدلها."""
    global _RESHAPER
    if _RESHAPER is None:
        try:
            _RESHAPER = arabic_reshaper.ArabicReshaper(
                configuration={"use_unshaped_instead_of_isolated": True, "delete_harakat": True}
            )
        except Exception:  # noqa: BLE001  نسخة قديمة من المكتبة
            _RESHAPER = arabic_reshaper
    return _RESHAPER


def _shape(text: str) -> str:
    """تشكيل الحروف العربية (وصل الحروف) + ترتيب الاتجاه RTL للعرض."""
    if _HAS_ARABIC:
        return get_display(_get_reshaper().reshape(text))
    return text


def build_caption_overlay(text: str, canvas_w: int, canvas_h: int, assets_dir: str, y_frac: float = 0.08,
                          font_div: int = 20, fill=(255, 220, 60, 255), bg=(15, 15, 20, 210),
                          max_lines: int = 3, width_frac: float = 0.86):
    """
    يرسم الكابشن مرة واحدة لكل مشهد (RGBA) ويرجع (overlay, (x, y)).
    فيه تقسيم أسطر تلقائي (حد أقصى 3 أسطر) وتشكيل عربي لو المكتبتين موجودتين.
    """
    text = (text or "").strip()
    if not text:
        return None

    font = _get_font(assets_dir, max(20, canvas_h // font_div))
    measure = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    max_w = int(canvas_w * width_frac)

    lines: list[str] = []
    cur = ""
    for word in text.split():
        test = f"{cur} {word}".strip()
        if not cur or measure.textlength(_shape(test), font=font) <= max_w:
            cur = test
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    lines = lines[:max_lines]

    shaped = [_shape(line) for line in lines]
    widths = [int(measure.textlength(s, font=font)) for s in shaped]
    line_h = int(font.size * 1.35) if hasattr(font, "size") else 40
    pad_x, pad_y = 24, 12
    ov_w = max(widths) + pad_x * 2
    ov_h = line_h * len(shaped) + pad_y * 2

    overlay = Image.new("RGBA", (ov_w, ov_h), (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    d.rounded_rectangle([0, 0, ov_w - 1, ov_h - 1], radius=14, fill=bg)
    for i, (s, lw) in enumerate(zip(shaped, widths)):
        d.text(((ov_w - lw) // 2, pad_y + i * line_h), s, fill=fill, font=font)

    return overlay, ((canvas_w - ov_w) // 2, int(canvas_h * y_frac))


# ---------------------------------------------------------------- countdown
RUN_SECONDS = 1.3  # الجري أسرع من المشي
WALK_SECONDS = 2.5  # الدخول بالمشي بياخد ثواني ثابتة مش طول المشهد كله


def _flag(name: str, default: str) -> bool:
    return os.environ.get(name, default).strip().lower() in ("1", "true", "yes", "on")


@lru_cache(maxsize=16)
def _shadow(w: int, h: int) -> Image.Image:
    """ظل ناعم تحت رجلين الشخصية (بيحسّسك إنها واقفة على الأرض)."""
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(img).ellipse((0, 0, w - 1, h - 1), fill=(0, 0, 0, 100))
    return img.filter(ImageFilter.GaussianBlur(max(2, h // 4)))


@lru_cache(maxsize=4)
def _vignette_mask(w: int, h: int) -> Image.Image:
    """تعتيم خفيف على الحواف بيركّز العين على نص الكادر (VIGNETTE=false لإلغائه)."""
    sw, sh = 32, 18
    small = Image.new("L", (sw, sh))
    px = small.load()
    for y in range(sh):
        for x in range(sw):
            dx, dy = (x + 0.5) / sw * 2 - 1, (y + 0.5) / sh * 2 - 1
            d2 = min(1.0, (dx * dx + dy * dy) / 2)
            px[x, y] = int(255 * (1 - 0.32 * d2 * d2))
    return small.resize((w, h), Image.Resampling.BICUBIC)


def _subtitle_overlays(narration: str, w: int, h: int, assets_dir: str, max_words: int = 7):
    """ترجمة سفلية للتعليق: مقاطع قصيرة بتتبدّل مع الكلام بالتناسب مع طول كل مقطع. يرجّع [(نهاية_المقطع 0..1, (overlay,pos))]."""
    words = (narration or "").split()
    if not words:
        return []
    chunks = [" ".join(words[i:i + max_words]) for i in range(0, len(words), max_words)]
    if len(chunks) > 1 and len(chunks[-1].split()) < 3:  # آخر مقطع قصير جداً: ضمّه للي قبله
        chunks[-2] += " " + chunks.pop()
    total = sum(len(c) for c in chunks) or 1
    out, acc = [], 0
    for c in chunks:
        acc += len(c)
        ov = build_caption_overlay(c, w, h, assets_dir, y_frac=0.885, font_div=24,
                                   fill=(255, 255, 255, 255), bg=(0, 0, 0, 165), max_lines=2, width_frac=0.9)
        out.append((acc / total, ov))
    return out


@lru_cache(maxsize=64)
def _number_badge(text: str, font_px: int, assets_dir: str) -> Image.Image:
    """شارة فيها رقم (أرقام إنجليزية) بتتحط فوق راس الشخصية."""
    font = _get_font(assets_dir, font_px)
    probe = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    l, t, r, b = probe.textbbox((0, 0), text, font=font, stroke_width=2)
    pad = max(8, font_px // 3)
    w, h = (r - l) + pad * 2, (b - t) + pad * 2
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, w - 1, h - 1), radius=h // 3, fill=(15, 15, 20, 220), outline=(255, 215, 0, 255), width=3)
    d.text((pad - l, pad - t), text, font=font, fill=(255, 215, 0, 255), stroke_width=2, stroke_fill=(0, 0, 0, 255))
    return img


_POS_ORDER = {"left_to_center": 0, "left": 0, "center": 1, "right": 2}
_SLOTS = {2: [0.27, 0.73], 3: [0.17, 0.5, 0.83]}


def layout_slots(characters: list[dict]) -> dict[int, float]:
    """
    توزيع الشخصيات على أماكن ثابتة من غير تداخل (حتى لو Gemini كتب نفس الـ position لاتنين أو حد بيمشي لنفس مكان حد واقف).
    بيحافظ على الترتيب (شمال ← نص ← يمين). شخصية واحدة: بيسيب مكانها زي ما هو.
    """
    n = len(characters)
    if n < 2:
        return {}
    order = sorted(range(n), key=lambda i: (_POS_ORDER.get(characters[i].get("position", "center"), 1), i))
    slots = _SLOTS[min(n, 3)]
    return {idx: slots[k] for k, idx in enumerate(order[:3])}


def _ambient_tint(bg: Image.Image) -> tuple[int, int, int] | None:
    """
    تظبيط إضاءة الشخصيات على لون الخلفية: خلفية ليلية/غامقة ← الشخصيات أغمق شوية وأميل للأزرق،
    خلفية دافية ← لمسة دفا. لو الخلفية فاتحة عادية ما بنغيّرش حاجة. AMBIENT_TINT=false لإلغائه.
    """
    if not _flag("AMBIENT_TINT", "true"):
        return None
    r, g, b = bg.resize((1, 1), Image.Resampling.BOX).getpixel((0, 0))[:3]
    lum = 0.299 * r + 0.587 * g + 0.114 * b
    f = 0.74 + 0.26 * min(1.0, lum / 150)  # غامق → 0.74، فاتح → 1.0
    m = max(r, g, b, 1)
    tint = tuple(min(255, int(255 * f * (0.9 + 0.1 * c / m))) for c in (r, g, b))
    return None if min(tint) >= 246 else tint  # type: ignore[return-value]


def _is_zero_number(text: str) -> bool:
    return text.isdigit() and int(text) == 0  # الصفر ما بيظهرش فوق الراس


def _fmt_mmss(seconds: int) -> str:
    seconds = max(0, int(seconds))
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


@lru_cache(maxsize=400)
def _countdown_overlay(text: str, urgent: bool, w: int, h: int, assets_dir: str) -> tuple[Image.Image, tuple[int, int]]:
    """رقم العدّاد (MM:SS) في نص الشاشة. بيتخزّن لكل ثانية فبيترسم مرة واحدة بس."""
    font = _get_font(assets_dir, int(h * 0.19))
    fill = (255, 70, 80, 255) if urgent else (255, 125, 130, 255)
    measure = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    tw = int(measure.textlength(text, font=font))
    th = int(font.size * 1.3) if hasattr(font, "size") else 120
    img = Image.new("RGBA", (tw + 40, th + 20), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.text((22, 12), text, fill=(0, 0, 0, 140), font=font)   # ظل
    d.text((20, 10), text, fill=fill, font=font)
    return img, ((w - img.width) // 2, (h - img.height) // 2)


# ---------------------------------------------------------------- render
@lru_cache(maxsize=32)
def _prop_geom(assets_dir: str, name: str) -> dict:
    """هندسة الشخصية (إيدين/بق/ودن) لتركيب الأغراض عليها."""
    return outfits.char_geometry(str(Path(assets_dir) / "characters" / name / "neutral.png"))


def render_scene(
    scene: dict,
    audio_path: str,
    output_mp4: str,
    assets_dir: str = "assets",
    work_dir: str = "temp",  # متروك للتوافق فقط: مفيش فريمات على القرص بعد كده
    resolution: tuple[int, int] = (1280, 720),
    fps: int = 12,
    sfx_path: str | None = None,
    preset: str = "ultrafast",
    crf: int = 26,
    should_stop=None,  # callable() -> bool ، لو رجّع True يتوقف الرسم فوراً
) -> str:
    """
    الفريمات بتتبعت مباشرة لـ FFmpeg عبر pipe (rawvideo) بدل حفظ JPEG ثم قراءته:
    صفر I/O على القرص، وصفر ضغط/فك JPEG.
    """
    assets_p = Path(assets_dir)
    w, h = resolution[0] // 2 * 2, resolution[1] // 2 * 2  # yuv420p يحتاج أبعاد زوجية

    duration = get_audio_duration(audio_path, fallback=float(scene.get("duration_hint", 5)))
    total_frames = max(1, int(round(duration * fps)))

    bg_name = scene.get("background", "bg_room")
    bg = _load_background(str(assets_p / "backgrounds" / f"{bg_name}.png"), w, h)
    if _flag("VIGNETTE", "true"):
        bg = Image.composite(bg.convert("RGB"), Image.new("RGB", bg.size, (0, 0, 0)), _vignette_mask(bg.width, bg.height))
    max_dx = bg.width - w
    max_dy = bg.height - h
    bg_y = max_dy // 2

    camera_mode = scene.get("camera", "static")
    characters = list(scene.get("characters", []))[:3]
    slot_x = layout_slots(characters)
    has_walk = any(c.get("action") in ("walk", "run") for c in characters)
    has_run = any(c.get("action") == "run" for c in characters)
    countdown = scene.get("countdown")  # {"from": ثواني, "to": ثواني} بيتحسب في script_gen.normalize_countdowns
    caption = build_caption_overlay(
        scene.get("on_screen_text", ""), w, h, assets_dir,
        y_frac=0.02 if countdown else 0.08,  # فوق الساعة مش عليها
    )
    wants_desk = seating.wants_desk(bg_name)
    tint = _ambient_tint(bg)
    tint_cache: dict[tuple, tuple] = {}

    def tinted(sprite: Image.Image) -> Image.Image:
        if tint is None:
            return sprite
        key = (id(sprite), sprite.size)
        hit = tint_cache.get(key)
        if hit is None:  # بنحتفظ بالـ sprite الأصلي عشان الـ id ما يتكررش
            rgb = ImageChops.multiply(sprite.convert("RGB"), Image.new("RGB", sprite.size, tint))
            rgb.putalpha(sprite.getchannel("A"))
            hit = tint_cache[key] = (sprite, rgb)
        return hit[1]

    # هزّة قصيرة في أول المشهد لو فيه صدمة/غضب (SHAKE_FX=false لإلغائها)
    fx_shake = _flag("SHAKE_FX", "true") and any(c.get("emotion") in ("shock", "angry") for c in characters)
    target_h = int(h * (0.52 if len(characters) <= 2 else 0.46))  # 3 شخصيات: أصغر شوية عشان ما يتزاحموش
    scene_objs = [o for o in (scene.get("objects") or []) if isinstance(o, dict)]
    floor_y = int(h * 0.88) - int(target_h * 0.02)
    _POSF = {"left": 0.22, "center": 0.5, "right": 0.78, "left_to_center": 0.42}
    char_fracs = [slot_x.get(k, _POSF.get(c.get("position"), 0.5)) for k, c in enumerate(characters)]
    subs = _subtitle_overlays(scene.get("narration", ""), w, h, assets_dir) if _flag("SUBTITLES", "false") else []

    Path(output_mp4).parent.mkdir(parents=True, exist_ok=True)

    cmd = [
        "ffmpeg", "-y", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-framerate", str(fps), "-i", "-",
        "-i", audio_path,
    ]
    if sfx_path and Path(sfx_path).exists():
        cmd += [
            "-i", sfx_path,
            "-filter_complex", "[1:a][2:a]amix=inputs=2:duration=first:dropout_transition=2[aout]",
            "-map", "0:v", "-map", "[aout]",
        ]
    else:
        cmd += ["-map", "0:v", "-map", "1:a"]
    cmd += [
        "-c:v", "libx264", "-preset", preset, "-crf", str(crf), "-tune", "animation",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k", "-ar", "44100", "-ac", "1", "-shortest", output_mp4,
    ]

    err_file = tempfile.TemporaryFile()
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=err_file)
    broken = False

    try:
        for i in range(total_frames):
            if should_stop and should_stop():
                raise RenderCancelled("تم إيقاف الرسم")
            progress = i / max(1, total_frames - 1)
            walk_p = min(1.0, (i / fps) / WALK_SECONDS)
            run_p = min(1.0, (i / fps) / RUN_SECONDS)

            # الخلفية: قص مباشر (Parallax عند المشي)
            bg_x = int((run_p if has_run else walk_p) * max_dx * 0.6) if has_walk else max_dx // 2
            canvas = bg.crop((bg_x, bg_y, bg_x + w, bg_y + h))

            if countdown:  # عدّاد حقيقي بينزل مع الوقت (الخلفية نفسها من غير رقم)
                secs = int(round(countdown["from"] + (countdown["to"] - countdown["from"]) * progress))
                ov, pos = _countdown_overlay(_fmt_mmss(secs), secs <= 60, w, h, assets_dir)
                canvas.paste(ov, pos, ov)

            if scene_objs:  # أغراض المشهد الكبيرة (تلاجة/تلفزيون...) على الأرض ورا الشخصيات
                try:
                    scene_objects.draw_objects(canvas, scene_objs, char_fracs, floor_y, target_h, i / fps, tint)
                except Exception:  # noqa: BLE001  # ديكور: ما يوقفش الفيديو
                    pass

            for ch_idx, ch in enumerate(characters):
                emotion = ch.get("emotion", "neutral")
                action = ch.get("action", "idle")
                walking = action in ("walk", "run") or ch.get("position") == "left_to_center"
                mp = run_p if action == "run" else walk_p
                # وصل لمكانه: الـ sprite يرجع للتعبير العادي (المكان نفسه يفضل ثابت عند نقطة الوصول)
                sprite_action = "idle" if (action in ("walk", "run") and mp >= 1.0) else action
                if ch.get("talking") and emotion == "neutral":
                    emotion = "talk" if (i // max(1, fps // 5)) % 2 == 0 else "neutral"

                sitting = action == "sit" and seating.is_humanoid(ch.get("name", "hero"))
                sprite = resolve_character_sprite(
                    assets_p, ch.get("name", "hero"), emotion, sprite_action, i, fps, target_h,
                    ch.get("outfit") or "", ch.get("prop") or "",
                )
                sprite = tinted(sprite)
                cx, cy = compute_position(
                    ch.get("position", "center"), w, h,
                    sprite.width, sprite.height,
                    mp if walking else progress, "idle_still" if sitting else action,
                    move_progress=mp if walking else None, x_frac=slot_x.get(ch_idx),
                )
                if ch.get("talking") and action in ("idle", "idle_shake"):  # نطّة خفيفة مع الكلام
                    cy -= int(abs(math.sin(i / fps * math.pi * 2.4)) * 5)
                alpha_box = sprite.getchannel("A").getbbox()
                if sitting and alpha_box and not wants_desk:  # كرسي ورا الشخصية القاعدة
                    chair = seating.chair_prop(max(40, int(sprite.width * 0.52)), seating.chair_color(bg_name))
                    canvas.paste(chair, (cx + sprite.width // 2 - chair.width // 2, cy + alpha_box[3] + 2 - chair.height), chair)
                if alpha_box:  # ظل تحت الرجلين
                    sw = max(8, int((alpha_box[2] - alpha_box[0]) * 0.8) // 8 * 8)
                    shh = max(8, int(sw * 0.16) // 2 * 2)
                    sh_img = _shadow(sw, shh)
                    canvas.paste(sh_img, (cx + (alpha_box[0] + alpha_box[2]) // 2 - sw // 2, cy + alpha_box[3] - shh // 2), sh_img)
                canvas.paste(sprite, (cx, cy), sprite)
                if sitting and alpha_box and wants_desk:  # مكتب قدام الشخصية القاعدة
                    dh = int(sprite.height * 0.235)
                    dw = int(sprite.width * 1.05)
                    desk = seating.desk_prop(dw, dh)
                    canvas.paste(desk, (cx + sprite.width // 2 - dw // 2, cy + alpha_box[3] - dh + 3), desk)
                if ch.get("prop") and ch.get("prop") != "none" and alpha_box and outfits.can_wear(ch.get("name") or "hero"):
                    try:  # غرض الشخصية (تليفون/أكل...): فوق الشخصية وفوق المكتب
                        geom = _prop_geom(str(assets_p), ch.get("name") or "hero")
                        dt = (cy + alpha_box[3] - int(sprite.height * 0.235) + 3) if (sitting and wants_desk) else None
                        props.draw_prop(canvas, sprite, cx, cy, ch, geom, i / fps, dt)
                    except Exception:  # noqa: BLE001  # الغرض ديكور: ما يوقفش الفيديو
                        pass
                head_num = str(ch.get("head_number") or "").strip()
                if head_num and not _is_zero_number(head_num):  # رقم فوق راس الشخصية (الصفر مخفي)
                    badge = _number_badge(head_num, max(22, int(target_h * 0.12)), str(assets_dir))
                    head_y = cy + (alpha_box[1] if alpha_box else 0)
                    bx = max(4, min(w - badge.width - 4, cx + sprite.width // 2 - badge.width // 2))
                    by = max(4, head_y - badge.height - 6)
                    canvas.paste(badge, (bx, by), badge)

            if fx_shake and i / fps < 0.4:
                amp = 7 * (1 - (i / fps) / 0.4)
                canvas = ImageChops.offset(canvas, int(math.sin(i * 2.3) * amp), int(math.cos(i * 3.1) * amp * 0.6))
            canvas = apply_camera(canvas, camera_mode, progress)
            if caption:
                k = min(1.0, (i + 1) / 4)  # ظهور تدريجي + طلوع بسيط في أول 4 فريمات
                if k < 1.0:
                    ov = caption[0].copy()
                    ov.putalpha(ov.getchannel("A").point(lambda v, k=k: int(v * k)))
                    canvas.paste(ov, (caption[1][0], caption[1][1] + int(12 * (1 - k))), ov)
                else:
                    canvas.paste(caption[0], caption[1], caption[0])
            if subs:
                t = i / max(1, total_frames)
                sub = next((o for end, o in subs if t <= end), subs[-1][1])
                if sub:
                    canvas.paste(sub[0], sub[1], sub[0])

            try:
                proc.stdin.write(canvas.tobytes())
            except (BrokenPipeError, OSError):
                broken = True
                break

        try:
            proc.stdin.close()
        except Exception:  # noqa: BLE001
            pass
        rc = proc.wait()

        if rc != 0 or broken:
            err_file.seek(0)
            msg = err_file.read().decode("utf-8", "ignore")[-600:]
            raise RuntimeError(f"ffmpeg فشل في المشهد {scene.get('id')}: {msg}")
        return output_mp4

    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        err_file.close()


def render_thumbnail(scene: dict, text: str, out_jpg: str, assets_dir: str = "assets",
                     resolution: tuple[int, int] = (1280, 720)) -> str:
    """
    صورة مصغّرة 1280x720: لقطة من أنسب مشهد + كلمة أو كلمتين بخط كبير واضح (نصيحة يوتيوب).
    بنرسم مشهد قصير (ثانية صامتة) ونطلّع منه فريم، ثم نكتب النص.
    """
    import shutil
    tmp = Path(tempfile.mkdtemp(prefix="thumb_"))
    try:
        silent = tmp / "s.mp3"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono",
                        "-t", "1", "-q:a", "9", str(silent)], check=True)
        sc = {**scene, "camera": "static", "duration_hint": 1, "on_screen_text": "", "narration": "", "sfx": ""}
        clip = tmp / "c.mp4"
        render_scene(sc, str(silent), str(clip), assets_dir=assets_dir, resolution=resolution, fps=8)
        frame = tmp / "f.png"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-ss", "0.5", "-i", str(clip), "-frames:v", "1", str(frame)],
                       check=True)
        img = Image.open(frame).convert("RGB")
        w, h = img.size
        text = (text or "").strip()
        if text:
            shaped = _shape(text)
            size = int(h * 0.19)
            while size > 40:
                font = _get_font(assets_dir, size)
                probe = ImageDraw.Draw(img)
                l, t, r, b = probe.textbbox((0, 0), shaped, font=font, stroke_width=max(6, size // 12))
                if r - l <= int(w * 0.9):
                    break
                size -= 6
            layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
            d = ImageDraw.Draw(layer)
            x, y = (w - (r - l)) // 2 - l, int(h * 0.05) - t
            sw = max(6, size // 12)
            d.text((x + 5, y + 6), shaped, font=font, fill=(0, 0, 0, 170), stroke_width=sw, stroke_fill=(0, 0, 0, 170))
            d.text((x, y), shaped, font=font, fill=(255, 224, 0, 255), stroke_width=sw, stroke_fill=(0, 0, 0, 255))
            img = Image.alpha_composite(img.convert("RGBA"), layer).convert("RGB")
        img.save(out_jpg, quality=90)
        return out_jpg
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
