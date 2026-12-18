"""
إدارة الأصول: استيراد (صور/صوت/ZIP) + توليد تلقائي للأصول الناقصة.

الهيكل:
  assets/backgrounds/<name>.png
  assets/characters/<name>/<emotion>.png   (neutral, talk, shock, happy, sad, angry, walk_1, walk_2 ...)
  assets/sfx/<name>.mp3
الأصول المولّدة تلقائياً بتتعلّم بملف .auto جوه فولدر الشخصية، فمش بنلمس أي شخصية رفعتها بنفسك.
"""
import hashlib
import colorsys
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

from PIL import Image, ImageDraw

KINDS = {  # اختصارات الكابشن -> اسم الفولدر
    "bg": "backgrounds", "background": "backgrounds", "خلفية": "backgrounds",
    "char": "characters", "character": "characters", "شخصية": "characters",
    "sfx": "sfx", "صوت": "sfx",
}
IMG_EXT = {".png", ".jpg", ".jpeg", ".webp"}
AUDIO_EXT = {".mp3", ".wav", ".ogg", ".m4a", ".opus", ".aac"}
MAX_BG_W = 1920
MAX_CHAR_H = 900
ZIP_MAX_FILES = 500
ZIP_MAX_BYTES = 200 * 1024 * 1024


# ------------------------------------------------------------ helpers
def safe_name(s: str) -> str | None:
    """يمنع path traversal ويسمح بحروف/أرقام/_/- (العربي مسموح)."""
    s = re.sub(r"[^\w\-]+", "_", (s or "").strip(), flags=re.UNICODE).strip("_")
    return s[:60] or None


def scan_assets(assets_dir: str) -> dict:
    root = Path(assets_dir)
    bgs = sorted(p.stem for p in (root / "backgrounds").glob("*.png"))
    sfx = sorted(p.stem for p in (root / "sfx").glob("*.mp3"))
    chars = {}
    for d in sorted((root / "characters").glob("*")) if (root / "characters").exists() else []:
        if d.is_dir():
            chars[d.name] = sorted(p.stem for p in d.glob("*.png"))
    return {"backgrounds": bgs, "characters": chars, "sfx": sfx}


def assets_prompt_hint(assets_dir: str) -> str:
    """نص تحطه في برومبت Gemini عشان يختار أسماء أصول موجودة فعلاً."""
    a = scan_assets(assets_dir)
    return (
        f"الخلفيات المتاحة: {', '.join(a['backgrounds']) or 'لا يوجد'}\n"
        f"الشخصيات المتاحة: {', '.join(a['characters']) or 'لا يوجد'}\n"
        f"المؤثرات المتاحة: {', '.join(a['sfx']) or 'لا يوجد'}"
    )


def parse_caption(caption: str) -> tuple[str, str, str] | None:
    """
    'bg forest' -> ('backgrounds','forest','')
    'char hero shock' -> ('characters','hero','shock')
    'sfx boom' -> ('sfx','boom','')
    """
    parts = (caption or "").replace("/", " ").split()
    if len(parts) < 2 or parts[0].lower() not in KINDS:
        return None
    kind = KINDS[parts[0].lower()]
    name = safe_name(parts[1])
    if not name:
        return None
    emotion = safe_name(parts[2]) if len(parts) > 2 else "neutral"
    return kind, name, emotion or "neutral"


# ------------------------------------------------------------ import
def import_image(assets_dir: str, src: str, kind: str, name: str, emotion: str = "neutral") -> Path:
    img = Image.open(src)
    if kind == "backgrounds":
        img = img.convert("RGB")
        if img.width > MAX_BG_W:
            img = img.resize((MAX_BG_W, int(img.height * MAX_BG_W / img.width)), Image.Resampling.LANCZOS)
        dest = Path(assets_dir) / "backgrounds" / f"{name}.png"
    elif kind == "characters":
        img = img.convert("RGBA")
        bbox = img.getchannel("A").getbbox()  # قص الحواف الشفافة (يضبط موقع الشخصية على الأرض)
        if bbox:
            img = img.crop(bbox)
        if img.height > MAX_CHAR_H:
            img = img.resize((int(img.width * MAX_CHAR_H / img.height), MAX_CHAR_H), Image.Resampling.LANCZOS)
        folder = Path(assets_dir) / "characters" / name
        dest = folder / f"{emotion}.png"
        (folder / ".auto").unlink(missing_ok=True)  # الشخصية بقت يدوية
    else:
        raise ValueError("kind لازم يكون backgrounds أو characters")
    dest.parent.mkdir(parents=True, exist_ok=True)
    img.save(dest, "PNG", optimize=True)
    return dest


