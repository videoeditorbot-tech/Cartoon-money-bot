import json
import math
import os
import re
from collections import Counter

from google import genai
from google.genai import types

from engine.assets_manager import safe_name, scan_assets
from engine.outfits import OUTFIT_HINTS, OUTFIT_NAMES, can_wear
from engine.props import PROP_HINTS, PROP_NAMES, infer_prop
from engine.scene_objects import BG_HAS, OBJECT_HINTS, OBJECT_NAMES, OBJECT_POSITIONS, infer_object
from engine.seating import is_humanoid


def _thinking_off(model_name: str) -> dict:
    """gemini-2.5-flash بيستخدم 'تفكير' بيبطّأ الرد جداً؛ نقفله عشان السيناريو JSON منظّم أصلاً."""
    if "2.5-flash" in model_name and "lite" not in model_name and hasattr(types, "ThinkingConfig"):
        return {"thinking_config": types.ThinkingConfig(thinking_budget=0)}
    return {}


def _normalize_model(name: str) -> str:
    """ينضّف اسم الموديل: بيشيل المسافات/الكوتيشن و 'models/' ويحوّل 'Gemini 3.5 Flash-Lite' إلى 'gemini-3.5-flash-lite'."""
    n = (name or "").strip().strip("\"'`").strip().lower()
    n = re.sub(r"\s+", "-", n)
    if n.startswith("models/"):
        n = n[len("models/"):]
    return re.sub(r"[^a-z0-9._-]", "", n)


DEFAULT_MODEL = "gemini-3.8-flash"
DEFAULT_FALLBACKS = "gemini-3.6-flash,gemini-3.5-flash-lite"  # بدون أسماء -latest (بترجع 404 على بعض الإصدارات)


def model_chain() -> list[str]:
    """الموديل الأساسي ثم البدائل (لو الأساسي مضغوط). غيّرهم بـ GEMINI_MODEL و GEMINI_FALLBACK_MODELS (مفصولين بفاصلة)."""
    main = _normalize_model(os.environ.get("GEMINI_MODEL", "")) or DEFAULT_MODEL
    fb_raw = os.environ.get("GEMINI_FALLBACK_MODELS") or DEFAULT_FALLBACKS
    out = [main]
    for m in fb_raw.split(","):
        m = _normalize_model(m)
        if m and m not in out:
            out.append(m)
    return out


def pick_model(attempt: int) -> str:
    chain = model_chain()
    return chain[min(attempt // 2, len(chain) - 1)]  # محاولتين على كل موديل


_BAD_MODEL_PARTS = ("image", "tts", "audio", "live", "embedding", "vision", "robotics", "computer", "native",
                    "dialog", "aqa", "imagen", "veo", "-latest", "learnlm", "exp", "customtools", "gemma", "-pro")


def discover_models() -> list[str]:
    """يسأل Google عن الموديلات المتاحة فعلاً على المفتاح (generateContent) ويرتّبها: مستقر قبل preview، flash قبل lite، الأحدث أولاً."""
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        return []
    client = genai.Client(api_key=api_key)
    names: list[str] = []
    for m in client.models.list():
        name = (getattr(m, "name", "") or "").replace("models/", "")
        actions = getattr(m, "supported_actions", None) or getattr(m, "supported_generation_methods", None) or []
        if actions and "generateContent" not in actions:
            continue
        if not re.match(r"^gemini-\d", name) or any(b in name for b in _BAD_MODEL_PARTS):
            continue
        names.append(name)

    def key(n: str):
        ver = re.match(r"gemini-(\d+(?:\.\d+)?)", n)
        return ("preview" in n, "lite" in n, -(float(ver.group(1)) if ver else 0), n)

    return sorted(set(names), key=key)


def classify_gemini_error(e: Exception) -> tuple[str, str]:
    """يرجّع (نوع, وصف قصير بالعربي). النوع: fatal (وقّف) | model (بدّل الموديل) | quick (جرّب تاني بسرعة) | backoff (استنى)."""
    code = getattr(e, "code", None) or getattr(e, "status_code", None)
    msg = str(e)
    if code in (401, 403) or "API key" in msg and "invalid" in msg.lower():
        return "fatal", f"مفتاح GEMINI_API_KEY مش شغال أو مش مسموح ({code})"
    if code == 404:
        return "model", "الموديل مش متاح"
    if code == 400 and ("model" in msg.lower() and ("disallowed" in msg.lower() or "invalid url" in msg.lower())):
        return "model", "اسم الموديل غير صالح"
    if code == 400:
        return "fatal", f"طلب غير صالح (400): {msg[:160]}"
    if code == 429:
        return "backoff", "تجاوز حد الاستخدام (429)"
    if code in (500, 502, 503, 504):
        return "backoff", f"الخدمة مضغوطة ({code})"
    if isinstance(e, (ValueError, json.JSONDecodeError)):
        return "quick", f"رد غير صالح: {msg[:80]}"
    return "backoff", f"{type(e).__name__}: {msg[:100]}"

ALLOWED_EMOTIONS = ["neutral", "talk", "happy", "sad", "shock", "angry", "thinking"]
ALLOWED_ACTIONS = ["idle", "walk", "run", "idle_shake", "pop_in", "sit"]
ALLOWED_CAMERAS = ["static", "zoom_in_slow", "snap_zoom_face", "pan_right", "pan_left"]
ALLOWED_POSITIONS = ["left", "center", "right", "left_to_center"]
ALLOWED_OUTFITS = OUTFIT_NAMES
ALLOWED_PROPS = PROP_NAMES
ALLOWED_OBJECTS = OBJECT_NAMES


def get_response_schema() -> dict:
    """Schema كـ dict عادي (أضمن من بناء types.Schema يدوياً) مع enum لتقييد القيم."""
    character = {
        "type": "OBJECT",
        "properties": {
            "name": {"type": "STRING"},
            "position": {"type": "STRING", "enum": ALLOWED_POSITIONS},
            "action": {"type": "STRING", "enum": ALLOWED_ACTIONS},
            "emotion": {"type": "STRING", "enum": ALLOWED_EMOTIONS},
            "talking": {"type": "BOOLEAN"},
            "head_number": {"type": "STRING"},  # رقم يظهر فوق راس الشخصية (أرقام إنجليزية فقط) أو ""
            "outfit": {"type": "STRING", "enum": ALLOWED_OUTFITS},  # زي الشخصية في المشهد
            "prop": {"type": "STRING", "enum": ALLOWED_PROPS},  # غرض في إيد الشخصية/قدامها (تليفون، بيتزا...) أو none
        },
        "required": ["name", "position", "action", "emotion", "talking", "outfit", "prop"],
    }
    scene = {
        "type": "OBJECT",
        "properties": {
            "id": {"type": "INTEGER"},
            "background": {"type": "STRING"},
            "camera": {"type": "STRING", "enum": ALLOWED_CAMERAS},
            "duration_hint": {"type": "INTEGER"},
            "sfx": {"type": "STRING"},
            "vehicle": {"type": "STRING"},  # "sports_car" = أول شخصية سايقة عربية رياضية (من غير enum: Gemini بيرفض قيمة فاضية فيه)
            "narration": {"type": "STRING"},
            "characters": {"type": "ARRAY", "items": character},
            "objects": {"type": "ARRAY", "items": {  # أغراض كبيرة في المشهد (تلاجة، غسالة، تلفزيون...) أو قايمة فاضية
                "type": "OBJECT",
                "properties": {
                    "name": {"type": "STRING", "enum": ALLOWED_OBJECTS},
                    "position": {"type": "STRING", "enum": OBJECT_POSITIONS},
                    "active": {"type": "BOOLEAN"},
                },
                "required": ["name", "position", "active"],
            }},
            "on_screen_text": {"type": "STRING"},
        },
        "required": ["id", "background", "camera", "duration_hint", "sfx",
                     "narration", "characters", "objects", "on_screen_text"],
    }
    return {
        "type": "OBJECT",
        "properties": {
            "title": {"type": "STRING"},
            "summary": {"type": "STRING"},
            "scenes": {"type": "ARRAY", "items": scene},
        },
        "required": ["title", "summary", "scenes"],
    }


_DIGIT_MAP = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


def _clean_head_number(v) -> str:
    """رقم فوق الراس: أرقام إنجليزية فقط (يحوّل الأرقام العربية/الفارسية)، بحد أقصى 12 رقم.
    بيشيل الأصفار الزيادة على الشمال (00000150 → 150) لأن Gemini كان بيحشي الرقم لـ 8 خانات؛ والصفر لوحده "0" بيفضل."""
    d = re.sub(r"\D", "", str(v or "").translate(_DIGIT_MAP))
    if d:
        d = d.lstrip("0") or "0"
    return d[:12]


_NUM_WORD = r"(?:ارقام|أرقام|الارقام|الأرقام|رقم|الرقم|numbers?)"
_HEAD_WORD = r"(?:فوق|على|أعلى|اعلى|above)\s*(?:ال)?(?:راس|رأس|دماغ|رؤوس|روس|head)"


def head_numbers_enabled(topic: str) -> bool:
    """
    الأرقام فوق الرؤوس مش بتظهر إلا في الحلقة اللي فكرتها بتطلبها صراحة
    (مثلاً: "كل واحد بيظهر فوق دماغه رقم"). HEAD_NUMBERS=never لإيقافها دايماً، always لتفعيلها دايماً.
    """
    mode = os.environ.get("HEAD_NUMBERS", "auto").strip().lower()
    if mode in ("never", "off", "false", "0"):
        return False
    if mode in ("always", "on", "true", "1"):
        return True
    t = topic or ""
    return bool(
        re.search(_NUM_WORD + r".{0,60}" + _HEAD_WORD, t, re.S)
        or re.search(_HEAD_WORD + r".{0,60}" + _NUM_WORD, t, re.S)
    )


def short_title(t: str, limit: int = 60) -> str:
    """عنوان قصير ومباشر يظهر كامل على الموبايل (نصيحة يوتيوب: 50–60 حرف)."""
    t = re.sub(r"\s+", " ", (t or "").strip().strip("\"'«»“”"))
    if len(t) <= limit:
        return t
    cut = t[:limit]
    if " " in cut[limit // 2:]:
        cut = cut[:cut.rfind(" ")]
    return cut.rstrip(" ،,:;-–—؟?!.") + "…"


_OPENING_CAMERAS = ["snap_zoom_face", "zoom_in_slow", "pan_right", "snap_zoom_face", "pan_left"]
_SFX_PREF = ("whoosh", "swoosh", "hit", "impact", "boom", "pop", "ding", "click", "creak")


def punch_up_opening(scenes: list[dict], available_sfx: list[str] | None = None, seconds: float = 45.0) -> None:
    """
    أول 45 ثانية (فيها غالباً بيحصل الخروج): نكسر الرتابة بحركات كاميرا متنوعة بدل static، ونحط مؤثر قصير
    كل ~3 مشاهد لو فيه مؤثرات على السيرفر. OPENING_PUNCH=false لإيقافها.
    """
    if os.environ.get("OPENING_PUNCH", "true").strip().lower() in ("0", "false", "off", "no"):
        return
    sfx_pool = [n for pref in _SFX_PREF for n in (available_sfx or []) if pref in n.lower()]
    t, k = 0.0, 0
    for i, sc in enumerate(scenes):
        if t >= seconds:
            break
        words = len((sc.get("narration") or "").split())
        t += max(3.0, words / 2.5)
        chars = sc.get("characters") or []
        if sc.get("camera") in (None, "", "static") and len(chars) < 3 and not _is_moving(chars):
            sc["camera"] = _OPENING_CAMERAS[k % len(_OPENING_CAMERAS)]
            k += 1
        if sfx_pool and not sc.get("sfx") and i % 3 == 0:
            sc["sfx"] = sfx_pool[(i // 3) % len(sfx_pool)]


_CALM_CAMERAS = ["zoom_in_slow", "static", "pan_right", "zoom_in_slow", "pan_left", "static"]


def calm_camera(scenes: list[dict]) -> None:
    """
    المشاهد الثابتة (static) بتبان ميتة؛ نوزّع عليها حركة كاميرا هادية (تقريب/بان خفيف) بالتناوب.
    المشاهد اللي فيها 3 شخصيات أو حد بيمشي/بيجري بتفضل ثابتة عشان الأطراف ما تتقصش. AUTO_CAMERA=false لإلغائها.
    """
    if os.environ.get("AUTO_CAMERA", "true").strip().lower() in ("0", "false", "off", "no"):
        return
    k = 0
    for sc in scenes:
        if sc.get("camera") not in (None, "", "static"):
            continue
        chars = sc.get("characters") or []
        if len(chars) >= 3 or _is_moving(chars):
            sc["camera"] = "static"
            continue
        sc["camera"] = _CALM_CAMERAS[k % len(_CALM_CAMERAS)]
        k += 1


def pick_thumbnail_scene(scenes: list[dict]) -> dict | None:
    """أنسب مشهد للصورة المصغّرة: انفعال قوي + أكتر من شخصية + قرب الذروة (55–85% من القصة)."""
    if not scenes:
        return None
    best, best_score = None, -1.0
    n = len(scenes)
    for i, sc in enumerate(scenes):
        chars = sc.get("characters") or []
        score = 2.0 * (len(chars) >= 2) + 0.5 * bool(sc.get("on_screen_text"))
        score += 2.0 * any(c.get("emotion") in ("shock", "angry", "sad") for c in chars)
        score += 1.5 * (0.55 <= i / n <= 0.85)
        if score > best_score:
            best, best_score = sc, score
    return best


def get_outline_schema() -> dict:
    return {
        "type": "OBJECT",
        "properties": {
            "title": {"type": "STRING"},
            "logline": {"type": "STRING"},
            "setting": {"type": "STRING"},
            "characters": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
                "name": {"type": "STRING"}, "role": {"type": "STRING"}, "number": {"type": "STRING"},
                "wardrobe": {"type": "STRING"}},
                "required": ["name", "role"]}},
            "twist": {"type": "STRING"},
            "secret": {"type": "STRING"},
            "secret_teaser": {"type": "STRING"},
            "clues": {"type": "ARRAY", "items": {"type": "STRING"}},
            "parts": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
                "part": {"type": "INTEGER"}, "goal": {"type": "STRING"},
                "key_events": {"type": "ARRAY", "items": {"type": "STRING"}},
                "end_state": {"type": "STRING"}}, "required": ["part", "goal", "key_events", "end_state"]}},
            "ending": {"type": "STRING"},
            "moral": {"type": "STRING"},
            "titles": {"type": "ARRAY", "items": {"type": "STRING"}},
            "thumbnail_text": {"type": "STRING"},
        },
        "required": ["title", "logline", "setting", "characters", "twist", "secret", "secret_teaser", "clues", "parts", "ending", "moral"],
    }


