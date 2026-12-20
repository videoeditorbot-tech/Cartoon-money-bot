"""أغراض المشهد: التليفون، الأكل، الكوباية... بتتحط في إيد الشخصية أو على المكتب وبتتحرك معاها.

كل غرض بيترسم بالكود (مفيش أصول جديدة)، والشخصية بتتفاعل معاه حسب نوعه (mode):
- ear      : تليفون على الودن وهي بتتكلم (وفي إيدها وهي ساكتة)
- eat      : أكل/شرب: ماسكاه قدامها ويرفعه لبقها كل شوية (أو على المكتب لو قاعدة)
- hold     : حاجة صغيرة في الإيد (فلوس، ورد، مفتاح)
- carry    : حاجة متعلقة في الإيد (شنطة، حقيبة)
- both     : حاجة بالإيدين قدام الصدر (كتاب، لابتوب، هدية، كاميرا...)
- umbrella : شمسية فوق الراس
- mic      : ميكروفون عند البق
"""
import math
import re
from functools import lru_cache

from PIL import Image, ImageDraw

OUT = (38, 30, 44, 255)
S = 4  # supersampling


def _lw(W: int) -> int:
    return max(S, int(W * 0.05))


# ---------------------------------------------------------------- الرسم (كل دالة بترسم في مربع W×H بمقياس S)
def _phone(d, W, H):
    d.rounded_rectangle([0, 0, W - 1, H - 1], int(W * 0.2), fill=(36, 40, 58, 255), outline=OUT, width=_lw(W))
    d.rounded_rectangle([W * 0.12, H * 0.1, W * 0.88, H * 0.88], int(W * 0.08), fill=(120, 200, 245, 255))
    for i, f in enumerate((0.25, 0.42, 0.59)):
        d.rounded_rectangle([W * (0.2 if i % 2 == 0 else 0.34), H * f, W * (0.7 if i % 2 == 0 else 0.8), H * (f + 0.08)],
                            int(W * 0.04), fill=(255, 255, 255, 235))
    d.ellipse([W * 0.44, H * 0.93, W * 0.56, H * 0.93 + W * 0.12], fill=(90, 96, 120, 255))


def _pizza(d, W, H):
    d.polygon([(W * 0.08, H * 0.14), (W * 0.92, H * 0.14), (W * 0.5, H * 0.98)], fill=(250, 205, 80, 255), outline=OUT)
    d.line([(W * 0.08, H * 0.14), (W * 0.5, H * 0.98), (W * 0.92, H * 0.14), (W * 0.08, H * 0.14)], fill=OUT, width=_lw(W), joint="curve")
    d.rounded_rectangle([W * 0.04, H * 0.04, W * 0.96, H * 0.2], int(H * 0.08), fill=(214, 150, 70, 255), outline=OUT, width=_lw(W))
    for cx, cy, r in ((0.3, 0.32, 0.09), (0.62, 0.34, 0.09), (0.46, 0.55, 0.085), (0.5, 0.78, 0.05)):
        d.ellipse([W * (cx - r), H * (cy - r), W * (cx + r), H * (cy + r)], fill=(204, 52, 42, 255), outline=(130, 28, 24, 255), width=S)


def _burger(d, W, H):
    lw = _lw(W)
    d.rounded_rectangle([W * 0.06, H * 0.74, W * 0.94, H * 0.97], int(H * 0.1), fill=(222, 160, 80, 255), outline=OUT, width=lw)
    d.rounded_rectangle([W * 0.04, H * 0.56, W * 0.96, H * 0.76], int(H * 0.09), fill=(112, 62, 42, 255), outline=OUT, width=lw)
    d.rectangle([W * 0.02, H * 0.48, W * 0.98, H * 0.6], fill=(110, 190, 80, 255), outline=OUT, width=S)
    d.pieslice([W * 0.04, H * 0.02, W * 0.96, H * 1.0], 180, 360, fill=(224, 162, 82, 255), outline=OUT, width=lw)
    for x, y in ((0.3, 0.2), (0.5, 0.14), (0.7, 0.2), (0.4, 0.32), (0.6, 0.32)):
        d.ellipse([W * x - S * 2, H * y - S, W * x + S * 2, H * y + S], fill=(250, 235, 200, 255))


