import json
import os

from google import genai
from google.genai import types

from engine.assets_manager import safe_name, scan_assets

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
) -> dict:
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise ValueError("GEMINI_API_KEY غير مضبوط في متغيرات البيئة.")
    model_name = model_name or os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
    assets_dir = assets_dir or os.environ.get("ASSETS_DIR", "assets")

    client = genai.Client(api_key=api_key)

    # الأصول المتاحة + اللي اتستخدم في الأجزاء السابقة (عشان الأسماء تفضل ثابتة)
    avail = scan_assets(assets_dir)
    chars = sorted(set(known_characters or []) | set(avail["characters"]))
    bgs = sorted(set(known_backgrounds or []) | set(avail["backgrounds"]))
    sfx_available = avail["sfx"]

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
"""

    prompt = f"""
الموضوع الأساسي: {topic}
الجزء الحالي: {part_number} من {total_parts}
عدد المشاهد المطلوبة في هذا الجزء: تقريباً {scenes_per_part} مشهد.
ملخص ما سبق: {previous_summary if previous_summary else "بداية القصة."}

الشخصيات المستخدمة/المتاحة (استخدم نفس الأسماء): {', '.join(chars) or 'لا يوجد بعد — اختر أنت'}
الخلفيات المستخدمة/المتاحة (أعد استخدامها): {', '.join(bgs) or 'لا يوجد بعد — اختر أنت'}
المؤثرات الصوتية المتاحة: {', '.join(sfx_available) or 'لا يوجد (اترك sfx فارغاً)'}
{"هذا هو الجزء الأخير: اختم القصة بنهاية مرضية أو مفاجأة قوية." if part_number == total_parts else "لا تنهِ القصة؛ اترك الأحداث مفتوحة للجزء التالي."}
"""

    config = types.GenerateContentConfig(
        system_instruction=system_instruction,
        response_mime_type="application/json",
        response_schema=get_response_schema(),
        temperature=0.8,
    )
    # لو الموديل اتقفل (404 / no longer available) جرّب البدائل بالترتيب
    candidates = list(dict.fromkeys([model_name, "gemini-3.5-flash-lite"]))
    response, last_err = None, None
    for m in candidates:
        try:
            response = client.models.generate_content(model=m, contents=prompt, config=config)
            break
        except Exception as e:  # noqa: BLE001
            last_err = e
            msg = str(e)
            if "404" in msg or "NOT_FOUND" in msg or "no longer available" in msg:
                continue
            raise
    if response is None:
        raise last_err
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
        words = (sc.get("on_screen_text") or "").split()
        sc["on_screen_text"] = " ".join(words[:6])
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