# ----------------------------------------------------------------- post-processing
_CONTINUED_RE = re.compile(r"يتبع|نهاية\s+الجزء|الجزء\s+(?:التالي|القادم)|to be continued", re.IGNORECASE)

# كلمات في الكابشن بتدّعي شيء مش ممكن نعرضه بالأصول الحالية → نشيل الكابشن بدل ما يكذّب الصورة
_UNSUPPORTED_VISUALS_RE = re.compile(r"قناع|أقنعة|اقنعة|وحش|شبح|الجميع|الناس|حشد")

_TIME_RE = re.compile(r"عد[ّ]?اد|العد\s+التنازلي|مؤقت|الوقت\s+ينفد|الوقت\s+بينفد")
_BOX_RE = re.compile(r"صندوق")

# كابشن بيذكر صوت → مؤثر صوتي مناسب لو sfx فاضي (بشرط وجوده في الأصول)
_SFX_KEYWORDS = [
    (re.compile(r"خطوات"), ["footsteps", "creak"]),
    (re.compile(r"ضحك"), ["suspense", "reveal_sting"]),
    (re.compile(r"أصوات|صوت|همس"), ["creak", "suspense"]),
    (re.compile(r"نبض"), ["heartbeat"]),
    (re.compile(r"الوقت\s+ينفد|الوقت\s+بينفد|عد[ّ]?اد|مؤقت"), ["tick_tock", "beep"]),
]
# كابشن/تعليق عن سواقة عربية → لازم العربية تظهر فعلاً (والسواق جواها)
_VEHICLE_RE = re.compile(r"سيار[ةه]|عربي[ةه]|سباق|سايق|بيسوق|يسوق|تسوق|يقود|بيقود|ليموزين|فيراري")
_SPECIAL_BGS = {"bg_countdown"}  # خلفيات مش بتتوزّع عشوائياً (العدّاد بس)

_AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
_WORD_NUMS = {"واحدة": 1, "واحد": 1, "اثنتين": 2, "ثلاث": 3, "ثلاثة": 3, "أربع": 4, "اربع": 4,
              "أربعة": 4, "خمس": 5, "خمسة": 5, "عشر": 10, "عشرة": 10}


def _clean_caption(text: str) -> str:
    """يشيل أي علامة استكمال (يتبع...) ويقصّ الكابشن لـ 6 كلمات."""
    text = (text or "").strip()
    if _CONTINUED_RE.search(text):
        return ""
    return " ".join(text.split()[:6])


def parse_time_phrase(text: str) -> int | None:
    """'دقيقة واحدة' → 60 ، 'دقيقتان' → 120 ، '30 ثانية' → 30 ، '03:15' → 195. None لو مفيش وقت صريح."""
    t = (text or "").translate(_AR_DIGITS)
    m = re.search(r"(\d{1,2})\s*:\s*(\d{2})", t)
    if m:
        return int(m.group(1)) * 60 + int(m.group(2))
    if re.search(r"دقيقتين|دقيقتان", t):
        return 120
    m = re.search(r"(\d+)\s*(دقيقة|دقائق|دقايق)", t)
    if m:
        return int(m.group(1)) * 60
    m = re.search(r"(\d+)\s*(ثانية|ثواني|ثوان)", t)
    if m:
        return int(m.group(1))
    m = re.search(r"(واحدة|واحد|ثلاث|ثلاثة|أربع|اربع|أربعة|خمس|خمسة|عشر|عشرة)\s*(دقيقة|دقائق|دقايق)", t)
    if m:
        return _WORD_NUMS[m.group(1)] * 60
    if re.search(r"دقيقة\s+واحدة", t):
        return 60
    return None


def _estimate_seconds(scene: dict) -> float:
    words = len((scene.get("narration") or "").split())
    est = words / 2.6 if words else float(scene.get("duration_hint", 4))
    return min(max(est, 3.0), 14.0)


def countdown_enabled() -> bool:
    """العدّاد التنازلي مقفول افتراضياً (كان بيظهر كل ~10 ثواني ومزعج). فعّله بـ COUNTDOWN_ENABLED=true."""
    return os.environ.get("COUNTDOWN_ENABLED", "false").strip().lower() in ("1", "true", "yes", "on")