def _coffee(d, W, H):
    lw = _lw(W)
    d.polygon([(W * 0.16, H * 0.3), (W * 0.84, H * 0.3), (W * 0.72, H * 0.98), (W * 0.28, H * 0.98)], fill=(246, 240, 228, 255), outline=OUT)
    d.polygon([(W * 0.2, H * 0.52), (W * 0.8, H * 0.52), (W * 0.75, H * 0.76), (W * 0.25, H * 0.76)], fill=(150, 98, 62, 255))
    d.line([(W * 0.16, H * 0.3), (W * 0.28, H * 0.98), (W * 0.72, H * 0.98), (W * 0.84, H * 0.3)], fill=OUT, width=lw, joint="curve")
    d.rounded_rectangle([W * 0.1, H * 0.18, W * 0.9, H * 0.32], int(H * 0.05), fill=(92, 60, 42, 255), outline=OUT, width=lw)
    for x in (0.36, 0.62):  # بخار
        pts = [(W * x + math.sin(i / 2.0) * W * 0.06, H * (0.14 - i * 0.035)) for i in range(4)]
        d.line(pts, fill=(235, 235, 240, 255), width=max(S, int(W * 0.045)), joint="curve")


def _bottle(d, W, H):
    lw = _lw(W)
    d.rounded_rectangle([W * 0.36, H * 0.1, W * 0.64, H * 0.28], int(W * 0.06), fill=(150, 205, 245, 255), outline=OUT, width=lw)
    d.rounded_rectangle([W * 0.24, H * 0.22, W * 0.76, H * 0.98], int(W * 0.14), fill=(140, 205, 250, 255), outline=OUT, width=lw)
    d.rectangle([W * 0.26, H * 0.5, W * 0.74, H * 0.72], fill=(255, 255, 255, 255))
    d.rounded_rectangle([W * 0.35, H * 0.0, W * 0.65, H * 0.12], int(W * 0.04), fill=(40, 90, 170, 255), outline=OUT, width=S)


def _ice_cream(d, W, H):
    lw = _lw(W)
    d.polygon([(W * 0.24, H * 0.5), (W * 0.76, H * 0.5), (W * 0.5, H * 0.99)], fill=(226, 170, 100, 255))
    for t in (0.62, 0.76):
        d.line([(W * (0.5 - (0.99 - t) * 0.0 - 0.26 * (0.99 - t) / 0.49), H * t), (W * (0.5 + 0.26 * (0.99 - t) / 0.49), H * t)], fill=(170, 116, 62, 255), width=S)
    d.line([(W * 0.24, H * 0.5), (W * 0.5, H * 0.99), (W * 0.76, H * 0.5)], fill=OUT, width=lw, joint="curve")
    d.ellipse([W * 0.14, H * 0.26, W * 0.86, H * 0.62], fill=(246, 152, 192, 255), outline=OUT, width=lw)
    d.ellipse([W * 0.26, H * 0.06, W * 0.74, H * 0.4], fill=(252, 236, 200, 255), outline=OUT, width=lw)
    d.ellipse([W * 0.46, H * 0.0, W * 0.56, H * 0.1], fill=(200, 30, 50, 255))


def _apple(d, W, H):
    lw = _lw(W)
    d.ellipse([W * 0.06, H * 0.2, W * 0.94, H * 0.98], fill=(212, 44, 48, 255), outline=OUT, width=lw)
    d.ellipse([W * 0.2, H * 0.32, W * 0.34, H * 0.5], fill=(240, 120, 120, 255))
    d.line([(W * 0.5, H * 0.24), (W * 0.54, H * 0.06)], fill=(90, 56, 34, 255), width=lw)
    d.ellipse([W * 0.54, H * 0.04, W * 0.84, H * 0.22], fill=(90, 180, 80, 255), outline=OUT, width=S)


def _cake(d, W, H):
    lw = _lw(W)
    d.ellipse([0, H * 0.78, W, H * 0.99], fill=(240, 240, 246, 255), outline=OUT, width=lw)
    d.rounded_rectangle([W * 0.1, H * 0.44, W * 0.9, H * 0.88], int(H * 0.06), fill=(246, 170, 192, 255), outline=OUT, width=lw)
    d.ellipse([W * 0.1, H * 0.36, W * 0.9, H * 0.52], fill=(255, 244, 230, 255), outline=OUT, width=lw)
    d.rectangle([W * 0.46, H * 0.14, W * 0.54, H * 0.42], fill=(90, 150, 230, 255), outline=OUT, width=S)
    d.ellipse([W * 0.44, H * 0.02, W * 0.56, H * 0.17], fill=(255, 200, 40, 255))


