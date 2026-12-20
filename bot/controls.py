"""
bot/controls.py — أزرار إيقاف/إيقاف مؤقت الفيديو + رفع/إدارة الأصول من تليجرام.
مكتوب لـ python-telegram-bot v20+.

متغير بيئة اختياري:
  ADMIN_IDS=123456,789012   (مين يقدر يرفع أصول ويوقف؛ لو فاضي الكل يقدر)
  ASSETS_DIR=assets
"""
import asyncio
import json
import os
import tempfile
import threading
import time
from pathlib import Path

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    CallbackQueryHandler, CommandHandler, ContextTypes, MessageHandler, filters,
)

from engine.assets_manager import (
    IMG_EXT, AUDIO_EXT, KINDS, delete_asset, import_audio, import_image,
    import_zip, parse_caption, safe_name, scan_assets,
)
from pipeline.story_pipeline import run_cartoon_episode_pipeline

ASSETS_DIR = os.getenv("ASSETS_DIR", "assets")
ADMIN_IDS = {int(x) for x in os.getenv("ADMIN_IDS", "").replace(" ", "").split(",") if x.isdigit()}
STOP_BTN = InlineKeyboardButton("⏹ إيقاف الفيديو", callback_data="stop_job")
RECOVER_KB = InlineKeyboardMarkup([
    [InlineKeyboardButton("▶️ استكمال الحلقة", callback_data="do_continue")],
    [InlineKeyboardButton("📤 ابعت الفيديو المجمع", callback_data="do_sendlast")],
])
SENDLAST_KB = InlineKeyboardMarkup([[InlineKeyboardButton("📤 ابعت الفيديو المجمع", callback_data="do_sendlast")]])
PAUSE_KB = InlineKeyboardMarkup([[InlineKeyboardButton("⏸ إيقاف مؤقت", callback_data="pause_job"), STOP_BTN]])
RESUME_KB = InlineKeyboardMarkup([[InlineKeyboardButton("▶️ استئناف", callback_data="resume_job"), STOP_BTN]])

# ---- حالة الحلقة الجارية: بتتحفظ عشان /continue يكمّل بعد أي restart أو drop للسيرفر ----
from engine.tg_stream import reply_media
from engine.compress import compress_video

JOB_STATE = Path("temp") / "job_state.json"


async def safe_answer(q, *args, **kwargs) -> None:
    """q.answer من غير ما يوقف الـ handler لو الضغطة قديمة (Query is too old بعد restart)."""
    try:
        await q.answer(*args, **kwargs)
    except Exception:  # noqa: BLE001
        pass


def save_job_state(chat_id: int, topic: str, kwargs: dict, auto_resumes: int | None = None) -> None:
    """auto_resumes: عدد مرات الاستكمال التلقائي بعد restart (None = احتفظ بالقديم لو ده استكمال، وصفّره لو حلقة جديدة).
    بيحافظ على مفتاح phase لنفس الحلقة (uploading/sent) عشان حماية اللفة اللانهائية ما تتمسحش."""
    try:
        prev = {}
        try:
            prev = json.loads(JOB_STATE.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            pass
        if auto_resumes is None:
            auto_resumes = int(prev.get("auto_resumes", 0)) if kwargs.get("resume") else 0
        same_episode = prev.get("topic") == topic
        JOB_STATE.parent.mkdir(parents=True, exist_ok=True)
        safe = {k: v for k, v in kwargs.items() if isinstance(v, (str, int, float, bool)) and k != "resume"}
        data = {"chat_id": chat_id, "topic": topic, "kwargs": safe, "auto_resumes": auto_resumes}
        if prev.get("phase") and same_episode and (kwargs.get("resume") or auto_resumes):
            data["phase"] = prev["phase"]
        tmp = JOB_STATE.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, JOB_STATE)
    except Exception:  # noqa: BLE001
        pass


def load_job_state() -> dict | None:
    try:
        st = json.loads(JOB_STATE.read_text(encoding="utf-8"))
        return st if st.get("topic") and (Path("temp") / "current_episode").exists() else None
    except Exception:  # noqa: BLE001
        return None


def clear_job_state() -> None:
    JOB_STATE.unlink(missing_ok=True)