def normalize_countdowns(scenes: list[dict], start_seconds: int | None = None) -> None:
    """
    كل مشهد خلفيته bg_countdown بياخد scene["countdown"] = {"from": s, "to": s}.
    العدّاد بينزل باستمرار عبر الحلقة كلها (مش ثابت 05:00)، وبيحترم أي وقت صريح مذكور في الكابشن.
    """
    if not countdown_enabled():
        for sc in scenes:
            sc.pop("countdown", None)
        return
    cur = int(start_seconds if start_seconds is not None else os.environ.get("COUNTDOWN_START", "300"))
    for sc in scenes:
        if sc.get("background") != "bg_countdown":
            sc.pop("countdown", None)
            continue
        said = parse_time_phrase(sc.get("on_screen_text", ""))
        if said is not None:
            cur = said
        nxt = max(0, int(round(cur - _estimate_seconds(sc))))
        sc["countdown"] = {"from": cur, "to": nxt}
        cur = nxt
        # الشخصية بتتحط على اليمين عشان ما تغطيش أرقام العدّاد اللي في نص الشاشة
        chars = sc.get("characters") or []
        if len(chars) == 1 and chars[0].get("position") == "center" and chars[0].get("action") not in ("walk", "run"):
            chars[0]["position"] = "right"


def fix_scene_consistency(scenes: list[dict], available_bgs: set[str], available_sfx: set[str],
                          n_characters: int = 1) -> None:
    """يخلّي الكابشن/الخلفية/المؤثر متسقين مع بعض (بدون استدعاء Gemini تاني)."""
    for sc in scenes:
        cap = sc.get("on_screen_text", "") or ""
        # 1) كابشن بيدّعي حاجة مش ممكن نعرضها
        if cap and n_characters <= 1 and _UNSUPPORTED_VISUALS_RE.search(cap):
            sc["on_screen_text"] = cap = ""
        # 2) الخلفية العدّادية بس لو العدّاد مفعّل (غير كده الخلفيات بتتوزّع في diversify_backgrounds)
        if countdown_enabled() and (_TIME_RE.search(cap) or parse_time_phrase(cap) is not None) \
                and "bg_countdown" in available_bgs and sc.get("background") != "bg_countdown":
            sc["background"] = "bg_countdown"
        # 3) صوت مذكور في الكابشن ومفيش مؤثر → حط مؤثر مناسب
        if cap and not sc.get("sfx"):
            for rx, names in _SFX_KEYWORDS:
                if rx.search(cap):
                    pick = next((n for n in names if n in available_sfx), "")
                    if pick:
                        sc["sfx"] = pick
                        break


def diversify_scenes(scenes: list[dict]) -> None:
    """يكسر التكرار: نفس الخلفية+الكاميرا+التعبير 3 مرات ورا بعض → غيّر الكاميرا/المكان."""
    cams = ["zoom_in_slow", "pan_right", "snap_zoom_face", "pan_left", "static"]
    spots = ["center", "left", "right"]

    def sig(sc):
        ch = sc.get("characters") or [{}]
        return (sc.get("background"), sc.get("camera"), ch[0].get("emotion"))

    for i in range(2, len(scenes)):
        if sig(scenes[i]) == sig(scenes[i - 1]) == sig(scenes[i - 2]):
            sc = scenes[i]
            cur = sc.get("camera")
            sc["camera"] = next(c for c in cams if c != cur and c != scenes[i - 1].get("camera"))
            chars = sc.get("characters") or []
            if len(chars) == 1 and chars[0].get("action") in (None, "idle"):
                prev_pos = (scenes[i - 1].get("characters") or [{}])[0].get("position")
                chars[0]["position"] = next(p for p in spots if p != prev_pos)


def diversify_backgrounds(scenes: list[dict], available_bgs: set[str]) -> None:
    """
    يصحّح الخلفيات من غير ما يغيّر خلفية مناسبة للمشهد:
      • أي خلفية مش موجودة فعلاً على السيرفر (Gemini اخترعها) تتبدّل بأقرب خلفية متاحة.
      • نفس الخلفية أكتر من BG_MAX_RUN (افتراضي 8) مشاهد ورا بعض → تتبدّل (تكرار مبالغ فيه بس).
      • سقف النسبة (BG_MAX_SHARE) متوقف افتراضياً.
    البديل بيتختار الأقرب في الاسم (كلمات مشتركة) ثم الأقل استخداماً ثم الأقدم استخداماً.
    """
    pool = sorted(b for b in available_bgs if countdown_enabled() or b not in _SPECIAL_BGS)
    if len(pool) < 3:
        return
    # الحد الأقصى للمشاهد المتتالية بنفس الخلفية (المشهد ممكن يفضل في نفس المكان فعلاً) — BG_MAX_RUN
    max_run = max(2, int(os.environ.get("BG_MAX_RUN", "8")))
    # سقف نسبة خلفية واحدة من القصة (متوقف افتراضياً عشان ما نغيّرش خلفية مناسبة) — BG_MAX_SHARE مثلاً 0.2
    share = float(os.environ.get("BG_MAX_SHARE", "0") or 0)
    cap = max(4, math.ceil(len(scenes) * share)) if share > 0 else 10 ** 6
    counts: Counter = Counter()
    last_used: dict[str, int] = {}
    run_bg, run_len = None, 0

    def tokens(name: str) -> set[str]:
        return {t for t in re.split(r"[_\-\s]+", (name or "").lower()) if t and t != "bg"}

    for i, sc in enumerate(scenes):
        bg = sc.get("background")
        is_special = bg in _SPECIAL_BGS and countdown_enabled()
        invalid = bg not in available_bgs or (bg in _SPECIAL_BGS and not countdown_enabled())
        too_long = bg == run_bg and run_len >= max_run
        too_many = counts[bg] >= cap
        if not is_special and (invalid or too_long or too_many):
            want = tokens(bg or "")
            cands = [b for b in pool if b != bg and b != run_bg and counts[b] < cap]  # ما نزحمش خلفية وصلت للحد
            if not cands:
                cands = [b for b in pool if b != bg and b != run_bg]
            cands.sort(key=lambda b: (counts[b] >= cap - 1, -len(want & tokens(b)), counts[b], last_used.get(b, -1)))
            if cands:
                bg = sc["background"] = cands[0]
        counts[bg] += 1
        last_used[bg] = i
        run_len = run_len + 1 if bg == run_bg else 1
        run_bg = bg


_ROLE_KEYWORDS: list[tuple[re.Pattern, list[str]]] = [
    (re.compile(r"الدكتور|دكتور|الطبيب|طبيب|الطبيبة|الدكتورة"), ["doctor"]),
    (re.compile(r"الممرض|ممرضة|الممرضة"), ["nurse"]),
    (re.compile(r"أمه|امه|أمي|امي|والدته|الأم\b|الام\b|ماما"), ["mother"]),
    (re.compile(r"أبوه|ابوه|أبيه|والده|الأب\b|الاب\b|بابا"), ["father"]),
    (re.compile(r"صديقه|صاحبه|صديقي|صاحبي|الصديق|صديق|الصاحب"), ["friend"]),
    (re.compile(r"مديره|المدير|رئيسه|مدير"), ["boss"]),
    (re.compile(r"زوجته|الزوجة|مراته|زوجتي"), ["wife"]),
    (re.compile(r"جاره|الجار|جارته|جاري"), ["neighbor"]),
    (re.compile(r"الشرطي|الضابط|ضابط|الشرطة"), ["police"]),
    (re.compile(r"المعلم|المدرس|الأستاذ|معلمه|المعلمة"), ["teacher"]),
    (re.compile(r"الغريب|رجل غامض|الرجل|الغامض|شخص غريب|رجل\b"), ["stranger"]),
    (re.compile(r"ابنه|ابنته|الطفل|الطفلة|ابني"), ["child"]),
    (re.compile(r"الناس|الجميع|الحشد|الزباين|الموظفين|الزملاء|المارة|كل واحد"), ["passerby_1", "passerby_2"]),
]
_SPOTS = ["left", "center", "right"]
_ALONE_RE = re.compile(r"لوحده|لوحدها|وحيد|وحيدا|وحيدًا|لحاله|بمفرده|بمفردها")  # مشهد عزلة: ما نضيفش حد


def _free_spots(chars: list[dict]) -> list[str]:
    taken = {c.get("position") for c in chars}
    return [p for p in _SPOTS if p not in taken]


def _is_moving(chars: list[dict]) -> bool:
    return any(c.get("action") in ("walk", "run") or c.get("position") == "left_to_center" for c in chars)


def cast_from_narration(scenes: list[dict], outline: dict | None = None) -> None:
    """
    لو التعليق بيذكر شخص (الدكتور، أمه، صاحبه، الغريب، الناس...) وهو مش ظاهر في المشهد، نضيفه جنب الباقي.
    CAST_FROM_NARRATION=false لإيقافها. الحد الأقصى 3 شخصيات في المشهد.
    """
    if os.environ.get("CAST_FROM_NARRATION", "true").strip().lower() in ("0", "false", "off", "no"):
        return
    outline_names = {(c.get("name") or "").lower(): c.get("name") for c in (outline or {}).get("characters", []) if c.get("name")}
    for sc in scenes:
        chars = sc.get("characters") or []
        if not chars or len(chars) >= 3 or _is_moving(chars):
            continue
        text = f"{sc.get('narration', '')} {sc.get('on_screen_text', '')}"
        present = {c.get("name") for c in chars}
        for rx, names in _ROLE_KEYWORDS:
            if not rx.search(text):
                continue
            for nm in names:
                nm = outline_names.get(nm, nm)
                spots = _free_spots(chars)
                if nm in present or not spots or len(chars) >= 3:
                    continue
                lead = chars[0]
                chars.append({"name": nm, "position": next((p for p in spots if p != "center"), spots[0]),
                              "action": "idle",
                              "emotion": "shock" if lead.get("emotion") in ("shock", "angry") else "neutral",
                              "talking": False, "head_number": ""})
                present.add(nm)
            if len(chars) >= 3:
                break
        sc["characters"] = chars


