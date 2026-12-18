import json
import os
import re

from google import genai
from google.genai import types

from engine.assets_manager import safe_name, scan_assets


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


DEFAULT_MODEL = "gemini-3.5-flash-lite"
DEFAULT_FALLBACKS = "gemini-flash-lite-latest,gemini-flash-latest"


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
ALLOWED_ACTIONS = ["idle", "walk", "idle_shake", "pop_in"]
ALLOWED_CAMERAS = ["static", "zoom_in_slow", "snap_zoom_face", "pan_right", "pan_left"]
ALLOWED_POSITIONS = ["left", "center", "right", "left_to_center"]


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
        },
        "required": ["name", "position", "action", "emotion", "talking"],
    }
    scene = {
        "type": "OBJECT",
        "properties": {
            "id": {"type": "INTEGER"},
            "background": {"type": "STRING"},
            "camera": {"type": "STRING", "enum": ALLOWED_CAMERAS},
            "duration_hint": {"type": "INTEGER"},
            "sfx": {"type": "STRING"},
            "narration": {"type": "STRING"},
            "characters": {"type": "ARRAY", "items": character},
            "on_screen_text": {"type": "STRING"},
        },
        "required": ["id", "background", "camera", "duration_hint", "sfx",
                     "narration", "characters", "on_screen_text"],
    }
    return {
        "type": "OBJECT",
        "properties": {"title": {"type": "STRING"}, "scenes": {"type": "ARRAY", "items": scene}},
        "required": ["title", "scenes"],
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


def _countdown_up() -> bool:
    """اتجاه العدّاد: COUNTDOWN_MODE=up (الافتراضي، بيزيد) أو down (بينزل). مصدر واحد للصوت والشاشة."""
    return os.environ.get("COUNTDOWN_MODE", "up").strip().lower() != "down"


def normalize_countdowns(scenes: list[dict], start_seconds: int | None = None, up: bool | None = None) -> None:
    """
    كل مشهد خلفيته bg_countdown بياخد scene["countdown"] = {"from": s, "to": s}.
    الوقت بيتحسب من زمن الفيديو الحقيقي: كل المشاهد (حتى اللي مش عدّاد) بتحرّك العدّاد،
    فالرقم بيتغيّر عبر الحلقة كلها بدل ما يفضل ثابت جنب 5 دقايق.
    الاتجاه من COUNTDOWN_MODE (up/down) ونفس الاتجاه بيتقال للـ AI في الـ prompt عشان الصوت يطابق الشاشة.
    بيحترم أي وقت صريح مذكور في الكابشن (بيعيد ضبط الساعة عنده).
    """
    up = _countdown_up() if up is None else up
    default_start = 0 if up else 300
    env_start = os.environ.get("COUNTDOWN_START")
    cur = float(start_seconds if start_seconds is not None else (env_start if env_start not in (None, "") else default_start))
    sign = 1 if up else -1
    for sc in scenes:
        dur = _estimate_seconds(sc)
        if sc.get("background") != "bg_countdown":
            sc.pop("countdown", None)
            cur = max(0.0, cur + sign * dur)   # الوقت بيعدّي حتى والمشهد مش عدّاد
            continue
        said = parse_time_phrase(sc.get("on_screen_text", ""))
        if said is not None:
            cur = float(said)
        nxt = max(0.0, cur + sign * dur)
        sc["countdown"] = {"from": int(round(cur)), "to": int(round(nxt))}
        cur = nxt
        # الشخصية بتتحط على اليمين عشان ما تغطيش أرقام العدّاد اللي في نص الشاشة
        chars = sc.get("characters") or []
        if len(chars) == 1 and chars[0].get("position") == "center" and chars[0].get("action") != "walk":
            chars[0]["position"] = "right"


def fix_scene_consistency(scenes: list[dict], available_bgs: set[str], available_sfx: set[str],
                          n_characters: int = 1) -> None:
    """يخلّي الكابشن/الخلفية/المؤثر متسقين مع بعض (بدون استدعاء Gemini تاني)."""
    for sc in scenes:
        cap = sc.get("on_screen_text", "") or ""
        # 1) كابشن بيدّعي حاجة مش ممكن نعرضها
        if cap and n_characters <= 1 and _UNSUPPORTED_VISUALS_RE.search(cap):
            sc["on_screen_text"] = cap = ""
        # 2) الخلفية لازم تطابق الكابشن
        if _BOX_RE.search(cap) and sc.get("background") not in {"bg_box_closeup", "bg_attic"} \
                and "bg_box_closeup" in available_bgs:
            sc["background"] = "bg_box_closeup"
        elif (_TIME_RE.search(cap) or parse_time_phrase(cap) is not None) and "bg_countdown" in available_bgs and sc.get("background") != "bg_countdown":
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


def finalize_scenes(scenes: list[dict], assets_dir: str | None = None) -> list[dict]:
    """نقطة دخول واحدة: تنضيف نهائي لكل مشاهد الحلقة (آمن لو اتنادى أكتر من مرة)."""
    assets_dir = assets_dir or os.environ.get("ASSETS_DIR", "assets")
    avail = scan_assets(assets_dir)
    for sc in scenes:
        sc["on_screen_text"] = _clean_caption(sc.get("on_screen_text", ""))
    fix_scene_consistency(scenes, set(avail["backgrounds"]), set(avail["sfx"]), len(avail["characters"]))
    diversify_scenes(scenes)
    normalize_countdowns(scenes)
    return scenes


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
) -> dict:
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise ValueError("GEMINI_API_KEY غير مضبوط في متغيرات البيئة.")
    model_name = model_name or pick_model(attempt)
    assets_dir = assets_dir or os.environ.get("ASSETS_DIR", "assets")

    client = genai.Client(api_key=api_key)

    # الأصول المتاحة + اللي اتستخدم في الأجزاء السابقة (عشان الأسماء تفضل ثابتة)
    avail = scan_assets(assets_dir)
    chars = sorted(set(known_characters or []) | set(avail["characters"]))
    bgs = sorted(set(known_backgrounds or []) | set(avail["backgrounds"]))
    sfx_available = avail["sfx"]

    dialect_rule = (
        "اللهجة: الـ narration والـ on_screen_text بنفس اللهجة بالظبط، عامية مصرية بسيطة (بدون خلط مع فصحى ثقيلة)."
        if os.environ.get("STORY_DIALECT", "egyptian").lower() != "msa"
        else "اللهجة: الـ narration والـ on_screen_text بنفس المستوى، فصحى مبسطة (بدون كلمات عامية)."
    )

    if _countdown_up():
        time_rule = ("لا تكتب وقتاً محدداً في `on_screen_text` إلا في مشهد عدّاد. العدّاد على الشاشة **بيزيد** مع الوقت (يبدأ من 00:00 ويطلع)، "
                     "فأي كلام في narration عن العدّاد أو الرقم لازم يقول إنه بيزيد/بيطلع، ولا تقل إنه بينزل أو بيقل أو باقي كذا.")
    else:
        time_rule = ("لا تكتب وقتاً محدداً في `on_screen_text` إلا في مشهد عدّاد، والأوقات لازم تنزل بالترتيب (5 دقائق ثم أقل). "
                     "العدّاد على الشاشة **بينزل** مع الوقت، فأي كلام في narration عن العدّاد لازم يقول إنه بينزل/بيقل، ولا تقل إنه بيزيد.")

    system_instruction = f"""
أنت كاتب سيناريو لفيديوهات كرتون طويلة على يوتيوب بأسلوب القصص الحياتية والمفارقات والمفاجآت (Storytime & Twists).
مهمتك إخراج سيناريو مقسّم لمشاهد قصيرة (كل مشهد تقريباً 5 إلى 10 ثواني من الكلام، أي 12 إلى 28 كلمة).

قواعد إلزامية:
1. استخدم فقط هذه القيم في الحقول:
   - emotion: {ALLOWED_EMOTIONS}
   - action: {ALLOWED_ACTIONS}
   - camera: {ALLOWED_CAMERAS}
   - position: {ALLOWED_POSITIONS}
2. في الجزء الأول (part_number == 1): ابدأ بهوك قوي جداً ومثير للفضول في أول مشهدين بدون مقدمات مملة.
3. اجعل ردود الفعل (`emotion` و `camera`) متغيرة ومتناسقة مع أحداث القصة وتصاعد التوتر والمفاجآت لتجنب الملل.
4. `on_screen_text` يجب أن يكون نصاً قصيراً جداً (من كلمتين إلى 6 كلمات) أو فارغاً `""` إذا لم يكن هناك داعٍ.
5. اللغة: عربية طبيعية جذابة مناسبة للتعليق الصوتي (حقل narration فقط). باقي الحقول بالإنجليزية.
6. أسماء الشخصيات (`name`): إنجليزية snake_case بحروف صغيرة (مثل hero, mother, boss)، ثابتة طوال القصة، من 1 إلى 3 شخصيات في المشهد.
7. أسماء الخلفيات (`background`): إنجليزية snake_case تبدأ بـ bg_ (مثل bg_room, bg_street_night). أعد استخدام نفس الخلفيات بين المشاهد ولا تتجاوز 8 خلفيات مختلفة في القصة كلها.
8. `sfx`: اختر فقط من قائمة المؤثرات المتاحة، أو اتركه فارغاً "" إن لم يناسب أي منها.
9. `duration_hint` بالثواني (من 4 إلى 10).
10. ممنوع كتابة كلمة "يتبع" أو "نهاية الجزء" أو أي علامة استكمال في أي حقل. الفيديو النهائي قطعة واحدة متصلة.
11. `on_screen_text` لازم يوصف شيئاً يظهر فعلاً على الشاشة بالأصول المتاحة فقط (الشخصيات والخلفيات المذكورة في الطلب).
    لا تذكر أقنعة أو أشخاصاً أو وحوشاً أو أشياء ما عندنا لها أصل بصري. لو الحدث صوت (خطوات، ضحكة) اختر `sfx` مناسب له.
12. الخلفية لازم تطابق نص الشاشة: الصندوق ← bg_box_closeup أو bg_attic، والعد التنازلي/الوقت ← bg_countdown (لو متاحة).
    {time_rule}
13. {dialect_rule}
14. نوّع بين المشاهد: غيّر الخلفية كل 3 مشاهد على الأكثر، ولا تكرر نفس الجملة أو نفس رد الفعل أكتر من مشهدين ورا بعض،
    وبدّل `camera` و`position` و`emotion` مع تصاعد الأحداث.
"""

    prompt = f"""
الموضوع الأساسي: {topic}
الجزء الحالي: {part_number} من {total_parts}
عدد المشاهد المطلوبة في هذا الجزء: تقريباً {scenes_per_part} مشهد.
ملخص ما سبق: {previous_summary if previous_summary else "بداية القصة."}

الشخصيات المستخدمة/المتاحة (استخدم نفس الأسماء): {', '.join(chars) or 'لا يوجد بعد — اختر أنت'}
الخلفيات المستخدمة/المتاحة (أعد استخدامها): {', '.join(bgs) or 'لا يوجد بعد — اختر أنت'}
المؤثرات الصوتية المتاحة: {', '.join(sfx_available) or 'لا يوجد (اترك sfx فارغاً)'}
{"هذا هو الجزء الأخير: اختم القصة بنهاية مرضية أو مفاجأة قوية (بدون كلمة يتبع)." if part_number == total_parts else "لا تنهِ القصة؛ اترك الأحداث مفتوحة للجزء التالي لكن بدون كتابة كلمة يتبع في أي مشهد، وأكمل الحدث بشكل طبيعي."}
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

    return data
