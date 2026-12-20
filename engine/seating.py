"""القعاد على الكراسي: sprite جالس بيتولد تلقائي من أي شخصية + كرسي افتراضي + مقاعد حقيقية للخلفيات (seats.json)."""
import json
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw

from engine import outfits

NON_HUMAN = ("car_", "bird_", "cat_", "dog_", "bear_", "panda", "pig_", "rabbit_", "frog_")
HIP = 0.60      # نسبة الخصر من ارتفاع الشخصية (من فوق)
LEG_SQUASH = 0.42


def is_humanoid(name: str) -> bool:
    return not name.startswith(NON_HUMAN)


@lru_cache(maxsize=16)
def make_sit_sprite(path_str: str, outfit: str = "") -> Image.Image:
    """نفس الـ canvas بالظبط (نفس الارتفاع) عشان مقياس الرسم ما يتغيرش: الجزء العلوي ثابت والرجلين مضغوطتين."""
    img = outfits.load_outfit_image(path_str, outfit)
    bbox = img.getchannel("A").getbbox()
    if not bbox:
        return img
    x0, y0, x1, y1 = bbox
    bh = y1 - y0
    cut = y0 + int(bh * HIP)
    upper = img.crop((0, y0, img.width, cut))
    lower = img.crop((0, cut, img.width, y1))
    new_lh = max(4, int(lower.height * LEG_SQUASH))
    lower = lower.resize((lower.width, new_lh), Image.Resampling.BILINEAR)
    out = Image.new("RGBA", img.size, (0, 0, 0, 0))
    total = upper.height + new_lh
    top = y1 - total  # الرجلين تفضل على نفس خط الأرض
    out.alpha_composite(upper, (0, top))
    out.alpha_composite(lower, (0, top + upper.height))
    return out


@lru_cache(maxsize=32)
def chair_prop(width: int, color=(122, 82, 52)) -> Image.Image:
    """كرسي أمامي بسيط (ظهر + مقعد + رجلين). width بالبكسل."""
    S = 3
    w, h = width * S, int(width * 1.55) * S
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    dark = tuple(int(c * 0.65) for c in color) + (255,)
    mid = color + (255,)
    light = tuple(min(255, int(c * 1.2)) for c in color) + (255,)
    # الرجلين
    lw = int(w * 0.07)
    for lx in (0.08, 0.85):
        d.rectangle([int(w * lx), int(h * 0.66), int(w * lx) + lw, h - 2], fill=dark)
    # المقعد
    d.rounded_rectangle([int(w * 0.04), int(h * 0.56), int(w * 0.96), int(h * 0.70)], int(w * 0.04), fill=mid, outline=dark, width=S)
    d.rectangle([int(w * 0.07), int(h * 0.56), int(w * 0.93), int(h * 0.59)], fill=light)
    # الضهر (بيبان من ورا الشخصية، فبنرسمه كامل)
    d.rounded_rectangle([int(w * 0.10), int(h * 0.02), int(w * 0.90), int(h * 0.58)], int(w * 0.06), fill=mid, outline=dark, width=S)
    for k in range(1, 4):
        yy = int(h * (0.02 + 0.14 * k))
        d.line([int(w * 0.14), yy, int(w * 0.86), yy], fill=dark, width=S)
    return im.resize((width, h // S), Image.Resampling.LANCZOS)


@lru_cache(maxsize=8)
def _load_seats(assets_dir: str) -> dict:
    p = Path(assets_dir) / "backgrounds" / "seats.json"
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def seats_for(assets_dir: str, bg_name: str) -> list[dict]:
    return list(_load_seats(str(assets_dir)).get(bg_name, []))


def assign_seats(seats: list[dict], characters: list[dict], canvas_w: int, bg_w_scaled: float) -> dict[int, dict]:
    """بيوزع الشخصيات القاعدة على أقرب مقعد (حسب left/center/right). بيرجع {index: seat}."""
    want = {"left": 0.22, "center": 0.5, "right": 0.78, "left_to_center": 0.42}
    res, used = {}, set()
    if not seats:
        return res
    sitters = [i for i, c in enumerate(characters) if c.get("action") == "sit"]
    for i in sorted(sitters, key=lambda k: want.get(characters[k].get("position"), 0.5)):
        tx = want.get(characters[i].get("position"), 0.5)
        best = min((s for j, s in enumerate(seats) if j not in used),
                   key=lambda s: abs(s["x"] / 1600 - tx), default=None)
        if best is None:
            break
        used.add(seats.index(best))
        res[i] = best
    return res


DESK_BG_WORDS = ("class", "school", "office", "meeting", "interrogation", "court", "police", "lab", "restaurant",
                 "kitchen", "cafe", "library", "study", "exam", "board", "studio", "newsroom", "pharmacy", "bank")
_CHAIR_COLORS = [(122, 82, 52), (52, 92, 150), (150, 56, 52), (60, 120, 84), (96, 96, 108)]


def chair_color(bg_name: str):
    return _CHAIR_COLORS[sum(map(ord, bg_name)) % len(_CHAIR_COLORS)]


def wants_desk(bg_name: str) -> bool:
    n = bg_name.lower()
    return any(k in n for k in DESK_BG_WORDS)


@lru_cache(maxsize=32)
def desk_prop(width: int, height: int) -> Image.Image:
    """مكتب/تَختة أمامية (سطح + واجهة) بتغطي رجلين الشخصية القاعدة."""
    S = 2
    w, h = width * S, height * S
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    top_h = max(6, int(h * 0.16))
    d.rounded_rectangle([0, 0, w - 1, top_h], int(top_h * 0.4), fill=(196, 150, 96, 255), outline=(110, 76, 44, 255), width=S)
    d.rectangle([S * 2, top_h * 0.5, w - S * 2, top_h * 0.5 + S], fill=(222, 182, 128, 255))
    d.rectangle([int(w * 0.04), top_h, int(w * 0.96), int(h * 0.86)], fill=(150, 106, 64, 255), outline=(100, 68, 40, 255), width=S)
    d.rectangle([int(w * 0.10), int(h * 0.86), int(w * 0.16), h - 1], fill=(100, 68, 40, 255))
    d.rectangle([int(w * 0.84), int(h * 0.86), int(w * 0.90), h - 1], fill=(100, 68, 40, 255))
    return im.resize((width, height), Image.Resampling.LANCZOS)