def propagate_head_numbers(scenes: list[dict], outline: dict | None = None) -> None:
    """
    في حلقات الأرقام: كل شخصية لازم يبقى لها رقم في كل مشهد تظهر فيه. لو Gemini نسي:
      1) ناخد آخر رقم معروف لنفس الشخصية (الرقم بيفضل لحد ما القصة تغيّره).
      2) لو لسه ما اتحددش قبل كده: أول رقم ظهر لها بعد كده (للمشاهد الأولى).
      3) وإلا رقمها من خطة القصة.
    الصفر "0" رقم حقيقي (بيتحفظ) لكن الرندر بيخفيه.
    """
    known: dict[str, str] = {}
    for sc in scenes:  # تمريرة أمامية
        for c in sc.get("characters") or []:
            n = c.get("name")
            if not n:
                continue
            if c.get("head_number"):
                known[n] = c["head_number"]
            elif n in known:
                c["head_number"] = known[n]
    first: dict[str, str] = {}
    for sc in scenes:
        for c in sc.get("characters") or []:
            if c.get("name") and c.get("head_number") and c["name"] not in first:
                first[c["name"]] = c["head_number"]
    from_outline = {c.get("name"): _clean_head_number(c.get("number")) for c in (outline or {}).get("characters", []) if c.get("name")}
    for sc in scenes:  # تمريرة خلفية للمشاهد الأولى + الخطة
        for c in sc.get("characters") or []:
            n = c.get("name")
            if n and not c.get("head_number"):
                c["head_number"] = first.get(n) or from_outline.get(n) or ""


def fill_cast(scenes: list[dict], outline: dict | None = None) -> None:
    """
    لو شخصية واحدة ظاهرة مشهدين ورا بعض، نضيف شخصية تانية (اللي ظهرت قريب، ثم من طاقم الخطة) واقفة بتتفاعل
    في مكان فاضي، عشان الحلقة ما تبقاش شخص واحد. الحد الأقصى 3 شخصيات في المشهد. FILL_CAST=false لإيقافها.
    """
    if os.environ.get("FILL_CAST", "true").strip().lower() in ("0", "false", "off", "no"):
        return
    cast = [c.get("name") for c in (outline or {}).get("characters", []) if c.get("name")]
    solo_run = 0
    for i, sc in enumerate(scenes):
        chars = sc.get("characters") or []
        if len(chars) >= 2:
            solo_run = 0
            continue
        solo_run = solo_run + 1 if len(chars) == 1 else 0
        if len(chars) != 1 or solo_run < 2 or _is_moving(chars) or _ALONE_RE.search(sc.get("narration", "")):
            continue
        here = chars[0].get("name")
        pool: list[str] = []
        for prev in reversed(scenes[max(0, i - 8):i]):
            for c in prev.get("characters") or []:
                n = c.get("name")
                if n and n != here and n not in pool:
                    pool.append(n)
        pool += [n for n in cast if n != here and n not in pool]
        spots = _free_spots(chars)
        if not pool or not spots:
            continue
        chars.append({"name": pool[0], "position": spots[0], "action": "idle",
                      "emotion": "shock" if chars[0].get("emotion") in ("talk", "angry") else "neutral",
                      "talking": False, "head_number": ""})
        sc["characters"] = chars
        solo_run = 0


def assign_vehicles(scenes: list[dict], available_sfx: set[str] | None = None) -> None:
    """
    مشهد كابشنه/تعليقه عن سيارة/عربية/سباق/سواقة ومفيش عربية فيه → vehicle="sports_car":
    الـ renderer يرسم عربية رياضية وراس أول شخصية (السواق) جواها، ونضيف مؤثر محرك لو مفيش مؤثر.
    بيتنادى بعد fill_cast عشان الشخصيات تكون اتحددت. VEHICLE_AUTO=false لإيقافه.
    """
    if os.environ.get("VEHICLE_AUTO", "true").strip().lower() in ("0", "false", "off", "no"):
        return
    for sc in scenes:
        chars = sc.get("characters") or []
        if sc.get("vehicle") or not chars:
            continue
        if any(str(c.get("name", "")).startswith("car_") for c in chars):  # شخصية عربية موجودة أصلاً
            continue
        if _VEHICLE_RE.search(f"{sc.get('on_screen_text', '')} {sc.get('narration', '')}"):
            sc["vehicle"] = "sports_car"
            if not sc.get("sfx") and "car_engine_rev" in (available_sfx or set()):
                sc["sfx"] = "car_engine_rev"


# القعاد استثناء: بيفضل بس لو التعليق/الكابشن بيذكره فعلاً، غير كده الشخصية تقف (idle)
_SIT_WORDS_RE = re.compile(r"جلس|يجلس|تجلس|جالس|اجلس|قعد|يقعد|بيقعد|قاعد|اقعد|كرسي|كراسي|الكرسي|ورا المكتب|وراء المكتب|على المكتب|طاولة|ترابيزة|سفرة")


def limit_sitting(scenes: list[dict]) -> None:
    for sc in scenes:
        text = f"{sc.get('narration', '')} {sc.get('on_screen_text', '')}"
        if _SIT_WORDS_RE.search(text):
            continue
        for c in sc.get("characters") or []:
            if c.get("action") == "sit":
                c["action"] = "idle"


def normalize_outfits(scenes: list[dict], state: dict | None = None) -> dict:
    """الزي يفضل ثابت لحد ما القصة تغيّره (الشخصيات اللي بدون زي بتكمّل بآخر زي ليها). بيرجّع آخر زي لكل شخصية."""
    cur = dict(state or {})
    for sc in scenes:
        for c in sc.get("characters") or []:
            nm = c.get("name") or "hero"
            if not can_wear(nm):
                c["outfit"] = "default"
                continue
            if c.get("outfit") in ALLOWED_OUTFITS:
                cur[nm] = c["outfit"]
            c["outfit"] = cur.get(nm, "default")
    return cur


def normalize_props(scenes: list[dict]) -> None:
    """الأغراض (تليفون/أكل...): غرض واحد لكل شخصية بشرية. لو المشهد بيذكر غرض في التعليق والـ AI نسي يكتبه نستنتجه بالكلمات."""
    for sc in scenes:
        chars = sc.get("characters") or []
        for c in chars:
            if c.get("prop") not in ALLOWED_PROPS or not can_wear(c.get("name") or "hero"):
                c["prop"] = "none"
        if any(c["prop"] != "none" for c in chars):
            continue
        name = infer_prop(f"{sc.get('narration', '')} {sc.get('on_screen_text', '')}")
        humans = [c for c in chars if can_wear(c.get("name") or "hero")]
        if name == "none" or not humans or sc.get("vehicle") == "sports_car":
            continue
        pick = next((c for c in humans if c.get("talking")), humans[0]) if name in ("phone", "microphone") else humans[0]
        pick["prop"] = name


def normalize_objects(scenes: list[dict]) -> None:
    """أغراض المشهد الكبيرة (تلاجة/غسالة/تلفزيون...): حد أقصى 2، من غير تكرار، ومن غير اللي مرسوم أصلاً في الخلفية."""
    for sc in scenes:
        bg = str(sc.get("background", "")).lower()
        has = set()
        for key, items in BG_HAS.items():
            if key in bg:
                has |= items
        seen, clean = set(), []
        for o in sc.get("objects") or []:
            if not isinstance(o, dict) or o.get("name") not in ALLOWED_OBJECTS or o["name"] in seen or o["name"] in has:
                continue
            seen.add(o["name"])
            clean.append({"name": o["name"], "position": o.get("position") if o.get("position") in OBJECT_POSITIONS else "right",
                          "active": bool(o.get("active"))})
        if not clean:  # Gemini نسي: نستنتج من التعليق
            name, active = infer_object(f"{sc.get('narration', '')} {sc.get('on_screen_text', '')}")
            if name != "none" and name not in has:
                clean = [{"name": name, "position": "right", "active": active}]
        sc["objects"] = clean[:2]


def finalize_scenes(scenes: list[dict], assets_dir: str | None = None, outline: dict | None = None,
                    numbers: bool = False) -> list[dict]:
    """نقطة دخول واحدة: تنضيف نهائي لكل مشاهد الحلقة (آمن لو اتنادى أكتر من مرة)."""
    assets_dir = assets_dir or os.environ.get("ASSETS_DIR", "assets")
    avail = scan_assets(assets_dir)
    for sc in scenes:
        sc["on_screen_text"] = _clean_caption(sc.get("on_screen_text", ""))
    fix_scene_consistency(scenes, set(avail["backgrounds"]), set(avail["sfx"]), len(avail["characters"]))
    diversify_backgrounds(scenes, set(avail["backgrounds"]))
    cast_from_narration(scenes, outline)
    fill_cast(scenes, outline)
    normalize_outfits(scenes)
    normalize_props(scenes)
    normalize_objects(scenes)
    assign_vehicles(scenes, set(avail["sfx"]))
    punch_up_opening(scenes, list(avail["sfx"]))
    calm_camera(scenes)
    limit_sitting(scenes)
    if numbers:
        for sc in scenes:  # يصلّح الأجزاء المحفوظة قبل كده (00000150 → 150)
            for c in sc.get("characters") or []:
                c["head_number"] = _clean_head_number(c.get("head_number"))
        propagate_head_numbers(scenes, outline)
    diversify_scenes(scenes)
    normalize_countdowns(scenes)
    return scenes