def _book(d, W, H):
    lw = _lw(W)
    d.rounded_rectangle([W * 0.04, H * 0.03, W * 0.96, H * 0.97], int(W * 0.05), fill=(64, 104, 192, 255), outline=OUT, width=lw)
    d.rectangle([W * 0.86, H * 0.08, W * 0.94, H * 0.92], fill=(250, 248, 240, 255))
    d.rectangle([W * 0.08, H * 0.05, W * 0.15, H * 0.95], fill=(40, 70, 150, 255))
    d.rounded_rectangle([W * 0.26, H * 0.2, W * 0.76, H * 0.32], int(H * 0.03), fill=(255, 230, 140, 255))
    d.rounded_rectangle([W * 0.26, H * 0.38, W * 0.62, H * 0.46], int(H * 0.03), fill=(190, 210, 250, 255))


def _newspaper(d, W, H):
    lw = _lw(W)
    d.rectangle([W * 0.03, H * 0.03, W * 0.97, H * 0.97], fill=(238, 234, 222, 255), outline=OUT, width=lw)
    d.rectangle([W * 0.1, H * 0.1, W * 0.9, H * 0.24], fill=(40, 40, 48, 255))
    d.rectangle([W * 0.1, H * 0.32, W * 0.46, H * 0.56], fill=(160, 166, 176, 255))
    for y in (0.34, 0.42, 0.5, 0.64, 0.72, 0.8, 0.88):
        d.rectangle([W * (0.52 if y < 0.58 else 0.1), H * y, W * 0.9, H * y + H * 0.03], fill=(150, 150, 156, 255))


def _laptop(d, W, H):
    lw = _lw(W)
    d.rounded_rectangle([W * 0.12, H * 0.03, W * 0.88, H * 0.7], int(W * 0.04), fill=(58, 62, 80, 255), outline=OUT, width=lw)
    d.rectangle([W * 0.18, H * 0.1, W * 0.82, H * 0.62], fill=(126, 196, 244, 255))
    d.rectangle([W * 0.24, H * 0.18, W * 0.5, H * 0.26], fill=(255, 255, 255, 220))
    d.polygon([(W * 0.0, H * 0.96), (W * 0.1, H * 0.7), (W * 0.9, H * 0.7), (W * 1.0, H * 0.96)], fill=(186, 190, 202, 255), outline=OUT)
    d.line([(W * 0.0, H * 0.96), (W * 0.1, H * 0.7), (W * 0.9, H * 0.7), (W * 1.0, H * 0.96), (W * 0.0, H * 0.96)], fill=OUT, width=lw, joint="curve")


def _money(d, W, H):
    lw = _lw(W)
    for k, c in enumerate(((80, 160, 92), (92, 176, 104), (106, 192, 118))):
        y = H * (0.5 - k * 0.14)
        d.rounded_rectangle([W * 0.04, y, W * 0.96, y + H * 0.44], int(H * 0.05), fill=c + (255,), outline=OUT, width=lw)
    d.ellipse([W * 0.36, H * 0.03, W * 0.64, H * 0.3], fill=(200, 240, 200, 255), outline=(50, 110, 60, 255), width=S)
    d.rectangle([W * 0.42, H * 0.1, W * 0.58, H * 0.9], fill=(240, 200, 60, 200))


def _briefcase(d, W, H):
    lw = _lw(W)
    d.rounded_rectangle([W * 0.34, H * 0.04, W * 0.66, H * 0.36], int(W * 0.05), outline=OUT, width=lw * 2)
    d.rounded_rectangle([W * 0.04, H * 0.3, W * 0.96, H * 0.98], int(W * 0.08), fill=(132, 86, 52, 255), outline=OUT, width=lw)
    d.line([(W * 0.04, H * 0.58), (W * 0.96, H * 0.58)], fill=OUT, width=S)
    d.rounded_rectangle([W * 0.44, H * 0.52, W * 0.56, H * 0.66], int(W * 0.02), fill=(240, 200, 70, 255), outline=OUT, width=S)


def _shopping_bag(d, W, H):
    lw = _lw(W)
    d.ellipse([W * 0.28, H * 0.0, W * 0.72, H * 0.42], outline=OUT, width=lw)
    d.polygon([(W * 0.08, H * 0.28), (W * 0.92, H * 0.28), (W * 0.86, H * 0.98), (W * 0.14, H * 0.98)], fill=(232, 92, 112, 255))
    d.rectangle([W * 0.1, H * 0.5, W * 0.9, H * 0.66], fill=(255, 255, 255, 235))
    d.line([(W * 0.08, H * 0.28), (W * 0.14, H * 0.98), (W * 0.86, H * 0.98), (W * 0.92, H * 0.28), (W * 0.08, H * 0.28)], fill=OUT, width=lw, joint="curve")


