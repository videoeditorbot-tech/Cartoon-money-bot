"""
bot/controls.py — زر إيقاف الفيديو + رفع/إدارة الأصول من تليجرام.
مكتوب لـ python-telegram-bot v20+.

متغير بيئة اختياري:
  ADMIN_IDS=123456,789012   (مين يقدر يرفع أصول ويوقف؛ لو فاضي الكل يقدر)
  ASSETS_DIR=assets
"""
import asyncio
import html
import json
import os
import shutil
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
STOP_KB = InlineKeyboardMarkup([[InlineKeyboardButton("⏹ إيقاف الفيديو", callback_data="stop_job")]])

HELP_ASSETS = (
    "📁 رفع أصول: ابعت الملف <b>كـ File/Document</b> (عشان الشفافية متضيعش) مع كابشن:\n"
    "<code>bg forest</code> ← خلفية\n"
    "<code>char hero shock</code> ← تعبير شخصية (بدون تعبير = neutral)\n"
    "<code>sfx boom</code> ← مؤثر صوتي\n"
    "أو ابعت ملف ZIP فيه فولدرات backgrounds/ و characters/&lt;اسم&gt;/ و sfx/\n\n"
    "/assets — عرض الأصول\n"
    "/delasset bg forest | char hero | char hero shock | sfx boom"
)


def is_admin(update: Update) -> bool:
    return not ADMIN_IDS or (update.effective_user and update.effective_user.id in ADMIN_IDS)


# ============================================================ إدارة الفيديو الجاري
STATE_FILE = Path(os.getenv("STATE_DIR", "temp")) / "job_state.json"