# ===================== تنويع أفكار القصص =====================
_GENRES = [
    "غموض وتحقيق (جريمة أو سرقة أو اختفاء)", "كوميديا مواقف ساخرة", "خيال علمي وتكنولوجيا",
    "مغامرة ورحلة بحث عن كنز أو سر", "رعب خفيف مناسب للعائلة", "دراما عائلية مؤثرة",
    "سباق مع الزمن وتحدّي", "فانتازيا وعوالم سحرية", "قصة مدرسة أو جامعة", "قصة شغل ومكتب وشركات",
    "قصة حارة وجيران", "قصة سفر وغربة", "قصة بقاء على قيد الحياة", "قصة مسابقة أو لعبة خطيرة",
    "قصة تاريخية بنكهة خيالية", "قصة حيوانات أو طبيعة", "قصة خدعة ونصب وكشف محتال",
]
_SETTINGS = [
    "قرية ريفية على النيل", "مدينة مستقبلية", "جزيرة معزولة", "فندق ضخم غريب", "مدرسة داخلية قديمة",
    "سوق شعبي قديم", "مستشفى ليلاً", "قطار طويل", "سفينة في عرض البحر", "صحراء ومنجم مهجور",
    "مول تجاري بعد الإغلاق", "مصنع كبير", "برج سكني عالي", "مزرعة نائية", "متحف أثري", "ملعب أو نادٍ رياضي",
    "مطعم مشهور", "محطة فضاء", "غابة كثيفة", "حي شعبي قديم",
]
_TWISTS = [
    "اللي كنا فاكرينه الخصم طلع بيحمي البطل", "البطل نفسه هو سبب المشكلة من غير ما يعرف",
    "الشخصية الطيبة طلعت هي المدبّرة", "اللغز كله كان اختبار أو تجربة مدبّرة",
    "كل اللي حصل كان ممكن يتمنع بتفصيلة صغيرة اتجاهلناها", "الضحية هي اللي خططت لكل حاجة",
    "الراوي أو شخصية مساعدة كانت بتخبّي الحقيقة", "الزمن أو الترتيب كان غير اللي افتكرناه",
    "شخصين كنا فاكرينهم اتنين طلعوا واحد أو العكس", "النهاية بتقلب معنى أول مشهد في القصة",
    "الحل كان بسيط وقدام عينينا طول الوقت", "التضحية الصغيرة اللي في الأول هي مفتاح الحل",
]
_HEROES = [
    "طفل فضولي", "عجوز حكيم", "موظف بسيط", "طالب مجتهد", "ست شاطرة مغامرة", "سواق", "عالم مجنون",
    "لاعب رياضي", "طباخ", "صحفي", "جار فضولي", "حارس أمن", "فنان أو موسيقي", "مبتدئ في أول يوم شغل",
]
_SECRET_KINDS = [
    "سر هوية (مين الشخص الحقيقي؟)", "سر شيء مخبّي في مكان قريب جداً من البطل", "سر السبب الحقيقي ورا حدث غريب",
    "سر وعد أو اتفاق قديم", "سر قدرة أو موهبة مخفية", "سر حاجة اتغيّرت من غير ما حد ياخد باله",
    "سر رسالة أو لغز سابق لزمنه", "سر تضحية اتعملت في الخفاء", "سر لعبة أو قاعدة مخفية بتحكم كل اللي بيحصل",
]
_GIMMICKS = [
    "قاعدة غريبة بتحكم العالم (مثلاً: كل كذبة بتغيّر حاجة حواليهم)", "غرض عادي له تاريخ غامض",
    "القصة بتتحكي من وجهة نظر شخصية غير متوقعة", "عدّ تنازلي أو مهلة بتضغط على الأحداث",
    "شخصية بتعرف أكتر من اللي بتقوله", "مكان بيتصرف كأنه حي", "اختيار صغير في الأول بيتحول لنتيجة ضخمة",
    "خريطة أو دليل ناقص بيتكمّل جزء بجزء", "اتنين لازم يتعاونوا وهم أعداء", "يوم واحد بيتكرر بتفاصيل مختلفة",
]
_HISTORY_MAX = 25


def _history_path() -> str:
    return os.environ.get("OUTLINE_HISTORY", os.path.join(os.environ.get("ASSETS_DIR", "assets"), "outline_history.json"))


def _load_history() -> list[dict]:
    try:
        with open(_history_path(), encoding="utf-8") as f:
            h = json.load(f)
        return h if isinstance(h, list) else []
    except Exception:
        return []


def _save_history(outline: dict, seed: dict) -> None:
    try:
        h = _load_history()
        h.append({
            "title": outline.get("title", ""), "logline": outline.get("logline", ""),
            "twist": outline.get("twist", ""), "secret": outline.get("secret", ""), "secret_kind": seed.get("secret_kind", ""), "gimmick": seed.get("gimmick", ""), "setting": outline.get("setting", ""),
            "genre": seed.get("genre", ""), "place": seed.get("place", ""),
            "twist_type": seed.get("twist_type", ""), "hero": seed.get("hero", ""),
        })
        os.makedirs(os.path.dirname(_history_path()) or ".", exist_ok=True)
        with open(_history_path(), "w", encoding="utf-8") as f:
            json.dump(h[-_HISTORY_MAX:], f, ensure_ascii=False, indent=1)
    except Exception:
        pass


def _pick_fresh(pool: list[str], used: list[str]) -> str:
    import random
    fresh = [x for x in pool if x not in used[-8:]]
    return random.choice(fresh or pool)


def build_variety_block() -> tuple[str, dict]:
    """يرجّع (نص يتضاف للبرومبت، seed) — اتجاه عشوائي مختلف عن آخر القصص + قائمة ممنوعات."""
    h = _load_history()
    seed = {
        "genre": _pick_fresh(_GENRES, [x.get("genre", "") for x in h]),
        "place": _pick_fresh(_SETTINGS, [x.get("place", "") for x in h]),
        "twist_type": _pick_fresh(_TWISTS, [x.get("twist_type", "") for x in h]),
        "hero": _pick_fresh(_HEROES, [x.get("hero", "") for x in h]),
        "secret_kind": _pick_fresh(_SECRET_KINDS, [x.get("secret_kind", "") for x in h]),
        "gimmick": _pick_fresh(_GIMMICKS, [x.get("gimmick", "") for x in h]),
    }
    block = (
        "\n== اتجاه التنويع (إلزامي) ==\n"
        f"النوع: {seed['genre']}\nالمكان المقترح: {seed['place']}\n"
        f"نوع المفاجأة: {seed['twist_type']}\nنوع البطل: {seed['hero']}\n"
        f"نوع السر المخفي: {seed['secret_kind']}\nعنصر إبداعي مميّز للقصة: {seed['gimmick']}\n"
        "اتبع الاتجاه ده في بناء القصة مع الحفاظ على فكرة القصة الأساسية، وطبّقه بشكل مبتكر مش نمطي.\n"
    )
    if h:
        block += "\nقصص اتعملت قبل كده — ممنوع تشبهها في الفكرة أو المفاجأة أو البداية أو أسماء الشخصيات:\n"
        block += "\n".join(f"- {x.get('title','')}: {x.get('logline','')} | المفاجأة: {x.get('twist','')} | السر: {x.get('secret','')}" for x in h[-10:]) + "\n"
    return block, seed


def _dialect_rule() -> str:
    return (
        "اللهجة: الـ narration والـ on_screen_text بنفس اللهجة بالظبط، عامية مصرية بسيطة (بدون خلط مع فصحى ثقيلة)."
        if os.environ.get("STORY_DIALECT", "egyptian").lower() != "msa"
        else "اللهجة: الـ narration والـ on_screen_text بنفس المستوى، فصحى مبسطة (بدون كلمات عامية)."
    )


