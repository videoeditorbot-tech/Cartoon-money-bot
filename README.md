# Cartoon Bot

بوت تليجرام لإنتاج فيديوهات كرتون 2D طويلة (Gemini + Pillow + edge-tts + FFmpeg).

## التشغيل
1. ثبّت FFmpeg على السيرفر (مش من pip): `apt install ffmpeg fonts-noto-core`
2. `pip install -r requirements.txt`
3. اضبط المتغيرات ثم `python main.py`

## متغيرات البيئة
| المتغير | ملاحظة |
|---|---|
| `GEMINI_API_KEY`, `TELEGRAM_BOT_TOKEN` | إلزامي |
| `ADMIN_IDS` | أرقام مستخدمين تليجرام مفصولة بفاصلة (يقدروا يشغّلوا/يوقفوا/يرفعوا أصول). فاضي = الكل |
| `VAULT_CHAT_IDS`, `VAULT_BOT_TOKEN` | جروبات التخزين (اختياري) |
| `ARCHIVE_SCENES` | `true/false` أرشفة كل مشهد في المخزن |
| `TOTAL_PARTS`, `SCENES_PER_PART`, `TTS_VOICE` | حجم القصة والصوت |
| `RENDER_WORKERS` (2), `RENDER_RES` (1280x720), `RENDER_FPS` (12), `TTS_CONCURRENCY` (4), `UPLOAD_CONCURRENCY` (2) | ضبط السرعة |
| `GEMINI_MODEL`, `ASSETS_DIR` | اختياري |
| `STORY_DIALECT` | `egyptian` (افتراضي) أو `msa`: لهجة التعليق والكابشن (واحدة للاتنين) |
| `COUNTDOWN_START` | ثواني بداية العدّاد التنازلي (افتراضي 300 = 05:00) |
| `TITLE_MAX` | أقصى طول للعنوان بالحروف (افتراضي 60) |
| `FAST_INTRO` | `true` (افتراضي): أول 45 ثانية أسرع (مشاهد أقصر، كاميرا متنوّعة، مؤثرات، راوي أسرع). `false` لإيقافه |
| `INTRO_SECONDS`, `INTRO_TTS_RATE` | مدة المقدمة السريعة (45) وسرعة الراوي فيها (`+18%`، العادي `+5%`) |
| `THUMBNAIL` | `true` (افتراضي): توليد صورة مصغرة 1280x720 (<2MB) وإرسالها بعد الفيديو. `false` لإيقافها |

## الأوامر
`/video <فكرة>` · `/stop` (أو زر ⏹) · `/status` · `/assets` · `/delasset`

## الأصول
- ابعت الملف **كـ File** مع كابشن: `bg forest` · `char hero shock` · `sfx boom` — أو ZIP فيه `backgrounds/` و`characters/<name>/` و`sfx/`.
- أي خلفية/شخصية ناقصة بتتولّد تلقائياً. حط خط عربي (Cairo/Noto Sans Arabic) في `assets/fonts/` للكابشن.

## حد تليجرام
البوتات لا ترفع أكتر من 50MB، فالفيديو الطويل بيتقسّم تلقائياً لأجزاء. للدمج:
`ffmpeg -f concat -safe 0 -i list.txt -c copy full.mp4`