class JobManager:
    """
    فيديو واحد في المرة. الـ pipeline بيشتغل كـ background task (مش جوه الـ handler)
    عشان زر الإيقاف والأوامر التانية تفضل شغالة أثناء الإنتاج.

    الاستكمال: الطلب بيتحفظ في STATE_FILE أول ما يبدأ، وبيتمسح بس لو الفيديو خلص
    أو إنت وقفته بـ /stop. أي إيقاف تاني (restart/crash) بيفضل الطلب محفوظ ويتكمّل.
    """

    def __init__(self):
        self.task: asyncio.Task | None = None
        self.cancel_event = threading.Event()
        self.topic = ""
        self.started = 0.0
        self.user_stopped = False

    # ---------------------------------------------------------- حالة محفوظة
    @staticmethod
    def load_state() -> dict | None:
        try:
            return json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return None

    @staticmethod
    def save_state(state: dict) -> None:
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = STATE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, STATE_FILE)

    @staticmethod
    def clear_state() -> None:
        STATE_FILE.unlink(missing_ok=True)

    @property
    def busy(self) -> bool:
        return self.task is not None and not self.task.done()

    # ---------------------------------------------------------- بدء / استكمال
    async def start(self, update: Update, topic: str, vault=None, **pipeline_kwargs):
        if self.busy:
            await update.message.reply_text(f"⏳ فيه فيديو شغال دلوقتي: {self.topic}", reply_markup=STOP_KB)
            return
        pending = self.load_state()
        if pending:
            await update.message.reply_text(
                f"⚠️ فيه فيديو متوقف لسه ما خلصش: {pending.get('topic', '')[:80]}\n"
                "ابعت /resume عشان تكمّله، أو /stop عشان تلغيه وتبدأ واحد جديد."
            )
            return
        state = {
            "topic": topic,
            "chat_id": update.effective_chat.id,
            "kwargs": pipeline_kwargs,
            "resume_count": 0,
            "launched_at": time.time(),
        }
        self.save_state(state)
        await self._launch(update.get_bot(), state, vault, resume=False, text=f"🚀 بدأت إنتاج: {topic}")

    async def resume(self, bot, vault=None, text: str = "♻️ بكمّل الفيديو من آخر نقطة وصلت لها...") -> bool:
        state = self.load_state()
        if not state or self.busy:
            return False
        state["launched_at"] = time.time()
        self.save_state(state)
        await self._launch(bot, state, vault, resume=True, text=text)
        return True

    async def _launch(self, bot, state: dict, vault, resume: bool, text: str):
        self.topic, self.started = state["topic"], time.monotonic()
        self.cancel_event = threading.Event()
        self.user_stopped = False
        status = await bot.send_message(state["chat_id"], text, reply_markup=STOP_KB)
        self.task = asyncio.create_task(
            self._runner(bot, state["chat_id"], status, state["topic"], vault, dict(state["kwargs"]), resume),
            name="video_job",
        )

    # ---------------------------------------------------------- التنفيذ
    async def _runner(self, bot, chat_id, status, topic, vault, kwargs, resume: bool):
        last = {"text": ""}

        async def on_progress(msg: str):
            if msg == last["text"]:
                return
            last["text"] = msg
            try:
                await status.edit_text(msg, reply_markup=STOP_KB)
            except Exception:  # noqa: BLE001
                pass

        try:
            result = await run_cartoon_episode_pipeline(
                topic=topic, vault=vault, on_progress=on_progress,
                cancel_event=self.cancel_event, assets_dir=ASSETS_DIR, resume=resume, **kwargs,
            )
            await status.edit_text(f"✅ خلص: {result['title']} ({result['total_scenes']} مشهد)")
            parts = [Path(p) for p in result.get("final_parts") or [result["final_video_path"]]]
            sent = 0
            for n, part in enumerate(parts, start=1):
                if not part.exists():
                    continue
                cap = result["title"] + (f" — جزء {n}/{len(parts)}" if len(parts) > 1 else "")
                try:
                    with open(part, "rb") as f:
                        if len(parts) == 1:
                            await bot.send_video(
                                chat_id, f, caption=cap, supports_streaming=True,
                                read_timeout=300, write_timeout=300, connect_timeout=30)
                        else:  # أجزاء: كـ ملفات عشان تتحمّل بجودتها الأصلية وتتدمج بعدين
                            await bot.send_document(
                                chat_id, f, caption=cap, read_timeout=300, write_timeout=300, connect_timeout=30)
                    sent += 1
                except Exception as e:  # noqa: BLE001
                    await bot.send_message(chat_id, f"⚠️ تعذّر إرسال الجزء {n}: {str(e)[:150]}")
            if len(parts) > 1 and sent:
                await bot.send_message(
                    chat_id,
                    "🧩 الفيديو اتقسّم بسبب حد تليجرام (50MB). لدمج الأجزاء بدون فقد جودة:\n"
                    "ffmpeg -f concat -safe 0 -i list.txt -c copy full.mp4\n"
                    "(list.txt فيه سطر `file 'اسم_الجزء.mp4'` لكل جزء بالترتيب)")
            # الفيديو اتسلّم (أو اتحفظ في المخزن): الطلب خلص، امسح الحالة المحفوظة
            if sent == len(parts) or result.get("vault_record"):
                self.clear_state()
                for part in parts:
                    part.unlink(missing_ok=True)
                Path(result["final_video_path"]).unlink(missing_ok=True)
            else:
                await bot.send_message(chat_id, "⚠️ الفيديو جاهز بس ما اتبعتش. ابعت /resume لإعادة الإرسال.")
        except asyncio.CancelledError:
            if self.user_stopped:
                self.clear_state()
                shutil.rmtree(Path(kwargs.get("work_dir", "temp")) / "current_episode", ignore_errors=True)
                try:
                    await status.edit_text("⏹ تم إيقاف الفيديو وتنظيف الملفات المؤقتة.")
                except Exception:  # noqa: BLE001
                    pass
            # غير كده (restart/إيقاف السيرفر): الحالة والتقدّم محفوظين، هيتكمّل عند التشغيل
        except Exception as e:  # noqa: BLE001
            try:
                await status.edit_text(
                    f"❌ فشل الإنتاج: {str(e)[:300]}\n\n"
                    "التقدّم محفوظ. ابعت /resume لتكمّل من آخر نقطة، أو /stop لإلغاء الطلب."
                )
            except Exception:  # noqa: BLE001
                pass

    def stop(self) -> bool:
        """إلغاء نهائي (إيجابي بإرادة المستخدم): بيمسح الحالة المحفوظة كمان."""
        pending = self.load_state()
        if not self.busy:
            if pending:
                self.clear_state()
                wd = (pending.get("kwargs") or {}).get("work_dir", "temp")
                shutil.rmtree(Path(wd) / "current_episode", ignore_errors=True)
                return True
            return False
        self.user_stopped = True
        self.cancel_event.set()
        self.task.cancel()
        return True

    async def on_stop_button(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        q = update.callback_query
        if not is_admin(update):
            await q.answer("مش مسموحلك توقف الفيديو", show_alert=True)
            return
        await q.answer("جاري الإيقاف..." if self.stop() else "مفيش فيديو شغال")

    async def on_stop_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not is_admin(update):
            return
        await update.message.reply_text("⏹ جاري الإيقاف..." if self.stop() else "مفيش فيديو شغال دلوقتي.")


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
    e = html.escape
    chars = "\n".join(
        f"  • {e(n)}: {e(', '.join(em) or '—')}" for n, em in a["characters"].items()
    ) or "  —"
    await update.message.reply_text(
        f"🖼 خلفيات ({len(a['backgrounds'])}): {e(', '.join(a['backgrounds']) or '—')}\n\n"
        f"🧍 شخصيات ({len(a['characters'])}):\n{chars}\n\n"
        f"🔊 مؤثرات ({len(a['sfx'])}): {e(', '.join(a['sfx']) or '—')}\n\n" + HELP_ASSETS,
        parse_mode="HTML",
    )


async def cmd_delasset(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return
    args = context.args or []
    if len(args) < 2 or args[0].lower() not in KINDS:
        await update.message.reply_text("الاستخدام: /delasset bg forest  |  char hero  |  char hero shock  |  sfx boom")
        return
    kind, name = KINDS[args[0].lower()], safe_name(args[1])
    emotion = safe_name(args[2]) if len(args) > 2 else ""
    ok = bool(name) and delete_asset(ASSETS_DIR, kind, name, emotion or "")
    await update.message.reply_text("🗑 اتحذف." if ok else "مش لاقي الأصل ده.")


# ============================================================ تسجيل في البوت
def register(app, jobs: JobManager):
    app.add_handler(CallbackQueryHandler(jobs.on_stop_button, pattern="^stop_job$"))
    app.add_handler(CommandHandler(["stop", "cancel"], jobs.on_stop_command))
    app.add_handler(CommandHandler("assets", cmd_assets))
    app.add_handler(CommandHandler("delasset", cmd_delasset))
    app.add_handler(
        MessageHandler(filters.Document.ALL | filters.PHOTO | filters.AUDIO, on_asset_upload),
        group=1,
    )