def generate_outline(
    topic: str,
    total_parts: int = 4,
    scenes_per_part: int = 22,
    model_name: str | None = None,
    assets_dir: str | None = None,
    attempt: int = 0,
) -> dict:
    """خطة القصة كاملة (بداية/عقدة/مفاجأة/نهاية) قبل كتابة المشاهد، عشان الأجزاء تكمّل بعض ومفيش تكرار."""
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise ValueError("GEMINI_API_KEY غير مضبوط في متغيرات البيئة.")
    model_name = model_name or pick_model(attempt)
    assets_dir = assets_dir or os.environ.get("ASSETS_DIR", "assets")
    client = genai.Client(api_key=api_key)
    avail = scan_assets(assets_dir)
    chars = ", ".join(avail["characters"]) or "hero"

    numbers_rule_outline = (
        "7. هذه الحلقة فيها أرقام فوق رؤوس الشخصيات: حدّد لكل شخصية رقمها في حقل number (أرقام إنجليزية 0-9 فقط، مثل 150 أو 7 أو 12578486 (الرقم زي ما القصة تقوله بالظبط، من غير أصفار زيادة على الشمال: 150 مش 00000150))، "
        "واجعل لهذه الأرقام معنى ودور واضح في الحبكة (ماذا تعني؟ من يملك أعلى رقم؟ ماذا يحدث عند تغيّره؟)."
        if head_numbers_enabled(topic)
        else "7. لا تستخدم أرقاماً فوق رؤوس الشخصيات (اترك number فاضياً)."
    )
    variety_block, variety_seed = build_variety_block()
    system_instruction = f"""
أنت كاتب قصص محترف لحلقات كرتون طويلة بأسلوب الحكايات المشوّقة. مهمتك كتابة "خطة قصة" كاملة قبل كتابة المشاهد.

شروط الخطة:
1. قصة واحدة متماسكة بخط زمني واضح: بطل، مكان وزمان، مشكلة أو لغز واضح من البداية، تصاعد في التوتر، ذروة، حل.
2. مفاجأة (twist) حقيقية ومنطقية، ولازم تكون ممهَّد لها بتلميحات (clues) صغيرة موزعة على الأجزاء الأولى، عشان لما تتكشف المشاهد يقول "آه كان واضح!".
3. كل جزء له هدف واضح و5 إلى 8 أحداث محددة ومتتالية (key_events) كل حدث مختلف تماماً عن الباقي وبيقدّم حاجة جديدة. ممنوع تكرار نفس الفكرة بين الأجزاء.
4. الجزء الأخير: يحل الصراع الأساسي بالكامل، يكشف المفاجأة ويربطها بالتلميحات، يوضح عواقبها على البطل، وينتهي بخاتمة مؤثرة ودرس/معنى واضح (moral). ممنوع نهاية مبتورة أو مفتوحة أو سؤال من غير إجابة.
5. الشخصيات (طاقم حقيقي): اختر من 4 إلى 7 شخصيات لها أدوار مؤثرة في الحبكة (البطل + خصم/شخصية غامضة + 2-4 شخصيات مساعدة أو مرتبطة بالحل).
   - الشخصيات الجاهزة بصورها على السيرفر: {chars}. استخدمها كلها في الأدوار الأهم.
   - لو محتاج أكتر، اخترع شخصيات ثانوية بأسماء إنجليزية واضحة snake_case (mother, boss, doctor, neighbor, stranger...)، والبوت بيرسمها تلقائياً.
   - كل شخصية لازم تظهر في 3 مشاهد على الأقل، وفي كل حدث من key_events اذكر مين الحاضرين فيه بين قوسين، وخلّي أغلب الأحداث فيها شخصيتين أو تلاتة (حوار، مواجهة، رد فعل) مش البطل لوحده.
6. أسماء الشخصيات (name) إنجليزية snake_case. اكتب الخطة بالعربية البسيطة (القيم النصية).
{numbers_rule_outline}
8. العنوان: قصير ومباشر (حد أقصى 60 حرف) يركّز على اللغز أو التحذير من غير تفاصيل كتير ومن غير حرق للمفاجأة. اكتب 3 خيارات مختلفة في `titles` (وأفضلها في `title`). واكتب `thumbnail_text`: كلمة أو كلمتين أو تلاتة بالكتير بخط كبير للصورة المصغّرة (مثال: «لا تصدّقه!»).
9. السر الخفي (الأهم لشدّ المشاهد): كل قصة لازم يكون فيها سر واحد كبير. المشاهد لازم يعرف من أول مشهدين إن فيه سر، بس ما يعرفش هو إيه إلا في آخر مشاهد الفيديو.
   - `secret`: السر الحقيقي نفسه بالتفصيل (ده مخفي عن المشاهد لحد الآخر)، ولازم يكون مرتبط بالحبكة ومنطقي ومفاجئ، ومش مجرد معلومة عادية.
   - `secret_teaser`: جملة أو جملتين بالعامية بيقولها الراوي في أول مشهدين يعلنوا وجود السر من غير أي تلميح يكشفه (مثال بالأسلوب بس: «في سر في الحكاية دي، ومحدش هيعرفه غير في آخر لحظة…»)، وتكون مشوّقة ومختلفة في كل قصة.
   - المفاجأة الكبرى (twist) هي لحظة كشف السر. وزّع التلميحات (clues) بحيث كل جزء يقرّب المشاهد من السر من غير ما يكشفه، ويفضل المشاهد يخمّن ويتفاجئ.
   - ممنوع تكشف السر أو تلمّح له بوضوح قبل الجزء الأخير. وممنوع يكون العنوان حارق للسر؛ العنوان يلمّح إن في سر بس.
10. الإبداع: ابعد عن الأفكار المستهلكة والنمطية. اعمل فكرة قصة جريئة ومبتكرة بعنصر مميّز (قاعدة غريبة، غرض له سر، زاوية سرد غير متوقعة)، وشخصيات لها دوافع حقيقية، وتفاصيل صغيرة تفضل في بال المشاهد، ولحظة عاطفية أو ضحكة أو صدمة مش متوقعة. لو أول فكرة جت في بالك عادية، غيّرها.
11. الملابس: كل شخصية ليها زيها الأصلي (default). لو تطور القصة بيغيّر وضع شخصية (بقت غنية، أفلست، اتسجنت، بدأت شغلانة معينة)، خطّط لتغيير زيها واكتب في حقل `wardrobe` بتاعها متى يتغيّر ولأي زي من: {', '.join(ALLOWED_OUTFITS)}. اربط التغيير بحدث واضح يخدم الحبكة (مثلاً: لابس زي السجن بعد ما اتقبض عليه)، واتركه فاضي للشخصيات اللي زيها ما بيتغيّرش.
"""
    prompt = f"""
فكرة القصة: {topic}
{variety_block}
عدد الأجزاء: {total_parts} (كل جزء حوالي {scenes_per_part} مشهد، المشهد 5–10 ثواني).
اكتب الخطة الكاملة. تأكد إن أحداث كل جزء بتكمّل اللي قبله وبتمهّد لللي بعده، وإن آخر جزء بيقفل القصة بنهاية مرضية.
"""
    response = client.models.generate_content(
        model=model_name,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=system_instruction,
            response_mime_type="application/json",
            response_schema=get_outline_schema(),
            temperature=1.0,
            **_thinking_off(model_name),
        ),
    )
    if not response.text:
        raise ValueError("Gemini رجّع رد فاضي لخطة القصة.")
    data = json.loads(response.text)
    if not data.get("parts"):
        raise ValueError("خطة القصة بدون أجزاء.")
    data["title"] = short_title(data.get("title", ""))
    data["titles"] = [short_title(x) for x in (data.get("titles") or []) if x][:3] or [data["title"]]
    words = (data.get("thumbnail_text") or "").split()
    data["thumbnail_text"] = " ".join(words[:3])[:24]
    _save_history(data, variety_seed)
    return data


def _outline_text(outline: dict | None, part_number: int, total_parts: int) -> str:
    if not outline:
        return "لا توجد خطة مسبقة: ابنِ قصة متماسكة بنفسك (بداية واضحة، تصاعد، مفاجأة ممهَّد لها، ونهاية مرضية)."
    mine = next((p for p in outline.get("parts", []) if p.get("part") == part_number), None)
    lines = [
        f"عنوان القصة: {outline.get('title', '')}",
        f"الفكرة: {outline.get('logline', '')}",
        f"المكان والزمان: {outline.get('setting', '')}",
        "الشخصيات: " + "، ".join(
            f"{c.get('name')} ({c.get('role')})" + (f" [الرقم فوق راسه: {c.get('number')}]" if c.get("number") else "")
            + (f" [الملابس: {c.get('wardrobe')}]" if c.get("wardrobe") else "")
            for c in outline.get("characters", [])),
        f"المفاجأة الكبرى (تُكشف في الجزء الأخير): {outline.get('twist', '')}",
        f"السر (مخفي عن المشاهد، يتكشف في آخر الفيديو فقط): {outline.get('secret', '')}",
        f"جملة إعلان وجود السر (تتقال في أول مشهدين): {outline.get('secret_teaser', '')}",
        "تلميحات لازم تتزرع قبل الكشف: " + " | ".join(outline.get("clues", [])),
    ]
    if mine:
        lines.append(f"\n>>> خطة هذا الجزء ({part_number} من {total_parts}):\nهدف الجزء: {mine.get('goal', '')}\nالأحداث بالترتيب:")
        lines += [f"  {i}. {e}" for i, e in enumerate(mine.get("key_events", []), 1)]
        lines.append(f"حالة القصة في نهاية الجزء: {mine.get('end_state', '')}")
    if part_number == total_parts:
        lines.append(f"\nالنهاية المطلوبة: {outline.get('ending', '')}\nالمعنى/الدرس: {outline.get('moral', '')}")
    return "\n".join(lines)