def _umbrella(d, W, H):
    lw = _lw(W)
    d.pieslice([0, 0, W, H * 1.9], 180, 360, fill=(214, 60, 70, 255), outline=OUT, width=lw)
    for k in (1, 2, 3):
        x = W * k / 4
        d.line([(x, H * 0.95), (W * 0.5 + (x - W * 0.5) * 0.25, H * 0.05)], fill=(150, 36, 46, 255), width=S)
    for k in range(4):  # حروف مقوّسة تحت القماش
        d.ellipse([W * k / 4, H * 0.82, W * (k + 1) / 4, H * 1.08], fill=(214, 60, 70, 255), outline=OUT, width=S)


def _flowers(d, W, H):
    lw = _lw(W)
    for x in (0.3, 0.5, 0.7):
        d.line([(W * x, H * 0.3), (W * 0.5, H * 0.7)], fill=(70, 150, 70, 255), width=lw)
    d.polygon([(W * 0.22, H * 0.5), (W * 0.78, H * 0.5), (W * 0.5, H * 0.99)], fill=(250, 246, 240, 255), outline=OUT)
    d.line([(W * 0.22, H * 0.5), (W * 0.5, H * 0.99), (W * 0.78, H * 0.5)], fill=OUT, width=lw, joint="curve")
    for (x, y, c) in ((0.28, 0.2, (240, 100, 140)), (0.5, 0.1, (250, 200, 60)), (0.72, 0.2, (230, 70, 80))):
        r = W * 0.15
        d.ellipse([W * x - r, H * y - r, W * x + r, H * y + r], fill=c + (255,), outline=OUT, width=S)
        d.ellipse([W * x - r * 0.35, H * y - r * 0.35, W * x + r * 0.35, H * y + r * 0.35], fill=(255, 240, 160, 255))


def _gift(d, W, H):
    lw = _lw(W)
    d.rectangle([W * 0.08, H * 0.3, W * 0.92, H * 0.97], fill=(222, 70, 80, 255), outline=OUT, width=lw)
    d.rectangle([W * 0.04, H * 0.22, W * 0.96, H * 0.4], fill=(236, 90, 98, 255), outline=OUT, width=lw)
    d.rectangle([W * 0.44, H * 0.22, W * 0.56, H * 0.97], fill=(252, 214, 70, 255))
    d.ellipse([W * 0.24, H * 0.04, W * 0.5, H * 0.26], outline=OUT, fill=(252, 214, 70, 255), width=S)
    d.ellipse([W * 0.5, H * 0.04, W * 0.76, H * 0.26], outline=OUT, fill=(252, 214, 70, 255), width=S)


def _microphone(d, W, H):
    lw = _lw(W)
    d.rounded_rectangle([W * 0.36, H * 0.3, W * 0.64, H * 0.98], int(W * 0.1), fill=(50, 54, 68, 255), outline=OUT, width=lw)
    d.ellipse([W * 0.22, 0, W * 0.78, H * 0.38], fill=(170, 176, 190, 255), outline=OUT, width=lw)
    for k in (0.2, 0.5, 0.8):
        d.line([(W * 0.28, H * (0.04 + 0.3 * k)), (W * 0.72, H * (0.04 + 0.3 * k))], fill=(120, 126, 140, 255), width=S)


def _camera(d, W, H):
    lw = _lw(W)
    d.rounded_rectangle([W * 0.3, H * 0.1, W * 0.6, H * 0.3], int(W * 0.04), fill=(60, 64, 78, 255), outline=OUT, width=S)
    d.rounded_rectangle([W * 0.04, H * 0.22, W * 0.96, H * 0.92], int(W * 0.1), fill=(70, 74, 90, 255), outline=OUT, width=lw)
    d.ellipse([W * 0.28, H * 0.3, W * 0.72, H * 0.84], fill=(30, 32, 44, 255), outline=OUT, width=lw)
    d.ellipse([W * 0.38, H * 0.4, W * 0.62, H * 0.74], fill=(70, 130, 210, 255))
    d.ellipse([W * 0.44, H * 0.46, W * 0.52, H * 0.54], fill=(220, 240, 255, 255))
    d.rectangle([W * 0.78, H * 0.28, W * 0.9, H * 0.38], fill=(250, 220, 80, 255))


def _key(d, W, H):
    lw = _lw(W)
    d.ellipse([W * 0.3, 0, W * 0.7, H * 0.4], outline=(190, 150, 40, 255), width=lw * 2)
    d.rectangle([W * 0.46, H * 0.38, W * 0.56, H * 0.98], fill=(214, 172, 52, 255), outline=OUT, width=S)
    for y in (0.72, 0.88):
        d.rectangle([W * 0.56, H * y, W * 0.78, H * (y + 0.07)], fill=(214, 172, 52, 255), outline=OUT, width=S)


