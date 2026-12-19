# التعديلات (صوت الراوي + العربية الرياضية)

## الملفات
| الملف | الإجراء |
|---|---|
| `engine/script_gen.py` | استبدله بالنسخة دي (هي نسختك الأحدث + التعديلات) |
| `engine/scene_fx.py` | ملف جديد، حطه جنب `renderer.py` |
| `engine/renderer.py` | **لازم تعدّله بإيدك** (5 تعديلات صغيرة تحت) أو طبّق `renderer.patch` |
| `pipeline/story_pipeline.py` | **مفيش فيه تعديل**: بيمرر المشهد كله لـ `render_scene` فحقل `vehicle` بيوصل لوحده |

> ما بعتّش `renderer.py` كامل لأن نسختك منه أحدث من اللي عندي (فيها `render_thumbnail` والحركة `run`)، وكنت هأمسح شغلك. الـ patch متعمل على النسخة القديمة، فلو `git apply` / `patch -p1` رفض hunk، طبّق السطور يدوي من اللي تحت.

## 1) صوت المؤثرات أعلى من الراوي
- السبب: `amix` كان بيجمع الراوي والمؤثر بنفس الوزن، وملفات الـ sfx أعلى بكتير من صوت الـ TTS (في الاختبار المؤثر كان أعلى من الراوي بحوالي 22dB).
- الإصلاح (`scene_fx.mix_filter`): الراوي بيتظبط على مستوى ثابت (loudnorm)، المؤثر بينزل لـ `SFX_VOLUME` (افتراضي 0.18)، وبينخفض أكتر وقت الكلام (ducking)، و`amix` بـ `normalize=0` + `alimiter`.
- بعد التعديل الراوي أعلى من المؤثر بحوالي 16dB في الاختبار. لو عايز المؤثرات أعلى أو أوطى: متغير البيئة `SFX_VOLUME` (من 0.02 لـ 1.0).

## 2) مشهد العربية الرياضية (كان بيظهر الشخصية بس)
- السبب: مفيش أصل عربية بسواق، والكابشن كان بيذكر "سيارة" من غير ما تتعرض.
- `script_gen.py`:
  - حقل جديد `vehicle` (`""` أو `"sports_car"`) في الـ schema وفي تنضيف المشاهد.
  - `assign_vehicles()` بتتنادى في `finalize_scenes` بعد `fill_cast`: أي كابشن/تعليق عن سيارة/عربية/سباق/سواقة ومفيش عربية في المشهد → `vehicle="sports_car"` + مؤثر `car_engine_rev` لو مفيش مؤثر. (`VEHICLE_AUTO=false` لإيقافها.)
  - قاعدة جديدة رقم 18 في برومبت Gemini: يكتب `vehicle` ويحط السايق أول شخصية.
- `scene_fx.draw_vehicle`: بيرسم عربية رياضية بالكود (من غير أصول جديدة): بتدخل من الشمال وتفرمل، العجلات بتلف، خطوط سرعة، الخلفية بتتحرك، وراس أول شخصية (السواق) بتظهر جوه الشباك بنفس تعبيرها. لو فيه شخصية تانية في المشهد العربية بتقف على الشمال.

## تعديلات `renderer.py` اليدوية
1. تحت الـ imports:
```python
from engine.scene_fx import draw_vehicle, mix_filter
```
2. في `render_scene`: استبدل سطر `"-filter_complex", "[1:a][2:a]amix=...[aout]",` بـ:
```python
"-filter_complex", mix_filter(),
```
3. بعد `characters = scene.get("characters", [])`:
```python
vehicle = str(scene.get("vehicle") or "").strip()
driver = characters[0] if (vehicle.startswith("sports_car") and characters) else None
```
4. حساب `bg_x` يبقى:
```python
if driver is not None:
    bg_x = int(progress * max_dx * 0.9)
else:
    bg_x = ...  # السطر الأصلي عندك زي ما هو
```
وأول سطر جوه `for ch in characters:`:
```python
if ch is driver:
    continue
```
5. قبل `canvas = apply_camera(...)`:
```python
if driver is not None:
    draw_vehicle(
        canvas, lambda n, e: resolve_character_sprite(assets_p, n, e, "idle", 0, fps, 600),
        driver, vehicle, i / fps, w, h, shift_left=len(characters) > 1)
```

## ملاحظات
- جربت `scene_fx` و`assign_vehicles` وتعديلات الـ renderer على نسخة الـ zip القديمة (مشهد تجريبي مرسوم + قياس الصوت). ما جربتش البوت كله ولا اتصال Gemini، وما جربتش `render_scene` بتاعك الأحدث.
- شكل العربية أقرب لعربية عادية بخط سباق وجناح؛ لو عايز شكل أكتر رياضي ارفع أصل أو صورة مرجعية.