def import_audio(assets_dir: str, src: str, name: str) -> Path:
    dest = Path(assets_dir) / "sfx" / f"{name}.mp3"
    dest.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-i", src, "-vn", "-ac", "1", "-b:a", "96k", str(dest)],
        check=True,
    )
    return dest


def import_zip(assets_dir: str, zip_path: str) -> dict:
    """
    يفك ZIP فيه فولدرات backgrounds/ و characters/<name>/ و sfx/ (في أي عمق).
    فيه حماية من zip-slip و zip-bomb.
    """
    counts = {"backgrounds": 0, "characters": 0, "sfx": 0, "skipped": 0}
    with zipfile.ZipFile(zip_path) as zf:
        infos = [i for i in zf.infolist() if not i.is_dir() and "__MACOSX" not in i.filename]
        if len(infos) > ZIP_MAX_FILES or sum(i.file_size for i in infos) > ZIP_MAX_BYTES:
            raise ValueError("الـ ZIP كبير زيادة (الحد 500 ملف / 200MB)")
        with tempfile.TemporaryDirectory() as tmp:
            for info in infos:
                parts = [p for p in Path(info.filename).parts if p not in ("", ".", "..")]
                root_i = next((i for i, p in enumerate(parts) if p.lower() in ("backgrounds", "characters", "sfx")), None)
                ext = Path(parts[-1]).suffix.lower() if parts else ""
                if root_i is None or root_i >= len(parts) - 1:
                    counts["skipped"] += 1
                    continue
                kind = parts[root_i].lower()
                rest = parts[root_i + 1:]
                tmp_file = Path(tmp) / "item"
                try:
                    with zf.open(info) as src, open(tmp_file, "wb") as out:
                        shutil.copyfileobj(src, out)
                    if kind == "backgrounds" and ext in IMG_EXT and len(rest) == 1:
                        import_image(assets_dir, str(tmp_file), kind, safe_name(Path(rest[0]).stem))
                    elif kind == "characters" and ext in IMG_EXT and len(rest) == 2:
                        import_image(assets_dir, str(tmp_file), kind, safe_name(rest[0]), safe_name(Path(rest[1]).stem))
                    elif kind == "sfx" and ext in AUDIO_EXT and len(rest) == 1:
                        import_audio(assets_dir, str(tmp_file), safe_name(Path(rest[0]).stem))
                    else:
                        counts["skipped"] += 1
                        continue
                    counts[kind] += 1
                except Exception:  # noqa: BLE001
                    counts["skipped"] += 1
                finally:
                    tmp_file.unlink(missing_ok=True)
    return counts


def delete_asset(assets_dir: str, kind: str, name: str, emotion: str = "") -> bool:
    root = Path(assets_dir)
    if kind == "backgrounds":
        p = root / "backgrounds" / f"{name}.png"
    elif kind == "sfx":
        p = root / "sfx" / f"{name}.mp3"
    elif kind == "characters":
        p = root / "characters" / name / (f"{emotion}.png" if emotion else "")
        if not emotion:
            if p.exists():
                shutil.rmtree(p)
                return True
            return False
    else:
        return False
    if p.exists():
        p.unlink()
        return True
    return False


# ------------------------------------------------------------ توليد تلقائي
def _hue(name: str) -> float:
    return int(hashlib.md5(name.encode("utf-8")).hexdigest()[:8], 16) % 360 / 360


def _rgb(h: float, s: float, v: float) -> tuple[int, int, int]:
    r, g, b = colorsys.hsv_to_rgb(h % 1.0, s, v)
    return int(r * 255), int(g * 255), int(b * 255)


def generate_background(dest: Path, name: str, size=(1600, 900)) -> None:
    w, h = size
    night = any(k in name.lower() for k in ("night", "dark", "space")) or "ليل" in name
    hue = _hue(name)
    top = _rgb(hue, 0.55, 0.25 if night else 0.95)
    bottom = _rgb(hue + 0.06, 0.30, 0.45 if night else 1.0)
    img = Image.new("RGB", size)
    d = ImageDraw.Draw(img)
    for y in range(h):
        t = y / h
        d.line([(0, y), (w, y)], fill=tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3)))
    d.ellipse([w * 0.78, h * 0.10, w * 0.78 + 130, h * 0.10 + 130],
              fill=(240, 240, 220) if night else (255, 235, 140))
    d.ellipse([-200, h * 0.60, w * 0.55, h * 1.3], fill=_rgb(hue + 0.30, 0.45, 0.45 if night else 0.70))
    d.ellipse([w * 0.35, h * 0.66, w * 1.3, h * 1.4], fill=_rgb(hue + 0.33, 0.50, 0.38 if night else 0.62))
    d.rectangle([0, h * 0.86, w, h], fill=_rgb(hue + 0.30, 0.40, 0.28 if night else 0.45))
    dest.parent.mkdir(parents=True, exist_ok=True)
    img.save(dest, "PNG", optimize=True)