# الاسم: (وصف عربي للـ AI، النوع، الارتفاع كنسبة من طول الشخصية، العرض/الارتفاع، دالة الرسم، نقطة الإمساك (x,y) داخل الغرض)
PROPS: dict[str, dict] = {
    "phone": {"hint": "تليفون محمول (مكالمة، رسالة، تصفح)", "mode": "ear", "h": 0.13, "ar": 0.55, "draw": _phone, "grip": (0.5, 0.8)},
    "pizza": {"hint": "شريحة بيتزا (أكل، مطعم، جوع)", "mode": "eat", "h": 0.13, "ar": 1.0, "draw": _pizza, "grip": (0.5, 0.35)},
    "burger": {"hint": "برجر/ساندوتش (أكل سريع)", "mode": "eat", "h": 0.11, "ar": 1.1, "draw": _burger, "grip": (0.5, 0.7)},
    "coffee": {"hint": "كوباية قهوة أو شاي (مشروب ساخن)", "mode": "eat", "h": 0.13, "ar": 0.62, "draw": _coffee, "grip": (0.5, 0.7)},
    "bottle": {"hint": "إزازة مياه أو عصير (شرب)", "mode": "eat", "h": 0.15, "ar": 0.42, "draw": _bottle, "grip": (0.5, 0.65)},
    "ice_cream": {"hint": "آيس كريم", "mode": "eat", "h": 0.15, "ar": 0.55, "draw": _ice_cream, "grip": (0.5, 0.7)},
    "apple": {"hint": "تفاحة (أكل صحي، فاكهة)", "mode": "eat", "h": 0.09, "ar": 1.0, "draw": _apple, "grip": (0.5, 0.65)},
    "cake": {"hint": "تورتة (عيد ميلاد، احتفال)", "mode": "both", "h": 0.14, "ar": 1.1, "draw": _cake, "grip": (0.5, 0.85)},
    "book": {"hint": "كتاب (مذاكرة، قراءة، دراسة)", "mode": "both", "h": 0.15, "ar": 0.78, "draw": _book, "grip": (0.5, 0.8)},
    "newspaper": {"hint": "جريدة (أخبار، قراءة)", "mode": "both", "h": 0.2, "ar": 0.8, "draw": _newspaper, "grip": (0.5, 0.8)},
    "laptop": {"hint": "لابتوب (شغل، كمبيوتر، برمجة)", "mode": "both", "h": 0.14, "ar": 1.25, "draw": _laptop, "grip": (0.5, 0.85)},
    "camera": {"hint": "كاميرا (تصوير)", "mode": "both", "h": 0.1, "ar": 1.3, "draw": _camera, "grip": (0.5, 0.8)},
    "gift": {"hint": "علبة هدية (مفاجأة، عيد، هدية)", "mode": "both", "h": 0.14, "ar": 1.0, "draw": _gift, "grip": (0.5, 0.85)},
    "money": {"hint": "كومة فلوس (مال، رشوة، ثروة، دفع)", "mode": "hold", "h": 0.1, "ar": 1.3, "draw": _money, "grip": (0.5, 0.75)},
    "flowers": {"hint": "باقة ورد (اعتذار، حب، زيارة)", "mode": "hold", "h": 0.16, "ar": 0.8, "draw": _flowers, "grip": (0.5, 0.78)},
    "key": {"hint": "مفتاح (بيت، عربية، سر)", "mode": "hold", "h": 0.09, "ar": 0.5, "draw": _key, "grip": (0.5, 0.45)},
    "briefcase": {"hint": "شنطة/حقيبة شغل أو سفر", "mode": "carry", "h": 0.14, "ar": 1.2, "draw": _briefcase, "grip": (0.5, 0.1)},
    "shopping_bag": {"hint": "شنطة مشتريات (تسوق)", "mode": "carry", "h": 0.15, "ar": 0.85, "draw": _shopping_bag, "grip": (0.5, 0.1)},
    "umbrella": {"hint": "شمسية (مطر)", "mode": "umbrella", "h": 0.2, "ar": 2.6, "draw": _umbrella, "grip": (0.5, 0.97)},
    "microphone": {"hint": "ميكروفون (مذيع، غنا، خطبة)", "mode": "mic", "h": 0.12, "ar": 0.4, "draw": _microphone, "grip": (0.5, 0.85)},
}
PROP_NAMES = ["none"] + list(PROPS)
PROP_HINTS = {k: v["hint"] for k, v in PROPS.items()}
# بتتحط على المكتب لو الشخصية قاعدة ورا مكتب
_DESK_OK = {"pizza", "burger", "coffee", "bottle", "ice_cream", "apple", "cake", "book", "newspaper", "laptop", "camera", "gift", "money", "key"}