def generate_story_part(
    topic: str,
    part_number: int = 1,
    total_parts: int = 1,
    scenes_per_part: int = 25,
    previous_summary: str = "",
    model_name: str | None = None,
    known_characters: list[str] | None = None,
    known_backgrounds: list[str] | None = None,
    assets_dir: str | None = None,
    attempt: int = 0,
    outline: dict | None = None,
    previous_tail: list[str] | None = None,
    background_usage: dict | None = None,
    character_usage: dict | None = None,
    outfit_state: dict | None = None,
) -> dict:
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise ValueError("GEMINI_API_KEY غير مضبوط في متغيرات البيئة.")
    model_name = model_name or pick_model(attempt)
    assets_dir = assets_dir or os.environ.get("ASSETS_DIR", "assets")

    client = genai.Client(api_key=api_key)

    # الأصول المتاحة (الأسماء لازم تطابق الملفات الموجودة على السيرفر)
    avail = scan_assets(assets_dir)
    outline_chars = [c.get("name") for c in (outline or {}).get("characters", []) if c.get("name")]
    chars = sorted(set(known_characters or []) | set(avail["characters"]) | set(outline_chars))
    cusage = Counter(character_usage or {})
    least = [c for c in chars if cusage[c] == 0] if cusage else []
    char_block = (
        (f"ظهور الشخصيات لحد دلوقتي: {', '.join(f'{c} ({cusage[c]})' for c in chars)}\n" if cusage else "")
        + (f"لسه ما ظهرتش: {', '.join(least)} — أدخلها في المشاهد المناسبة.\n" if least else "")
    )
    server_bgs = [b for b in avail["backgrounds"] if countdown_enabled() or b not in _SPECIAL_BGS]
    bgs = server_bgs or sorted(set(known_backgrounds or []))
    sfx_available = avail["sfx"]

    usage = Counter(background_usage or {})
    most_used = [f"{b} ({n})" for b, n in usage.most_common(8)]
    unused = [b for b in bgs if usage[b] == 0]
    bg_block = (
        f"الخلفيات المتاحة على السيرفر ({len(bgs)}): {', '.join(bgs)}\n"
        + (f"الأكثر استخداماً لحد دلوقتي (قلّل منها): {', '.join(most_used)}\n" if most_used else "")
        + (f"لسه ما اتستخدمتش (فضّلها لو مناسبة للمشهد): {', '.join(unused[:60])}\n" if unused and usage else "")
    ) if bgs else "لا توجد خلفيات متاحة — اختر أسماء وصفية بصيغة bg_xxx.\n"

    use_numbers = head_numbers_enabled(topic)
    numbers_rule = (
        "16. أرقام فوق الرؤوس (`head_number`): هذه الحلقة فيها أرقام بتظهر فوق راس كل شخصية. اكتب لكل شخصية في كل مشهد رقمها في "
        "`head_number` بأرقام إنجليزية فقط (0-9) مثل 150 أو 7 أو 12578486 (الرقم زي ما القصة تقوله بالظبط، من غير أصفار زيادة على الشمال: 150 مش 00000150)، وخلّي رقم كل شخصية ثابت في المشاهد إلا لو القصة بتغيّره "
        "(غيّره وقت الحدث نفسه). لازم كل شخصية ظاهرة في أي مشهد يكون ليها `head_number` (ما تسيبش شخصية من غير رقم)، "
        "وللي رقمه صفر اكتب \"0\" (البوت مش بيظهر الصفر فوق الراس). ممكن تكرر نفس الشخصية المتاحة في أكتر من مكان في المشهد بأرقام مختلفة لتمثيل ناس كتير."
        if use_numbers
        else "16. لا تكتب `head_number` أبداً (اتركه \"\" في كل الشخصيات): الحلقة دي من غير أرقام فوق الرؤوس."
    )
    outfit_list = "\n".join(f"   - {k}: {v}" for k, v in OUTFIT_HINTS.items())
    prop_list = "\n".join(f"   - {k}: {v}" for k, v in PROP_HINTS.items())
    object_list = "\n".join(f"   - {k}: {v}" for k, v in OBJECT_HINTS.items())
    outfit_block = (
        "آخر زي لكل شخصية (كمّل بيه إلا لو الأحداث بتغيّره): " + "، ".join(f"{k}={v}" for k, v in outfit_state.items()) + "\n"
        if outfit_state else ""
    )
    system_instruction = f"""
أنت كاتب سيناريو محترف لحلقات كرتون طويلة على يوتيوب بأسلوب الحكايات المشوّقة والمفارقات (Storytime & Twists).
هدفك قصة مفهومة وممتعة ومترابطة من أول مشهد لآخر مشهد، مش مشاهد متفرقة. كل مشهد تقريباً 5 إلى 10 ثواني كلام (12 إلى 28 كلمة).

== جودة القصة (الأهم) ==
1. خط زمني واضح ومرتب. في أول 4 مشاهد من الجزء الأول لازم المشاهد يفهم: مين البطل، فين ومتى، وإيه المشكلة أو اللغز اللي القصة كلها بتتحرك حواليه.
2. كل مشهد لازم يضيف حاجة جديدة: معلومة، قرار، اكتشاف، عقبة أو نتيجة. ممنوع مشهدين بنفس المعنى أو نفس الحدث أو نفس الجملة بصياغة تانية. ممنوع الحشو (تأمل، تكرار وصف، "مش قادر أصدق").
3. اتبع "خطة القصة" المرفقة: غطّي أحداث الجزء الحالي بالترتيب، ولا تحكي أحداث جزء تاني قبل ميعادها.
4. اربط الأحداث بسبب ونتيجة، واشرح بجملة قصيرة ليه الشخصية بتتصرف كده، عشان أي حد يتابع من غير ما يتلخبط.
5. لا تعد أي حدث وارد في "ملخص ما سبق". كمّل من بعد آخر حدث بالظبط، ولا تبدأ الجزء بإعادة تلخيص.
6. أي مفاجأة لازم تتمهّد لها بتلميحات صغيرة قبلها، وتتكشف بوضوح بحيث الكل يفهم إزاي حصلت.
7. اللغة: عربية طبيعية جذابة مناسبة للتعليق الصوتي، جمل قصيرة، ولا تبدأ مشاهد متتالية بنفس الكلمة.

== قواعد تقنية إلزامية ==
8. استخدم فقط هذه القيم:
   - emotion: {ALLOWED_EMOTIONS}
   - action: {ALLOWED_ACTIONS}
   - camera: {ALLOWED_CAMERAS}
   - position: {ALLOWED_POSITIONS}
9. الخلفية (background): اختر من قائمة الخلفيات المتاحة فقط (نفس الاسم بالظبط) الأنسب لمكان وأحداث المشهد. لو الأحداث مستمرة في نفس المكان استخدم نفس الخلفية بشكل طبيعي (ما تغيّرهاش عشوائياً)، وغيّرها فقط لما يتغيّر مكان الحدث. لما تختار مكان جديد، فضّل الخلفيات اللي لسه ما اتستخدمتش وقلّل من الأكثر استخداماً.
10. `on_screen_text` نص قصير جداً (كلمتين إلى 6) أو فارغ "". لازم يوصف حاجة تظهر فعلاً بالأصول المتاحة. لا تذكر أقنعة/وحوش/حشود ما عندنا لها أصل. ممنوع كتابة أوقات أو عدّاد أو "الوقت ينفد" في on_screen_text.
11. الشخصيات (`characters`): أسماء إنجليزية snake_case ثابتة طوال القصة. نوّع الطاقم: أغلب المشاهد (على الأقل ثلثين الحلقة) فيها شخصيتين أو تلاتة (الحد الأقصى 3)، خصوصاً الحوار والمواجهات ولقطات رد الفعل (شخصية بتتكلم وشخصية بتتفاعل). البطل ما يظهرش لوحده أكتر من مشهدين ورا بعض إلا لو القصة بتتطلب عزلة. قبل ما تكتب characters لأي مشهد اسأل نفسك: مين اتذكر في التعليق أو بيتكلم أو بيتفاعل أو موجود في المكان؟ كل واحد منهم لازم يتكتب في characters (حتى لو بيسمع أو بيتفرج بس)، وكل مشهد فيه حوار أو مواجهة أو تجمع لازم يكون فيه شخصيتين على الأقل؛ ومشاهد الحشود/الناس: 3 شخصيات. استخدم شخصيات الخطة وشخصيات الحلقة السابقة، ولو لازم شخصية جديدة اخترع اسم واضح (mother, boss, doctor...) والبوت بيرسمها. وزّع الظهور: فضّل الشخصيات الأقل ظهوراً لحد دلوقتي.
12. `sfx`: اختر من قائمة المؤثرات المتاحة فقط أو اتركه "" لو مفيش مناسب. `duration_hint` بالثواني من 4 إلى 10.
13. ممنوع كلمة "يتبع" أو "نهاية الجزء" أو أي علامة استكمال في أي حقل. الفيديو قطعة واحدة متصلة.
14. {_dialect_rule()}
15. الحركة: `walk` لدخول/مشي عادي، `run` للهروب والمطاردة واللحظات المستعجلة أو الخطيرة (استخدمه بحساب، مش في كل مشهد). `sit` استثناء نادر جداً: الأصل إن الشخصية واقفة `idle` حتى لو المكان مكتب أو اجتماع أو فصل أو محكمة. استخدم `sit` فقط لما التعليق (narration) نفسه بيذكر صراحةً إن الشخصية قاعدة أو جالسة أو على الكرسي أو ورا المكتب، وفي مشهد هادي، وللبشر فقط (مش حيوانات ولا سيارات) ومش مع مشي أو جري. ممنوع `sit` في الاعترافات والمواجهات والصدمات والكشف والمشاكل والأحداث السريعة أو أي لحظة درامية، وممنوع تخلي كل مشاهد نفس المكان قاعدين، وممنوع شخصية قاعدة وباقي اللي معاها واقفين من غير سبب واضح في التعليق. نوّع `camera` و`position` و`emotion` مع تصاعد الأحداث ولا تكرر نفس الاختيار أكتر من مشهدين ورا بعض.
{numbers_rule}
17. العنوان `title`: قصير ومباشر (حد أقصى 60 حرف) من غير حرق للمفاجأة.
18. العربيات: لو المشهد فيه شخص سايق عربية (سباق، مطاردة، سيارة فائقة...) اكتب `vehicle` = "sports_car" وخلّي السايق أول شخصية في `characters` (هيظهر جوه عربية رياضية بتدخل المشهد). ما تذكرش سيارة في `on_screen_text` أو التعليق كمشهد بصري إلا ومعاها `vehicle`. أي مشهد من غير سيارة اكتب `vehicle` = "none". القيم المسموحة: "sports_car" أو "none" فقط.
18. إيقاع الافتتاحية (أول جزء فقط): أول 45 ثانية (أول 8 مشاهد تقريباً) لازم تكون سريعة: جمل قصيرة 8 إلى 14 كلمة، قطع كل 4–5 ثواني، أول مشهدين هوك صادم أو سؤال محيّر، وممنوع المقدمات البطيئة والوصف الطويل. بعدها ارجع للإيقاع الطبيعي.
19. السر: لو في "السر" في خطة القصة، المشاهد لازم يعرف إن فيه سر من أول مشهدين (الجزء الأول)، من غير ما تكشفه. في الأجزاء اللي بعدها، كل 6 إلى 8 مشاهد تقريباً رجّع التشويق بتلميح قصير أو تذكير بالسر (مختلف الصياغة كل مرة، من غير حشو)، ولا تكشف السر إلا في آخر مشاهد الجزء الأخير.
20. حقل `summary`: ملخص من 3 إلى 5 جمل لأهم الأحداث اللي حصلت في هذا الجزء بالترتيب (مش وصف مشاهد) عشان الجزء اللي بعده يكمّل منها بدون تكرار.
21. الأزياء (`outfit` لكل شخصية في كل مشهد، إلزامي): الأصل `default` (زي الشخصية الأصلي). غيّره فقط لما القصة تقتضي: تبقى غنية فـ rich، تفلس أو تتشرّد فـ poor، تتحبس فـ prison، تشتغل شغلانة معينة فالزي المناسب. الأزياء المتاحة:
{outfit_list}
   خلّي الزي ثابت للشخصية طول ما حالتها مستمرة (prison طول فترة السجن مثلاً)، ومتغيّروش من غير سبب في الأحداث. الزي للبشر فقط؛ الحيوانات والسيارات `default`. ولما زي شخصية يتغيّر لمّح لده بجملة قصيرة في التعليق (مثلاً: لبس بدلة فخمة، لبس زي السجن).
22. الأغراض (`prop` لكل شخصية في كل مشهد، إلزامي): خلّي المشاهد واقعية: لو التعليق أو الحدث فيه شخصية بتستخدم حاجة (بتتكلم في التليفون، بتاكل بيتزا، بتشرب قهوة، بتقرا كتاب، ماسكة فلوس، شايلة شنطة، بتشتغل على لابتوب...) لازم تكتب اسم الغرض في `prop` بتاعها وهيظهر فعلاً في إيدها أو قدامها ومعاه حركة مناسبة (التليفون على ودنها وهي بتتكلم، الأكل بيتحط عند بقها). غرض واحد بس لكل شخصية، والأغراض المتاحة:
{prop_list}
   اكتب `none` لما مفيش غرض. اللي الشخصية بتستخدمه لازم يتطابق مع كلام التعليق في نفس المشهد، وكرّره في المشاهد المتتالية طول ما النشاط مستمر (مثلاً بتاكل بيتزا لمدة مشهدين)، وشيله لما النشاط يخلص. ما تحطش غرض من غير سبب واضح، والأغراض للبشر فقط (مش الحيوانات ولا السيارات).
23. أغراض المشهد الكبيرة (`objects` في كل مشهد، إلزامي، ممكن تكون قايمة فاضية []): لو الأحداث بتحصل حوالين جهاز أو أثاث (فتح التلاجة، غسيل الأطباق، الغسيل، الطبخ، التلفزيون، سحب فلوس من الصراف، فتح الخزنة، العزف على البيانو...) ضيفه هنا بدل ما تكتفي بالوصف، وهيظهر على الأرض في المشهد. كل غرض فيه `name` و`position` (left/center/right، الأفضل في الجنب الفاضي بعيد عن الشخصيات) و`active`: true لما الشخصية بتستخدمه دلوقتي (الباب مفتوح، الشاشة شغالة، الشعلة منوّرة) وfalse لو مجرد موجود. حد أقصى غرضين في المشهد. ما تكررش غرض موجود أصلاً في الخلفية (مثلاً التلاجة والبوتاجاز في خلفية المطبخ، الكنبة والتلفزيون في الصالون، السرير في أوضة النوم، المكتبة في المكتبة): الأجهزة هنا للمواضع اللي الخلفية ما فيهاش الغرض ده. حطّ الشخصية اللي بتستخدمه في الجنب القريب منه. الأغراض المتاحة:
{object_list}
"""

    if part_number == total_parts:
        ending_rule = (
            "هذا هو الجزء الأخير ولازم يقفل القصة بنهاية قوية ومرضية:\n"
            "- المشاهد الأخيرة (آخر 5 تقريباً): ذروة ← كشف السر والمفاجأة بوضوح (هنا بس يتعرف السر لأول مرة) وربطهم بالتلميحات اللي اتزرعت ← عواقب/حل للصراع الأساسي ← خاتمة مؤثرة.\n"
            "- كل خيط اتفتح في القصة لازم يتقفل. ممنوع نهاية مبتورة أو سؤال من غير إجابة أو إنهاء مفاجئ.\n"
            "- آخر مشهد: جملة ختامية لافتة تلخّص المعنى/الدرس، وبعدها توقف تماماً."
        )
    else:
        ending_rule = (
            "لا تنهِ القصة. اختم الجزء عند نقطة تحوّل مهمة تدفع للجزء التالي بشكل طبيعي، "
            "بدون كلمة يتبع وبدون تلخيص ختامي، وبدون ما تكشف المفاجأة الكبرى بدري."
        )
    opening_rule = (
        "هذا أول جزء: ابدأ بهوك قوي في أول مشهدين، وفيهم أعلن وجود السر بجملة \"إعلان وجود السر\" من الخطة (بصياغتك) من غير ما تكشفه، ثم عرّف بالبطل والمكان والمشكلة بسرعة ووضوح."
        if part_number == 1
        else "هذا جزء من وسط/نهاية القصة: كمّل مباشرة من آخر حدث في ملخص ما سبق من غير مقدمات ولا إعادة."
    )
    tail = "\n".join(f"- {t}" for t in (previous_tail or [])[-3:])

    prompt = f"""
الموضوع الأساسي: {topic}
الجزء الحالي: {part_number} من {total_parts}
عدد المشاهد المطلوبة في هذا الجزء: تقريباً {scenes_per_part} مشهد.

===== خطة القصة =====
{_outline_text(outline, part_number, total_parts)}

===== ملخص ما سبق (لا تكرر أي حدث منه) =====
{previous_summary if previous_summary else "بداية القصة."}
{("آخر تعليقات في الجزء السابق (كمّل بعدها مباشرة):\n" + tail) if tail else ""}

الشخصيات المعروفة (استخدم نفس الأسماء): {', '.join(chars) or 'اختر أنت'}
{char_block}{outfit_block}
{bg_block}المؤثرات الصوتية المتاحة: {', '.join(sfx_available) or 'لا يوجد (اترك sfx فارغاً)'}

{opening_rule}
{ending_rule}
"""

    response = client.models.generate_content(
        model=model_name,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=system_instruction,
            response_mime_type="application/json",
            response_schema=get_response_schema(),
            temperature=0.8,
            **_thinking_off(model_name),
        ),
    )
    if not response.text:
        raise ValueError("Gemini رجّع رد فاضي (غالباً فلتر أمان أو ضغط على الـ API).")

    data = json.loads(response.text)
    data["title"] = short_title(data.get("title", ""))
    scenes = data.get("scenes") or []
    if not scenes:
        raise ValueError("Gemini لم يُرجع أي مشاهد.")

    # تنظيف وتأمين القيم لتفادي أي قيمة خارجة عن القاموس
    sfx_set = set(sfx_available)
    for idx, sc in enumerate(scenes, start=1):
        sc["id"] = idx
        sc["background"] = safe_name(sc.get("background") or "") or "bg_room"
        if sc.get("camera") not in ALLOWED_CAMERAS:
            sc["camera"] = "static"
        try:
            dur = int(sc.get("duration_hint") or 5)
        except (TypeError, ValueError):
            dur = 5
        sc["duration_hint"] = min(max(dur, 3), 12)
        sc["sfx"] = sc.get("sfx") if sc.get("sfx") in sfx_set else ""
        sc["vehicle"] = "sports_car" if str(sc.get("vehicle") or "").startswith("sports_car") else ""
        sc["narration"] = (sc.get("narration") or "").strip()
        sc["on_screen_text"] = _clean_caption(sc.get("on_screen_text") or "")
        sc["characters"] = (sc.get("characters") or [])[:3]
        for ch in sc["characters"]:
            if ch.get("emotion") not in ALLOWED_EMOTIONS:
                ch["emotion"] = "neutral"
            if ch.get("action") not in ALLOWED_ACTIONS:
                ch["action"] = "idle"
            if ch.get("position") not in ALLOWED_POSITIONS:
                ch["position"] = "center"
            ch["name"] = safe_name(ch.get("name") or "") or "hero"
            ch["talking"] = bool(ch.get("talking"))
            ch["head_number"] = _clean_head_number(ch.get("head_number")) if use_numbers else ""
            if ch.get("outfit") not in ALLOWED_OUTFITS:
                ch["outfit"] = ""
            if ch.get("prop") not in ALLOWED_PROPS:
                ch["prop"] = "none"

    data["outfit_state"] = normalize_outfits(scenes, outfit_state)
    return data