def generate_character(dest: Path, name: str, emotion: str) -> None:
    W, H = 320, 560
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    hue = _hue(name)
    shirt, pants = _rgb(hue, 0.65, 0.85), _rgb(hue + 0.55, 0.50, 0.45)
    skin, ink = (255, 214, 170), (30, 30, 40)

    step = {"walk_1": 28, "walk_2": -28}.get(emotion, 0)
    d.rounded_rectangle([105 - step, 420, 150 - step, 545], 14, fill=pants, outline=ink, width=4)
    d.rounded_rectangle([170 + step, 420, 215 + step, 545], 14, fill=pants, outline=ink, width=4)
    d.rounded_rectangle([80, 235, 240, 440], 40, fill=shirt, outline=ink, width=5)
    up = emotion in ("shock", "happy")
    d.line([(85, 270), (35, 200 if up else 380)], fill=skin, width=26)
    d.line([(235, 270), (285, 200 if up else 380)], fill=skin, width=26)
    d.ellipse([55, 35, 265, 245], fill=skin, outline=ink, width=5)

    cx, ey = 160, 130
    if emotion == "shock":
        for ex in (115, 205):
            d.ellipse([ex - 24, ey - 24, ex + 24, ey + 24], fill="white", outline=ink, width=4)
            d.ellipse([ex - 6, ey - 6, ex + 6, ey + 6], fill=ink)
        d.ellipse([cx - 22, 175, cx + 22, 225], fill=(120, 30, 40), outline=ink, width=4)
    elif emotion == "happy":
        for ex in (115, 205):
            d.arc([ex - 20, ey - 14, ex + 20, ey + 22], 200, 340, fill=ink, width=5)
        d.chord([cx - 45, 160, cx + 45, 225], 0, 180, fill=(120, 30, 40), outline=ink, width=4)
    else:
        for ex in (115, 205):
            d.ellipse([ex - 12, ey - 12, ex + 12, ey + 12], fill=ink)
        if emotion == "sad":
            d.line([(95, 112), (130, 96)], fill=ink, width=5)
            d.line([(225, 112), (190, 96)], fill=ink, width=5)
            d.arc([cx - 35, 190, cx + 35, 235], 200, 340, fill=ink, width=5)
        elif emotion == "angry":
            d.line([(92, 105), (135, 120)], fill=ink, width=6)
            d.line([(228, 105), (185, 120)], fill=ink, width=6)
            d.line([(cx - 32, 205), (cx + 32, 205)], fill=ink, width=6)
        elif emotion == "thinking":
            d.line([(190, 95), (228, 86)], fill=ink, width=5)
            d.line([(cx - 20, 208), (cx + 25, 200)], fill=ink, width=5)
        elif emotion == "talk":
            d.ellipse([cx - 28, 182, cx + 28, 222], fill=(120, 30, 40), outline=ink, width=4)
        else:
            d.line([(cx - 28, 205), (cx + 28, 205)], fill=ink, width=5)

    dest.parent.mkdir(parents=True, exist_ok=True)
    img.save(dest, "PNG", optimize=True)


def ensure_scene_assets(scenes: list[dict], assets_dir: str) -> list[str]:
    """
    يولّد أي خلفية/شخصية ناقصة مذكورة في السيناريو، ويرجّع قايمة اللي اتولّد.
    مش بيلمس شخصية رفعتها بنفسك (إلا لو ناقصها neutral.png بالكامل).
    """
    root = Path(assets_dir)
    made: list[str] = []
    need_emotions: dict[str, set[str]] = {}

    for sc in scenes:
        bg = safe_name(sc.get("background") or "bg_room") or "bg_room"
        bg_path = root / "backgrounds" / f"{bg}.png"
        if not bg_path.exists():
            generate_background(bg_path, bg)
            made.append(f"bg/{bg}")

        for ch in sc.get("characters", []):
            cname = safe_name(ch.get("name") or "hero") or "hero"
            emos = need_emotions.setdefault(cname, {"neutral"})
            emos.add(safe_name(ch.get("emotion") or "neutral") or "neutral")
            if ch.get("talking"):
                emos.add("talk")
            if ch.get("action") == "walk":
                emos.update({"walk_1", "walk_2"})

    for cname, emos in need_emotions.items():
        folder = root / "characters" / cname
        auto = (folder / ".auto").exists() or not (folder / "neutral.png").exists()
        if not auto:
            continue
        for emo in sorted(emos):
            p = folder / f"{emo}.png"
            if not p.exists():
                generate_character(p, cname, emo)
                made.append(f"char/{cname}/{emo}")
        (folder / ".auto").touch()
    return made
