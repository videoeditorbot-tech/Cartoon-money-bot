"""
الصورة المصغرة (Thumbnail) — بسيطة وواضحة:
  • عنصر بصري واحد كبير: الشخصية بتعبير صدمة/غضب (بحدود بيضاء عشان تبان في الصغير).
  • كلمة أو كلمتين بخط كبير جداً وواضح (أصفر بحد أسود) بدل جملة.
  • خلفية من أكتر مشهد درامي في القصة، مع تظليل جنب النص.
المقاس 1280x720 JPEG وأقل من 2MB (حد يوتيوب). THUMBNAIL=false لإيقافه.
"""
from __future__ import annotations

import os
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

from engine.renderer import _get_font, _load_background, _shape, resolve_character_sprite

_EMOTION_SCORE = {"shock": 4, "angry": 3, "sad": 2, "thinking": 1, "happy": 1}
_STRIKING = ("shock", "angry", "sad")
YT_LIMIT_BYTES = 1_900_000  # حد يوتيوب 2MB


def thumbnail_enabled() -> bool:
    return os.environ.get("THUMBNAIL", "true").strip().lower() not in ("0", "false", "off", "no")


def pick_thumbnail_scene(scenes: list[dict]) -> dict | None:
    """أكتر مشهد درامي في أول 70% من القصة (قبل الكشف النهائي): تعبير قوي + شخصية واحدة أو اتنين."""
    if not scenes:
        return None
    pool = scenes[: max(3, int(len(scenes) * 0.7))]
    best, best_score = None, -1.0
    for idx, sc in enumerate(pool):
        if sc.get("background") == "bg_countdown":
            continue
        chars = sc.get("characters") or []
        if not chars or len(chars) > 2:
            continue
        score = max((_EMOTION_SCORE.get(c.get("emotion"), 0) for c in chars), default=0)
        score += 0.5 if sc.get("camera") == "snap_zoom_face" else 0
        score -= idx * 0.01  # تفضيل بسيط للأقرب للبداية لو التساوي
        if score > best_score:
            best, best_score = sc, score
    return best or pool[0]


def _fit_lines(draw: ImageDraw.ImageDraw, lines: list[str], assets_dir: str, max_w: int, max_h: int):
    for size in range(260, 60, -8):
        font = _get_font(assets_dir, size)
        shaped = [_shape(l) for l in lines]
        boxes = [draw.textbbox((0, 0), t, font=font, stroke_width=max(6, size // 14)) for t in shaped]
        widths = [b[2] - b[0] for b in boxes]
        heights = [b[3] - b[1] for b in boxes]
        gap = int(size * 0.12)
        total_h = sum(heights) + gap * (len(lines) - 1)
        if max(widths) <= max_w and total_h <= max_h:
            return font, shaped, boxes, size, gap
    font = _get_font(assets_dir, 60)
    shaped = [_shape(l) for l in lines]
    boxes = [draw.textbbox((0, 0), t, font=font) for t in shaped]
    return font, shaped, boxes, 60, 8


def _outline(sprite: Image.Image, color=(255, 255, 255), grow: int = 14) -> Image.Image:
    """حد خارجي حوالين الشخصية (stroke) عشان تفصل عن الخلفية حتى في الحجم الصغير."""
    alpha = sprite.getchannel("A")
    big = alpha.filter(ImageFilter.MaxFilter(grow * 2 + 1))
    glow = Image.new("RGBA", sprite.size, color + (255,))
    glow.putalpha(big)
    out = Image.new("RGBA", sprite.size, (0, 0, 0, 0))
    out.alpha_composite(glow)
    out.alpha_composite(sprite)
    return out


def make_thumbnail(scenes: list[dict], title: str, assets_dir: str, out_path: str,
                   text: str | None = None, size: tuple[int, int] = (1280, 720)) -> str | None:
    scene = pick_thumbnail_scene(scenes)
    if not scene:
        return None
    w, h = size
    assets_p = Path(assets_dir)

    # ---- الخلفية (محسّنة الألوان) + تظليل ناحية النص
    bg_big = _load_background(str(assets_p / "backgrounds" / f"{scene.get('background', 'bg_room')}.png"), w, h)
    ox, oy = (bg_big.width - w) // 2, (bg_big.height - h) // 2
    canvas = bg_big.crop((ox, oy, ox + w, oy + h))
    canvas = ImageEnhance.Color(canvas).enhance(1.35)
    canvas = ImageEnhance.Contrast(canvas).enhance(1.2)
    shade = Image.new("L", (w, h), 0)
    sd = ImageDraw.Draw(shade)
    for x in range(int(w * 0.62)):  # تدرّج من اليسار (غامق) لنص الصورة
        sd.line([(x, 0), (x, h)], fill=int(150 * (1 - x / (w * 0.62))))
    canvas = Image.composite(Image.new("RGB", (w, h), (0, 0, 0)), canvas, shade).convert("RGBA")

    # ---- الشخصية الرئيسية بتعبير قوي، كبيرة على اليمين
    chars = scene.get("characters") or []
    hero = max(chars, key=lambda c: _EMOTION_SCORE.get(c.get("emotion"), 0)) if chars else None
    if hero:
        emotion = hero.get("emotion") if hero.get("emotion") in _STRIKING else "shock"
        name = hero.get("name", "hero")
        if not (assets_p / "characters" / name / f"{emotion}.png").exists():
            emotion = hero.get("emotion", "neutral")
        sprite = resolve_character_sprite(assets_p, name, emotion, "idle", 0, 12, int(h * 0.95))
        sprite = _outline(sprite.copy(), grow=max(8, h // 50))
        sx = int(w * 0.72) - sprite.width // 2
        sy = h - sprite.height + int(h * 0.03)
        canvas.alpha_composite(sprite, (max(-sprite.width // 4, sx), sy))

    # ---- النص الكبير (كلمة أو كلمتين)
    label = (text or "").strip() or " ".join((title or "").split()[:2])
    words = label.split()
    lines = words if (1 < len(words) <= 3 and len(label) > 9) else [label]
    draw = ImageDraw.Draw(canvas)
    font, shaped, boxes, fsize, gap = _fit_lines(draw, lines, str(assets_dir), int(w * 0.54), int(h * 0.78))
    total_h = sum(b[3] - b[1] for b in boxes) + gap * (len(lines) - 1)
    y = (h - total_h) // 2
    sw = max(6, fsize // 14)
    x_center = int(w * 0.28)
    colors = [(255, 221, 0), (255, 255, 255), (255, 221, 0)]
    for i, (t, b) in enumerate(zip(shaped, boxes)):
        tw, th = b[2] - b[0], b[3] - b[1]
        draw.text((x_center - tw // 2 - b[0], y - b[1]), t, font=font,
                  fill=colors[i % len(colors)], stroke_width=sw, stroke_fill=(0, 0, 0))
        y += th + gap

    # ---- حفظ JPEG تحت 2MB
    out = canvas.convert("RGB")
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    for q in (92, 88, 82, 76, 70, 62):
        out.save(out_path, "JPEG", quality=q, optimize=True)
        if Path(out_path).stat().st_size <= YT_LIMIT_BYTES:
            break
    return out_path