@lru_cache(maxsize=96)
def prop_image(name: str, height: int) -> Image.Image:
    spec = PROPS[name]
    h = max(8, int(height))
    w = max(6, int(h * spec["ar"]))
    big = Image.new("RGBA", (w * S, h * S), (0, 0, 0, 0))
    spec["draw"](ImageDraw.Draw(big), w * S, h * S)
    return big.resize((w, h), Image.Resampling.LANCZOS)


# ---------------------------------------------------------------- الإيد والدراع
def _fist(layer_d, x, y, r, skin, k=S):
    layer_d.ellipse([(x - r) * k, (y - r) * k, (x + r) * k, (y + r) * k], fill=skin + (255,), outline=OUT, width=max(k, int(r * k * 0.28)))


def _draw_arm(canvas: Image.Image, pts, width: float, sleeve, skin, fist_r: float) -> None:
    """دراع من كذا نقطة (كتف ← كوع ← إيد) بلون الكم، وإيد مقفولة في آخر نقطة. لو اتبعت نقطتين بس بيبقى دراع مستقيم."""
    pad = int(width + fist_r + 4)
    x0, y0 = int(min(p[0] for p in pts)) - pad, int(min(p[1] for p in pts)) - pad
    x1, y1 = int(max(p[0] for p in pts)) + pad, int(max(p[1] for p in pts)) + pad
    if x1 <= x0 or y1 <= y0:
        return
    k = 3
    tile = Image.new("RGBA", ((x1 - x0) * k, (y1 - y0) * k), (0, 0, 0, 0))
    d = ImageDraw.Draw(tile)
    q = [((p[0] - x0) * k, (p[1] - y0) * k) for p in pts]
    ow = int(width * k + 2 * k)
    for col, wd in ((OUT, ow), (sleeve + (255,), int(width * k))):
        d.line(q, fill=col, width=wd, joint="curve")
        for pt in q:
            d.ellipse([pt[0] - wd / 2, pt[1] - wd / 2, pt[0] + wd / 2, pt[1] + wd / 2], fill=col)
    _fist(d, q[-1][0] / k, q[-1][1] / k, fist_r, skin, k)
    tile = tile.resize((x1 - x0, y1 - y0), Image.Resampling.LANCZOS)
    canvas.paste(tile, (x0, y0), tile)


def _lerp(a, b, t):
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)


def _smooth(t):
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


def _eat_phase(t: float) -> float:
    """0 = الأكل في الإيد قدام الصدر، 1 = عند البق. دورة 2.6 ثانية."""
    c = t % 2.6
    if c < 1.3:
        return 0.0
    if c < 1.65:
        return _smooth((c - 1.3) / 0.35)
    if c < 2.0:
        return 1.0
    if c < 2.35:
        return 1.0 - _smooth((c - 2.0) / 0.35)
    return 0.0


