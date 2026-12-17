import json
import os
from google import genai
from google.genai import types

ALLOWED_EMOTIONS = ["neutral", "talk", "happy", "shock", "angry", "thinking"]
ALLOWED_ACTIONS = ["idle", "walk", "idle_shake", "pop_in"]
ALLOWED_CAMERAS = ["static", "zoom_in_slow", "snap_zoom_face", "pan_right", "pan_left"]


def get_scene_schema() -> types.Schema:
    character_schema = types.Schema(
        type=types.Type.OBJECT,
        properties={
            "name": types.Type.STRING,
            "position": types.Type.STRING,
            "action": types.Type.STRING,
            "emotion": types.Type.STRING,
            "talking": types.Type.BOOLEAN,
        },
        required=["name", "position", "action", "emotion", "talking"],
    )

    scene_schema = types.Schema(
        type=types.Type.OBJECT,
        properties={
            "id": types.Type.INTEGER,
            "background": types.Type.STRING,
            "camera": types.Type.STRING,
            "duration_hint": types.Type.INTEGER,
            "sfx": types.Type.STRING,
            "narration": types.Type.STRING,
            "characters": types.Type.ARRAY,
            "on_screen_text": types.Type.STRING,
        },
        required=[
            "id",
            "background",
            "camera",
            "duration_hint",
            "sfx",
            "narration",
            "characters",
            "on_screen_text",
        ],
    )
    # تحديد عناصر مصفوفة الشخصيات بدقة
    scene_schema.properties["characters"].items = character_schema

    return types.Schema(
        type=types.Type.OBJECT,
        properties={
            "title": types.Type.STRING,
            "scenes": types.Type.ARRAY,
        },
        required=["title", "scenes"],
    )


def generate_story_part(
    topic: str,
    part_number: int = 1,
    total_parts: int = 1,
    scenes_per_part: int = 25,
    previous_summary: str = "",
    model_name: str = "gemini-2.5-flash",
) -> dict:
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise ValueError("GEMINI_API_KEY غير مضبوط في متغيرات البيئة.")

    client = genai.Client(api_key=api_key)

    schema = get_scene_schema()
    schema.properties["scenes"].items = types.Schema(
        type=types.Type.OBJECT,
        properties={
            "id": types.Type.INTEGER,
            "background": types.Type.STRING,
            "camera": types.Type.STRING,
            "duration_hint": types.Type.INTEGER,
            "sfx": types.Type.STRING,
            "narration": types.Type.STRING,
            "characters": types.Type.ARRAY,
            "on_screen_text": types.Type.STRING,
        },
        required=[
            "id",
            "background",
            "camera",
            "duration_hint",
            "sfx",
            "narration",
            "characters",
            "on_screen_text",
        ],
    )
    schema.properties["scenes"].items.properties["characters"].items = types.Schema(
        type=types.Type.OBJECT,
        properties={
            "name": types.Type.STRING,
            "position": types.Type.STRING,
            "action": types.Type.STRING,
            "emotion": types.Type.STRING,
            "talking": types.Type.BOOLEAN,
        },
        required=["name", "position", "action", "emotion", "talking"],
    )

    system_instruction = f"""
أنت كاتب سيناريو لفيديوهات كرتون طويلة على يوتيوب بأسلوب القصص الحياتية والمفارقات والمفاجآت (Storytime & Twists).
مهمتك إخراج سيناريو مقسّم لمشاهد قصيرة (كل مشهد تقريباً 5 إلى 10 ثواني من الكلام).

قواعد إلزامية:
1. استخدم فقط هذه القيم في الحقول:
   - emotion: {ALLOWED_EMOTIONS}
   - action: {ALLOWED_ACTIONS}
   - camera: {ALLOWED_CAMERAS}
2. في الجزء الأول (part_number == 1): ابدأ بهوك قوي جداً ومثير للفضول في أول مشهدين بدون مقدمات مملة.
3. اجعل ردود الفعل (`emotion` و `camera`) متغيرة ومتناسقة مع أحداث القصة وتصاعد التوتر والمفاجآت لتجنب الملل.
4. `on_screen_text` يجب أن يكون نصاً قصيراً جداً (من كلمتين إلى 6 كلمات) أو فارغاً `""` إذا لم يكن هناك داعٍ.
5. اللغة: عربية طبيعية جذابة مناسبة للتعليق الصوتي.
"""

    prompt = f"""
الموضوع الأساسي: {topic}
الجزء الحالي: {part_number} من {total_parts}
عدد المشاهد المطلوبة في هذا الجزء: تقريباً {scenes_per_part} مشهد.
ملخص ما سبق: {previous_summary if previous_summary else "بداية القصة."}
"""

    response = client.models.generate_content(
        model=model_name,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=system_instruction,
            response_mime_type="application/json",
            response_schema=schema,
            temperature=0.8,
        ),
    )

    data = json.loads(response.text)

    # تنظيف وتأمين القيم لتفادي أي قيمة خارجة عن القاموس
    for idx, sc in enumerate(data.get("scenes", []), start=1):
        sc["id"] = idx
        if sc.get("camera") not in ALLOWED_CAMERAS:
            sc["camera"] = "static"
        if sc.get("duration_hint") is None or sc["duration_hint"] < 2:
            sc["duration_hint"] = 5
        for ch in sc.get("characters", []):
            if ch.get("emotion") not in ALLOWED_EMOTIONS:
                ch["emotion"] = "neutral"
            if ch.get("action") not in ALLOWED_ACTIONS:
                ch["action"] = "idle"
            if not ch.get("name"):
                ch["name"] = "hero"

    return data
