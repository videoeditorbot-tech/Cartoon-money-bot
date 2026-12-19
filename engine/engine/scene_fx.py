"""
مؤثرات المشهد (ملف مستقل، من غير ما نلمس باقي renderer.py):
  1) mix_filter()    : فلتر ffmpeg لخلط الراوي مع المؤثر (الراوي أعلى + ducking).
  2) draw_vehicle()  : عربية رياضية مرسومة بالكود وراس السواق جواها.
بيتستخدموا من render_scene في renderer.py (شوف CHANGES.md للسطور اللي بتتضاف هناك).
"""
import math
import os
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFilter


@lru_cache(maxsize=8)
def _shadow(w: int, h: int) -> Image.Image:
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(img).ellipse((0, 0, w - 1, h - 1), fill=(0, 0, 0, 100))
    return img.filter(ImageFilter.GaussianBlur(max(2, h // 4)))

# ---------------------------------------------------------------- vehicle (سواق جوه عربية)
VEHICLE_ENTER_SECONDS = 2.2  # العربية بتدخل من الشمال وتقف في النص بعد المدة دي
_CAR_COLORS = {
    "sports_car": (222, 48, 58),
    "sports_car_blue": (40, 110, 220),
    "sports_car_yellow": (246, 190, 30),
}
_CAR_OUTLINE = (28, 28, 44)
_CAR_H = 0.44          # ارتفاع الصورة نسبةً لعرضها
_WHEEL_R = 0.085       # نصف قطر العجلة نسبةً لعرض العربية
_WHEEL_Y = 0.35
_WHEEL_XS = (0.22, 0.76)
_HEAD_CACHE: dict = {}


def vehicle_color(name: str) -> tuple[int, int, int]:
    return _CAR_COLORS.get(name, _CAR_COLORS["sports_car"])


@lru_cache(maxsize=8)
def _car_layers(w: int, color: tuple) -> tuple[Image.Image, Image.Image]:
    """
    عربية رياضية (منظر جانبي) مرسومة بالكود، على طبقتين:
      back  = زجاج الشباك (ورا راس السواق)
      front = الهيكل (الشباك مفتوح فيه) + لمعة زجاج فوق السواق
    كده راس السواق بتتحط بين الطبقتين فتظهر جوه العربية.
    العجلات بتتحط لوحدها عشان تلف.
    """
    k = 3
    wk, hk = w * k, int(_CAR_H * w * k)

    def pts(lst):
        return [(x * wk, y * wk) for x, y in lst]

    glass = [(0.30, 0.19), (0.36, 0.07), (0.60, 0.07), (0.67, 0.19)]
    body = [(0.01, 0.35), (0.01, 0.27), (0.06, 0.22), (0.26, 0.19), (0.34, 0.05), (0.40, 0.03),
            (0.62, 0.03), (0.70, 0.19), (0.94, 0.23), (0.99, 0.28), (0.99, 0.35)]
    lw = max(2, int(wk * 0.008))

    back = Image.new("RGBA", (wk, hk), (0, 0, 0, 0))
    ImageDraw.Draw(back).polygon(pts(glass), fill=(190, 228, 250, 255))

    front = Image.new("RGBA", (wk, hk), (0, 0, 0, 0))
    d = ImageDraw.Draw(front)
    d.polygon(pts(body), fill=color + (255,))
    d.line(pts(body + [body[0]]), fill=_CAR_OUTLINE, width=lw, joint="curve")
    d.polygon(pts([(0.02, 0.30), (0.98, 0.30), (0.98, 0.325), (0.02, 0.325)]), fill=(255, 255, 255, 235))  # خط سباق
    d.polygon(pts([(0.01, 0.16), (0.09, 0.16), (0.09, 0.22), (0.01, 0.24)]), fill=_CAR_OUTLINE + (255,))     # جناح خلفي
    d.ellipse([0.935 * wk, 0.235 * wk, 0.985 * wk, 0.285 * wk], fill=(255, 244, 150, 255), outline=_CAR_OUTLINE, width=lw)
    for cx in _WHEEL_XS:  # فتحة العجلة
        r = (_WHEEL_R + 0.018) * wk
        d.ellipse([cx * wk - r, _WHEEL_Y * wk - r, cx * wk + r, _WHEEL_Y * wk + r], fill=_CAR_OUTLINE + (255,))
    d.polygon(pts(glass), fill=(0, 0, 0, 0))                                     # فتح الشباك
    d.line(pts(glass + [glass[0]]), fill=_CAR_OUTLINE, width=lw, joint="curve")  # إطار الشباك
    d.polygon(pts([(0.40, 0.07), (0.47, 0.07), (0.41, 0.19), (0.35, 0.19)]), fill=(255, 255, 255, 80))  # لمعة

    size = (w, int(_CAR_H * w))
    return back.resize(size, Image.LANCZOS), front.resize(size, Image.LANCZOS)


@lru_cache(maxsize=8)
def _wheel_base(r: int) -> Image.Image:
    k = 3
    size = r * 2 * k
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    c = size / 2
    d.ellipse([0, 0, size - 1, size - 1], fill=(36, 36, 46, 255))
    rim = c * 0.62
    d.ellipse([c - rim, c - rim, c + rim, c + rim], fill=(200, 204, 214, 255), outline=(90, 94, 110, 255), width=k)
    for a in range(5):  # أدرع الجنط
        ang = a * 2 * math.pi / 5
        d.line([c, c, c + math.cos(ang) * rim * 0.95, c + math.sin(ang) * rim * 0.95], fill=(70, 74, 90, 255), width=2 * k)
    hub = c * 0.16
    d.ellipse([c - hub, c - hub, c + hub, c + hub], fill=(70, 74, 90, 255))
    return img.resize((r * 2, r * 2), Image.LANCZOS)


def _driver_head(resolve_sprite, name: str, emotion: str, target_w: int) -> Image.Image:
    """راس السواق (مقصوصة من صورة الشخصية نفسها بنفس التعبير) بعرض target_w."""
    key = (name, emotion, target_w)
    hit = _HEAD_CACHE.get(key)
    if hit is not None:
        return hit
    spr = resolve_sprite(name, emotion)  # sprite طوله ~600
    box = spr.getchannel("A").getbbox() or (0, 0, spr.width, spr.height)
    bw = box[2] - box[0]
    crop = spr.crop((box[0], box[1], box[2], min(spr.height, box[1] + int(bw * 1.0))))
    head = crop.resize((target_w, max(1, int(crop.height * target_w / crop.width))), Image.LANCZOS)
    _HEAD_CACHE[key] = head
    return head


def draw_vehicle(canvas: Image.Image, resolve_sprite, driver: dict, vehicle: str,
                 t: float, w: int, h: int, shift_left: bool = False) -> None:
    """بيرسم العربية بالسواق جواها: بتدخل من الشمال وتفرمل في النص، العجلات بتلف وفيه خطوط سرعة."""
    car_w = int(w * 0.52)
    back, front = _car_layers(car_w, vehicle_color(vehicle))
    p = min(1.0, t / VEHICLE_ENTER_SECONDS)
    ease = 1 - (1 - p) ** 3
    target_x = int(w * (0.34 if shift_left else 0.5)) - car_w // 2  # لو فيه شخصية تانية نسيب لها مكان
    x = int(-car_w + (target_x + car_w) * ease)
    vib = int(math.sin(t * 40) * 2) if p < 1.0 else int(math.sin(t * 18) * 1.5)
    y = int(h * 0.90) - back.height + vib

    sh_w = int(car_w * 0.9) // 8 * 8
    sh_h = max(8, int(sh_w * 0.1) // 2 * 2)
    sh = _shadow(sh_w, sh_h)
    canvas.paste(sh, (x + car_w // 2 - sh_w // 2, y + back.height - sh_h // 2 - 2), sh)

    if p < 0.97:  # خطوط سرعة ورا العربية
        lw_ = int(car_w * 0.45)
        lines = Image.new("RGBA", (lw_, back.height), (0, 0, 0, 0))
        ld = ImageDraw.Draw(lines)
        for j, fy in enumerate((0.12, 0.24, 0.36)):
            off = int((t * 900 + j * 55) % 60)
            ld.line([lw_ - 20 - off, int(fy * back.height * 2.2), lw_ - 5, int(fy * back.height * 2.2)],
                    fill=(255, 255, 255, 150), width=4)
        canvas.paste(lines, (x - lw_, y), lines)

    canvas.paste(back, (x, y), back)
    emotion = driver.get("emotion", "neutral")
    if driver.get("talking") and emotion == "neutral":
        emotion = "talk" if int(t * 5) % 2 == 0 else "neutral"
    head = _driver_head(resolve_sprite, driver.get("name", "hero"), emotion, int(car_w * 0.23))
    hx = x + int(car_w * 0.485) - head.width // 2
    hy = y + int(car_w * 0.255) - head.height + (int(math.sin(t * 12) * 2) if driver.get("talking") else 0)
    canvas.paste(head, (hx, hy), head)
    canvas.paste(front, (x, y), front)

    r = int(car_w * _WHEEL_R)
    wheel = _wheel_base(r)
    angle = ((x + car_w) + t * 160) / max(1, r) * 57.3
    rot = wheel.rotate(-angle, resample=Image.BICUBIC)
    for cx in _WHEEL_XS:
        canvas.paste(rot, (x + int(cx * car_w) - r, y + int(_WHEEL_Y * car_w) - r), rot)

# ---------------------------------------------------------------- audio mix
def mix_filter() -> str:
    """
    التعليق هو الأساس والمؤثر في الخلفية:
      - التعليق بيتظبط على مستوى ثابت (loudnorm) فمهما كان صوت TTS واطي بيطلع مسموع.
      - المؤثر بينزل لـ SFX_VOLUME (افتراضي 0.18 ≈ -15dB) عشان مايغطّيش على الكلام.
      - ducking: أول ما الراوي يتكلم المؤثر بينخفض أكتر تلقائياً (sidechain)، وبيرجع يعلى في الفراغات.
      - normalize=0: amix مايقسمش الصوت على اتنين (كان بيوطّي الراوي)، وalimiter يمنع التشويه.
    """
    try:
        sfx_vol = float(os.getenv("SFX_VOLUME", "0.18"))
    except ValueError:
        sfx_vol = 0.18
    sfx_vol = min(max(sfx_vol, 0.02), 1.0)
    return (
        "[1:a]aformat=channel_layouts=mono,loudnorm=I=-16:TP=-1.5:LRA=9,aresample=44100,asplit=2[vo][vo_sc];"
        f"[2:a]aformat=channel_layouts=mono,aresample=44100,volume={sfx_vol}[sfx];"
        "[sfx][vo_sc]sidechaincompress=threshold=0.015:ratio=12:attack=10:release=300[sfxd];"
        "[vo][sfxd]amix=inputs=2:duration=first:normalize=0:dropout_transition=0,"
        "alimiter=limit=0.95[aout]"
    )