def _sleeve_color(sprite: Image.Image, geom: dict) -> tuple:
    """لون الكم = أكتر لون (مش غامق ولا جلد) في منطقة الجذع، عشان يماشي الزي الحالي (حتى لو اتلوّن)."""
    sw, sh = sprite.size
    u = geom["unit"]
    mx, my = geom["mouth"]
    hy = geom["hand_r"][1]
    skin = geom["skin"]
    cnt: dict = {}
    for fx in (-0.14, -0.07, 0.07, 0.14):
        for k in range(6):
            x = int((mx + fx * u) * sw)
            y = int((my + (hy - my) * (0.25 + 0.1 * k)) * sh)
            if not (0 <= x < sw and 0 <= y < sh):
                continue
            r, g, b, a = sprite.getpixel((x, y))
            if a < 200 or r + g + b < 120 or abs(r - skin[0]) + abs(g - skin[1]) + abs(b - skin[2]) < 70:
                continue
            key = (r // 24, g // 24, b // 24)
            cnt.setdefault(key, []).append((r, g, b))
    if not cnt:
        return (120, 120, 130)
    best = max(cnt.values(), key=len)
    return tuple(sum(c[i] for c in best) // len(best) for i in range(3))


def mode_is_umb(spec) -> bool:
    return spec["mode"] == "umbrella"


def draw_prop(canvas: Image.Image, sprite: Image.Image, cx: int, cy: int, ch: dict, geom: dict, t: float,
              desk_top: int | None = None) -> None:
    """بيرسم غرض الشخصية على الكانفس. (cx, cy) = مكان لصق الـ sprite، desk_top = ارتفاع سطح المكتب لو قاعدة ورا مكتب."""
    name = ch.get("prop")
    spec = PROPS.get(name or "")
    if not spec:
        return
    sw, sh = sprite.size
    u = geom["unit"] * sh  # ارتفاع الشخصية بالبكسل
    skin = tuple(geom["skin"])
    sleeve = _sleeve_color(sprite, geom)

    def P(f):  # نسبة من الصورة → بكسل على الكانفس
        return (cx + f[0] * sw, cy + f[1] * sh)

    hand = P(geom["hand_r"])
    hand_l = P(geom["hand_l"])
    mouth, ear = P(geom["mouth"]), P(geom["ear_r"])
    head_top = cy + geom["head_top"] * sh
    face_x = mouth[0]
    scale = 1.0 if mode_is_umb(spec) else 1.3
    img = prop_image(name, spec["h"] * u * scale)
    iw, ih = img.size
    gx, gy = spec["grip"][0] * iw, spec["grip"][1] * ih
    arm_w, fist_r = max(4.0, u * 0.06), max(3.0, u * 0.042)
    mode = spec["mode"]
    action = ch.get("action", "idle")
    moving = action in ("walk", "run")
    talking = bool(ch.get("talking"))
    bob = math.sin(t * 9) * u * 0.008 if talking else 0.0

    def arm_path(target):
        sh_pt = (hand[0] - u * 0.04, mouth[1] + u * 0.13)  # الكتف
        elbow = (hand[0] + u * 0.03, (sh_pt[1] + hand[1]) / 2 + u * 0.02)
        return [sh_pt, elbow, target]

    def place(target, with_arm=True):
        px, py = int(target[0] - gx), int(target[1] - gy)
        if with_arm:
            _draw_arm(canvas, arm_path(target), arm_w, sleeve, skin, fist_r)
        canvas.paste(img, (px, py), img)
        if with_arm:  # الإيد فوق الغرض (ماسكاه)
            tile = Image.new("RGBA", (int(fist_r * 3), int(fist_r * 3)), (0, 0, 0, 0))
            _fist(ImageDraw.Draw(tile), fist_r * 1.5, fist_r * 1.5, fist_r, skin, 1)
            canvas.paste(tile, (int(target[0] - fist_r * 1.5), int(target[1] - fist_r * 1.5)), tile)

    on_desk = desk_top is not None and name in _DESK_OK and not moving
    if mode == "ear" and not moving:
        if talking:
            place((ear[0] + u * 0.03, ear[1] + u * 0.09 + bob))
        else:
            place((hand[0] - u * 0.09, hand[1] - u * 0.1))  # ماسكاه قدام الصدر وبيبص عليه
    elif mode == "eat" and not moving:
        low = (face_x + u * 0.16, desk_top - ih * 0.2) if on_desk else (hand[0] - u * 0.1, hand[1] - u * 0.07)
        k = _eat_phase(t)
        high = (face_x + u * 0.12, mouth[1] + u * 0.07)
        pos = _lerp(low, high, k)
        if on_desk and k < 0.05:  # على المكتب: الغرض بس من غير دراع وهو مرتاح
            px, py = int(low[0] - gx), int(low[1] - gy + ih * 0.2)
            canvas.paste(img, (px, py), img)
        else:
            place(pos)
    elif mode == "both" and not moving:
        if on_desk:
            canvas.paste(img, (int(face_x + u * 0.18 - iw / 2), int(desk_top - ih + u * 0.01)), img)
        else:
            mid = _lerp(hand, hand_l, 0.5)
            ctr = (mid[0], mid[1] - u * 0.09 + bob)
            px, py = int(ctr[0] - iw / 2), int(ctr[1] - ih * 0.5)
            half = max(iw / 2 * 0.9, u * 0.1)
            _draw_arm(canvas, [hand, (ctr[0] + half, ctr[1] + ih * 0.3)], arm_w, sleeve, skin, fist_r)
            _draw_arm(canvas, [hand_l, (ctr[0] - half, ctr[1] + ih * 0.3)], arm_w, sleeve, skin, fist_r)
            canvas.paste(img, (px, py), img)
            for sx in (-1, 1):
                tile = Image.new("RGBA", (int(fist_r * 3), int(fist_r * 3)), (0, 0, 0, 0))
                _fist(ImageDraw.Draw(tile), fist_r * 1.5, fist_r * 1.5, fist_r, skin, 1)
                canvas.paste(tile, (int(ctr[0] + sx * half - fist_r * 1.5), int(ctr[1] + ih * 0.3 - fist_r * 1.5)), tile)
    elif mode == "umbrella":
        img = prop_image(name, u * 0.2)
        iw, ih = img.size
        ctr_x = face_x + (hand[0] - face_x) * 0.35
        top_y = head_top - ih * 0.55
        bottom_y = top_y + ih
        hx = hand[0] + u * 0.02
        pole = Image.new("RGBA", (int(u * 0.06) + 4, int(hand[1] - bottom_y) + 4), (0, 0, 0, 0))
        ImageDraw.Draw(pole).rectangle([0, 0, pole.width - 1, pole.height - 1], fill=(60, 50, 60, 255))
        canvas.paste(pole, (int(hx - pole.width / 2), int(bottom_y - 2)), pole)
        _draw_arm(canvas, [hand, (hx, hand[1] - u * 0.03)], arm_w, sleeve, skin, fist_r)
        canvas.paste(img, (int(ctr_x - iw / 2), int(top_y)), img)
    elif mode == "mic":
        place((mouth[0] + u * 0.13, mouth[1] + u * 0.1 + bob))
    elif mode == "carry":
        target = (hand[0] + u * 0.01, hand[1] - u * 0.01 + (math.sin(t * 6) * u * 0.01 if moving else 0.0))
        canvas.paste(img, (int(target[0] - gx), int(target[1] - gy)), img)
        tile = Image.new("RGBA", (int(fist_r * 3), int(fist_r * 3)), (0, 0, 0, 0))
        _fist(ImageDraw.Draw(tile), fist_r * 1.5, fist_r * 1.5, fist_r, skin, 1)
        canvas.paste(tile, (int(target[0] - fist_r * 1.5), int(target[1] - fist_r * 1.5)), tile)
    else:  # hold / مشي: الغرض في الإيد من غير رفع الدراع
        target = (hand[0] - u * 0.02, hand[1] - u * 0.02 + (math.sin(t * 6) * u * 0.01 if moving else bob))
        canvas.paste(img, (int(target[0] - gx), int(target[1] - gy)), img)
        tile = Image.new("RGBA", (int(fist_r * 3), int(fist_r * 3)), (0, 0, 0, 0))
        _fist(ImageDraw.Draw(tile), fist_r * 1.5, fist_r * 1.5, fist_r, skin, 1)
        canvas.paste(tile, (int(target[0] - fist_r * 1.5), int(target[1] - fist_r * 1.5)), tile)


# ---------------------------------------------------------------- استنتاج الأغراض من التعليق (لو Gemini نسي يكتبها)
_KEYWORDS: list[tuple[str, str]] = [
    ("phone", r"تليفون|التليفون|موبايل|الموبايل|هاتف|مكالمة|بيتصل|يتصل|اتصل|بيكلم.{0,12}(?:تليفون|موبايل)|رسالة على|\bphone\b"),
    ("pizza", r"بيتزا|بيتزة"),
    ("burger", r"برجر|برغر|هامبرجر|ساندوتش|سندوتش|ساندويتش|شاورما|فطيرة"),
    ("ice_cream", r"آيس كريم|ايس كريم|جيلاتي|أيس كريم"),
    ("cake", r"تورتة|كيكة|عيد ميلاد"),
    ("apple", r"تفاحة|تفاح"),
    ("coffee", r"قهوة|كابتشينو|شاي|فنجان|نسكافيه"),
    ("bottle", r"إزازة|ازازة|زجاجة|مياه|عصير|بيشرب"),
    ("laptop", r"لابتوب|لاب توب|كمبيوتر|الكمبيوتر|حاسوب|برمج"),
    ("newspaper", r"جريدة|جرنال|صحيفة|الجرايد"),
    ("book", r"كتاب|الكتب|بيذاكر|يذاكر|مذاكرة|بيقرا|يقرأ"),
    ("camera", r"كاميرا|بيصور|تصوير|مصور"),
    ("microphone", r"ميكروفون|مايك|مذيع|بيغني|يغني"),
    ("umbrella", r"شمسية|مظلة|المطر|مطر|بتمطر"),
    ("flowers", r"ورد|بوكيه|باقة"),
    ("gift", r"هدية|هدايا|علبة هدية"),
    ("key", r"مفتاح|مفاتيح"),
    ("money", r"فلوس|الفلوس|مال|نقود|مليون|رشوة|كاش|دولار|جنيه|ثروة|دفع"),
    ("shopping_bag", r"تسوق|مشتريات|سوبر ماركت|سوبرماركت|المول"),
    ("briefcase", r"حقيبة|شنطة|الشنطة|سفر|مسافر"),
]


def infer_prop(text: str) -> str:
    """أول غرض متذكر في النص (ترتيب _KEYWORDS = الأولوية) أو none."""
    for name, rx in _KEYWORDS:
        if re.search(rx, text or ""):
            return name
    return "none"