def mark_job_phase(phase: str) -> None:
    """بيسجّل مرحلة الحلقة في ملف الحالة (uploading = الحلقة خلصت وبتتبعت، sent = اتبعتت) عشان restart وقت الإرسال ما يعيدش الإنتاج في لفة."""
    try:
        st = json.loads(JOB_STATE.read_text(encoding="utf-8"))
        st["phase"] = phase
        tmp = JOB_STATE.with_suffix(".tmp")
        tmp.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, JOB_STATE)
    except Exception:  # noqa: BLE001
        pass


class _ShimMessage:
    def __init__(self, bot, chat_id):
        self._bot, self._chat_id = bot, chat_id

    async def reply_text(self, text, **kw):
        return await self._bot.send_message(self._chat_id, text, **kw)

    async def reply_video(self, video, **kw):
        return await self._bot.send_video(self._chat_id, video, **kw)

    async def reply_document(self, document, **kw):
        return await self._bot.send_document(self._chat_id, document, **kw)

    async def reply_photo(self, photo, **kw):
        return await self._bot.send_photo(self._chat_id, photo, **kw)


class ChatShim:
    """بديل خفيف لـ Update: بنبدأ الإنتاج من غير رسالة من المستخدم (استكمال تلقائي بعد restart)."""

    def __init__(self, bot, chat_id: int):
        from types import SimpleNamespace
        self.effective_chat = SimpleNamespace(id=chat_id)
        self.effective_user = None
        self.effective_message = _ShimMessage(bot, chat_id)


AUTO_RESUME_MAX = int(os.getenv("AUTO_RESUME_MAX", "20"))  # أقصى عدد محاولات استكمال تلقائي جوه نفس التشغيل


HELP_ASSETS = (
    "📁 رفع أصول: ابعت الملف *كـ File/Document* (عشان الشفافية متضيعش) مع كابشن:\n"
    "`bg forest` ← خلفية\n"
    "`char hero shock` ← تعبير شخصية (بدون تعبير = neutral)\n"
    "`sfx boom` ← مؤثر صوتي\n"
    "أو ابعت ملف ZIP فيه فولدرات backgrounds/ و characters/<اسم>/ و sfx/\n\n"
    "/assets — عرض الأصول\n"
    "/delasset bg forest | char hero | char hero shock | sfx boom"
)


def is_admin(update: Update) -> bool:
    return not ADMIN_IDS or (update.effective_user and update.effective_user.id in ADMIN_IDS)


# ============================================================ إدارة الفيديو الجاري
class JobManager:
    """
    فيديو واحد في المرة. الـ pipeline بيشتغل كـ background task (مش جوه الـ handler)
    عشان زر الإيقاف والأوامر التانية تفضل شغالة أثناء الإنتاج.
    """

    def __init__(self):
        self.task: asyncio.Task | None = None
        self.cancel_event = threading.Event()
        self.pause_event = threading.Event()
        self.topic = ""
        self.started = 0.0

    @property
    def busy(self) -> bool:
        return self.task is not None and not self.task.done()

    @property
    def paused(self) -> bool:
        return self.busy and self.pause_event.is_set()

    def _kb(self) -> InlineKeyboardMarkup:
        return RESUME_KB if self.paused else PAUSE_KB

    async def start(self, update: Update, topic: str, vault=None, **pipeline_kwargs):
        if self.busy:
            await update.effective_message.reply_text(f"⏳ فيه فيديو شغال دلوقتي: {self.topic}", reply_markup=self._kb())
            return
        self.topic, self.started = topic, time.monotonic()
        if update.effective_chat:
            save_job_state(update.effective_chat.id, topic, pipeline_kwargs)
        self.cancel_event = threading.Event()
        self.pause_event = threading.Event()
        status = await update.effective_message.reply_text(f"🚀 بدأت إنتاج: {topic}", reply_markup=self._kb())
        self.task = asyncio.create_task(
            self._runner(update, status, topic, vault, pipeline_kwargs), name="video_job"
        )

    async def _runner(self, update, status, topic, vault, kwargs):
        last = {"text": ""}

        async def on_progress(msg: str):
            if msg == last["text"]:
                return
            last["text"] = msg
            try:
                await status.edit_text(msg, reply_markup=self._kb())
            except Exception:  # noqa: BLE001
                pass

        try:
            attempt = 0
            while True:
                run_kwargs = {**kwargs, "resume": True} if attempt else dict(kwargs)
                try:
                    result = await run_cartoon_episode_pipeline(
                        topic=topic, vault=vault, on_progress=on_progress,
                        cancel_event=self.cancel_event, pause_event=self.pause_event, assets_dir=ASSETS_DIR, **run_kwargs,
                    )
                    break
                except asyncio.CancelledError:
                    raise
                except Exception as e:  # noqa: BLE001
                    attempt += 1
                    # أخطاء إعداد مش هتتحل بالإعادة (مفتاح غلط) → ما نلفّش
                    if attempt > AUTO_RESUME_MAX or self.cancel_event.is_set() or "GEMINI_API_KEY" in str(e):
                        raise
                    delay = min(30 * attempt, 300)
                    last["text"] = ""
                    try:
                        await status.edit_text(
                            f"⚠️ حصل عطل: {str(e)[:160]}\n♻️ هكمّل تلقائياً من آخر نقطة بعد {delay}ث "
                            f"(محاولة {attempt}/{AUTO_RESUME_MAX}) — المشاهد اللي خلصت مش هتتعاد.",
                            reply_markup=self._kb())
                    except Exception:  # noqa: BLE001
                        pass
                    await asyncio.sleep(delay)
            await status.edit_text(f"✅ خلص: {result['title']} ({result['total_scenes']} مشهد)")
            mark_job_phase("uploading")  # لو السيرفر وقع من هنا لحد الإرسال: ما نعيدش الحلقة تلقائياً (لفة لا نهائية)
            parts = [Path(p) for p in result.get("final_parts") or [result["final_video_path"]]]
            small = Path(result["small_path"]) if result.get("small_path") else None
            recs = result.get("vault_records") or []
            rec_id = (recs[0] or {}).get("file_id") if recs else None
            sent = 0
            for n, part in enumerate(parts, start=1):
                if not part.exists():
                    continue
                cap = result["title"] + (f" — جزء {n}/{len(parts)} (الجودة الأصلية)" if len(parts) > 1 else "")
                try:
                    fid = rec_id if result.get("vault_matches_final") else None  # من المخزن: من غير رفع/رامات
                    await reply_media(update.effective_message, file_id=fid, path=part,
                                      kind="video" if len(parts) == 1 else "document", caption=cap)
                    sent += 1
                except Exception as e:  # noqa: BLE001
                    await update.effective_message.reply_text(f"⚠️ تعذّر إرسال الجزء {n}: {str(e)[:150]}")
            if len(parts) > 1 and not (small and small.exists()):
                # النسخة المضغوطة ما اتعملتش في الـ pipeline: جرّب تعملها هنا، ولو فشلت قول السبب صراحة
                final_p = Path(result["final_video_path"])
                if final_p.exists():
                    small = final_p.with_name(final_p.stem + "_small.mp4")
                    try:
                        await update.effective_message.reply_text("🗜️ بعمل النسخة الكاملة المضغوطة...")
                        await asyncio.get_running_loop().run_in_executor(
                            None, lambda: compress_video(str(final_p), dest=str(small)))
                    except Exception as e:  # noqa: BLE001
                        small.unlink(missing_ok=True)
                        small = None
                        await update.effective_message.reply_text(f"⚠️ فشل عمل النسخة المضغوطة: {str(e)[:300]}")
                else:
                    await update.effective_message.reply_text("⚠️ الفيديو الأصلي مش موجود على السيرفر، مقدرتش أعمل نسخة مضغوطة.")
            if small and small.exists():  # نسخة كاملة مضغوطة بجانب الأجزاء
                try:
                    fid = rec_id if result.get("vault_matches_small") else None
                    await reply_media(update.effective_message, file_id=fid, path=small, kind="video",
                                      caption=f"{result['title']} — 🗜️ نسخة كاملة مضغوطة في فيديو واحد")
                except Exception as e:  # noqa: BLE001
                    await update.effective_message.reply_text(f"⚠️ تعذّر إرسال النسخة المضغوطة: {str(e)[:150]}")
            thumb = result.get("thumbnail_path")
            if thumb and Path(thumb).exists():
                titles = result.get("titles") or []
                cap = "🖼️ صورة مصغّرة مقترحة (1280x720)"
                if titles:
                    cap += "\n🏷️ عناوين مقترحة (≤60 حرف):\n" + "\n".join(f"{i}) {t}" for i, t in enumerate(titles, 1))
                try:
                    await reply_media(update.effective_message, file_id=None, path=thumb, kind="photo", caption=cap[:1000])
                except Exception as e:  # noqa: BLE001
                    await update.effective_message.reply_text(f"⚠️ تعذّر إرسال الصورة المصغّرة: {str(e)[:120]}")
            if len(parts) > 1 and sent:
                await update.effective_message.reply_text(
                    "🧩 الأجزاء بالجودة الأصلية (حد تليجرام 50MB)، والنسخة المضغوطة فيديو واحد كامل. لدمج الأجزاء بدون فقد جودة:\n"
                    "ffmpeg -f concat -safe 0 -i list.txt -c copy full.mp4\n"
                    "(list.txt فيه سطر `file 'اسم_الجزء.mp4'` لكل جزء بالترتيب)")
            # امسح النسخة المحلية بس لو اتبعتت أو اتحفظت في المخزن
            if sent == len(parts) or result.get("vault_record"):
                clear_job_state()  # خلصت وانبعتت: مفيش حاجة تتكمّل
                for part in parts:
                    part.unlink(missing_ok=True)
                if small:
                    small.unlink(missing_ok=True)
                Path(result["final_video_path"]).unlink(missing_ok=True)
        except asyncio.CancelledError:
            try:
                await status.edit_text("⏹ تم إيقاف الفيديو وتنظيف الملفات المؤقتة.")
            except Exception:  # noqa: BLE001
                pass
        except Exception as e:  # noqa: BLE001
            try:
                await status.edit_text(f"❌ فشل الإنتاج: {str(e)[:300]}", reply_markup=RECOVER_KB if load_job_state() else None)
            except Exception:  # noqa: BLE001
                pass

    def stop(self) -> bool:
        if not self.busy:
            return False
        clear_job_state()  # إيقاف متعمَّد: ما نسألش عن استكمال بعدين
        self.cancel_event.set()
        self.pause_event.clear()
        self.task.cancel()
        return True

    def pause(self) -> bool:
        if not self.busy or self.pause_event.is_set():
            return False
        self.pause_event.set()
        return True

    def resume(self) -> bool:
        if not self.busy or not self.pause_event.is_set():
            return False
        self.pause_event.clear()
        return True

    async def on_pause_button(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        q = update.callback_query
        if not is_admin(update):
            await safe_answer(q, "مش مسموحلك توقف الفيديو", show_alert=True)
            return
        resuming = q.data == "resume_job"
        ok = self.resume() if resuming else self.pause()
        await safe_answer(q, ("▶️ تم الاستئناف" if resuming else "⏸ هيقف عند أقرب نقطة") if ok else "مفيش فيديو شغال")
        try:  # بدّل الزر فوراً بين إيقاف مؤقت / استئناف
            await q.edit_message_reply_markup(reply_markup=self._kb())
        except Exception:  # noqa: BLE001
            pass

    async def on_pause_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not is_admin(update):
            return
        ok = self.pause()
        await update.effective_message.reply_text(
            "⏸ هيقف مؤقتاً عند أقرب نقطة. /resume للاستئناف." if ok
            else ("الفيديو واقف مؤقتاً بالفعل." if self.paused else "مفيش فيديو شغال دلوقتي."))

    async def on_resume_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not is_admin(update):
            return
        await update.effective_message.reply_text("▶️ تم الاستئناف." if self.resume() else "مفيش فيديو واقف مؤقتاً.")

    async def on_stop_button(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        q = update.callback_query
        if not is_admin(update):
            await safe_answer(q, "مش مسموحلك توقف الفيديو", show_alert=True)
            return
        await safe_answer(q, "جاري الإيقاف..." if self.stop() else "مفيش فيديو شغال")

    async def on_stop_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not is_admin(update):
            return
        await update.effective_message.reply_text("⏹ جاري الإيقاف..." if self.stop() else "مفيش فيديو شغال دلوقتي.")


# ============================================================ الأصول
async def on_asset_upload(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.message
    if not msg or not is_admin(update):
        return

    doc, photo, audio = msg.document, (msg.photo[-1] if msg.photo else None), msg.audio
    fname = (doc.file_name if doc else audio.file_name if audio and audio.file_name else "") or ""
    ext = Path(fname).suffix.lower()
    is_zip = bool(doc and ext == ".zip")
    parsed = parse_caption(msg.caption or "")
    if not is_zip and not parsed:
        return  # مش رفع أصول، سيبه لباقي الـ handlers

    tg_file = await (doc or photo or audio).get_file()
    with tempfile.TemporaryDirectory() as tmp:
        src = str(Path(tmp) / ("upload" + (ext or ".jpg")))
        await tg_file.download_to_drive(src)
        try:
            if is_zip:
                counts = await asyncio.to_thread(import_zip, ASSETS_DIR, src)
                await msg.reply_text(
                    f"✅ تم الاستيراد: {counts['backgrounds']} خلفية، {counts['characters']} صورة شخصية، "
                    f"{counts['sfx']} مؤثر. (تخطّيت {counts['skipped']})"
                )
                return
            kind, name, emotion = parsed
            if kind == "sfx":
                dest = await asyncio.to_thread(import_audio, ASSETS_DIR, src, name)
            else:
                dest = await asyncio.to_thread(import_image, ASSETS_DIR, src, kind, name, emotion)
            note = "\n⚠️ اتبعتت كصورة عادية: تليجرام شال الشفافية. ابعتها كـ File." if (photo and kind == "characters") else ""
            await msg.reply_text(f"✅ اتحفظ: {dest.relative_to(ASSETS_DIR)}{note}")
        except Exception as e:  # noqa: BLE001
            await msg.reply_text(f"❌ فشل الاستيراد: {str(e)[:200]}")


async def cmd_assets(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return
    a = scan_assets(ASSETS_DIR)
    chars = "\n".join(f"  • {n}: {', '.join(e) or '—'}" for n, e in a["characters"].items()) or "  —"
    await update.effective_message.reply_text(
        f"🖼 خلفيات ({len(a['backgrounds'])}): {', '.join(a['backgrounds']) or '—'}\n\n"
        f"🧍 شخصيات ({len(a['characters'])}):\n{chars}\n\n"
        f"🔊 مؤثرات ({len(a['sfx'])}): {', '.join(a['sfx']) or '—'}\n\n" + HELP_ASSETS,
        parse_mode="Markdown",
    )


async def cmd_delasset(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return
    args = context.args or []
    if len(args) < 2 or args[0].lower() not in KINDS:
        await update.effective_message.reply_text("الاستخدام: /delasset bg forest  |  char hero  |  char hero shock  |  sfx boom")
        return
    kind, name = KINDS[args[0].lower()], safe_name(args[1])
    emotion = safe_name(args[2]) if len(args) > 2 else ""
    ok = bool(name) and delete_asset(ASSETS_DIR, kind, name, emotion or "")
    await update.effective_message.reply_text("🗑 اتحذف." if ok else "مش لاقي الأصل ده.")


# ============================================================ تسجيل في البوت
def register(app, jobs: JobManager):
    app.add_handler(CallbackQueryHandler(jobs.on_stop_button, pattern="^stop_job$"))
    app.add_handler(CallbackQueryHandler(jobs.on_pause_button, pattern="^(pause_job|resume_job)$"))
    app.add_handler(CommandHandler("stop", jobs.on_stop_command))
    app.add_handler(CommandHandler("pause", jobs.on_pause_command))
    app.add_handler(CommandHandler("resume", jobs.on_resume_command))
    app.add_handler(CommandHandler("assets", cmd_assets))
    app.add_handler(CommandHandler("delasset", cmd_delasset))
    app.add_handler(
        MessageHandler(filters.Document.ALL | filters.PHOTO | filters.AUDIO, on_asset_upload),
        group=1,
    )
