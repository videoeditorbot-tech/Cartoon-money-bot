import asyncio
import logging
import os
import re
import time
import traceback

from telegram import Update
from telegram.error import BadRequest
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

from bot.controls import JobManager, is_admin, register
from storage.telegram_vault import TelegramVaultManager

logging.basicConfig(
    format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO
)
log = logging.getLogger(__name__)

jobs = JobManager()


async def safe_reply(message, text: str, **kwargs):
    """يبعت الرسالة، ولو التنسيق فشل (Can't parse entities) يعيد الإرسال كنص عادي."""
    try:
        return await message.reply_text(text, **kwargs)
    except BadRequest:
        kwargs.pop("parse_mode", None)
        return await message.reply_text(text, **kwargs)


def parse_vault_chat_ids() -> list[str]:
    raw = os.environ.get("VAULT_CHAT_IDS", "")
    return [x.strip() for x in raw.split(",") if x.strip()]


def make_vault():
    """يبني مخزن تليجرام من متغيرات البيئة (أو None). بيرمي Exception لو الإعدادات غلط."""
    bot_token = os.environ.get("VAULT_BOT_TOKEN") or os.environ.get("TELEGRAM_BOT_TOKEN", "")
    vault_ids = parse_vault_chat_ids()
    if bot_token and vault_ids:
        return TelegramVaultManager(bot_token=bot_token, vault_chat_ids=vault_ids)
    return None


def safe_vault():
    try:
        return make_vault()
    except Exception:  # noqa: BLE001
        log.exception("vault init failed")
        return None


async def resume_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update):
        return
    if jobs.busy:
        await safe_reply(update.message, f"⏳ فيه فيديو شغال دلوقتي: {jobs.topic}")
        return
    state = jobs.load_state()
    if not state:
        await safe_reply(update.message, "مفيش فيديو متوقف عشان أكمّله.")
        return
    state["resume_count"] = 0  # استكمال يدوي: صفّر عدّاد الحماية
    jobs.save_state(state)
    await jobs.resume(update.get_bot(), safe_vault(), text=f"♻️ بكمّل: {state['topic'][:80]}")


async def post_init(app: Application) -> None:
    """عند تشغيل البوت: لو فيه فيديو كان شغال واتقطع، كمّله تلقائياً."""
    state = jobs.load_state()
    if not state:
        return
    if os.environ.get("AUTO_RESUME", "true").lower() != "true":
        await app.bot.send_message(state["chat_id"], "⚠️ فيه فيديو متوقف. ابعت /resume لتكمّله أو /stop لإلغائه.")
        return

    # حماية من حلقة crash: لو التشغيل اللي فات وقع بسرعة (< 3 دقايق) نزوّد العدّاد
    quick_crash = time.time() - float(state.get("launched_at", 0)) < 180
    state["resume_count"] = state.get("resume_count", 0) + 1 if quick_crash else 1
    jobs.save_state(state)
    if state["resume_count"] > 3:
        await app.bot.send_message(
            state["chat_id"],
            "⚠️ الفيديو وقع أكتر من مرة ورا بعض بعد إعادة التشغيل، فوقّفت الاستكمال التلقائي "
            "(ممكن الرامات ناقصة أو فيه خطأ متكرر).\nابعت /resume لو عايز تحاول تاني أو /stop للإلغاء.",
        )
        return
    try:
        await jobs.resume(
            app.bot, safe_vault(),
            text=f"♻️ البوت اتعمله restart، بكمّل الفيديو من آخر نقطة: {state['topic'][:80]}",
        )
    except Exception:  # noqa: BLE001
        log.exception("auto resume failed")


async def start_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        "أهلاً بك! بوت إنتاج فيديوهات الكرتون جاهز.\n\n"
        "/video <فكرة القصة> — توليد حلقة كرتون طويلة\n"
        "/stop أو /cancel — إلغاء الفيديو الجاري نهائياً\n"
        "/resume — تكملة فيديو اتوقف (بيتكمّل تلقائياً بعد أي restart)\n"
        "/status — حالة السيرفر\n"
        "/assets — عرض/رفع/حذف الأصول (خلفيات، شخصيات، مؤثرات)\n"
        "/models — نماذج Gemini المتاحة لمفتاحك وترتيب التجربة"
    )


async def status_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if jobs.busy:
        import time
        mins = int((time.monotonic() - jobs.started) // 60)
        state = f"مشغول بإنتاج: {jobs.topic} (من {mins} دقيقة)"
    else:
        state = "متاح"
    await update.message.reply_text(
        f"📊 الحالة الحالية:\n"
        f"• التنفيذ الآن: {state}\n"
        f"• عدد جروبات/قنوات التخزين المربوطة: {len(parse_vault_chat_ids())}"
    )


# رموز اتجاه/مسافات مخفية بتيجي مع النسخ واللصق من نصوص عربي وبتكسر التعرّف على الأمر
_INVIS = "\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff"
_VIDEO_RE = re.compile(rf"^[\s{_INVIS}]*/video(?:@\w+)?(?![A-Za-z0-9_])[\s{_INVIS}]*", re.I)


async def video_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _video_flow(update, " ".join(context.args).strip())


async def video_text_fallback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """لو تليجرام/المكتبة ما اعتبروش الرسالة أمر (رموز مخفية قبل /video، أو نص عربي لازق فيه)."""
    text = update.message.text or ""
    log.info("video fallback matched: %r", text[:80])
    await _video_flow(update, _VIDEO_RE.sub("", text, count=1).strip())


async def _video_flow(update: Update, topic: str) -> None:
    if not is_admin(update):
        await update.message.reply_text("⛔ مش مسموحلك تشغّل إنتاج الفيديو.")
        return

    if not topic:
        await update.message.reply_text("اكتب فكرة القصة بعد الأمر، مثال:\n/video شاب فتح طرد بالخطأ وغير حياته")
        return

    await safe_reply(update.message, "⏳ استلمت الفكرة، بجهّز الإنتاج...")

    try:
        vault = None
        try:
            vault = make_vault()
        except Exception as e:  # noqa: BLE001
            log.exception("vault init failed")
            await safe_reply(
                update.message,
                f"⚠️ المخزن (VAULT_CHAT_IDS) فيه مشكلة: {str(e)[:200]}\n"
                "هكمّل من غير تخزين خارجي. لازم الـ IDs تكون أرقام زي -1001234567890."
            )

        # الإنتاج بيشتغل كـ background task، فالـ handler بيرجع فوراً وزر/أمر الإيقاف يفضلوا شغالين
        await jobs.start(
            update,
            topic,
            vault=vault,
            total_parts=int(os.environ.get("TOTAL_PARTS", "4")),
            scenes_per_part=int(os.environ.get("SCENES_PER_PART", "22")),
            work_dir="temp",
            voice=os.environ.get("TTS_VOICE", "ar-EG-SalmaNeural"),
            archive_scenes_to_vault=os.environ.get("ARCHIVE_SCENES", "false").lower() == "true",
        )
    except Exception:
        log.exception("video job failed to start")
        await safe_reply(update.message, "❌ فشل بدء الإنتاج:\n" + traceback.format_exc()[-800:])


async def models_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update):
        return
    from engine.script_gen import list_all_models

    await safe_reply(update.message, "🔎 بسأل Gemini عن النماذج المتاحة لمفتاحك...")
    try:
        info = await asyncio.to_thread(list_all_models)
    except Exception as e:  # noqa: BLE001
        log.exception("list models failed")
        await safe_reply(update.message, f"❌ تعذّر جلب النماذج: {str(e)[:300]}")
        return

    order = "\n".join(f"{i}. {m}" for i, m in enumerate(info["order"], 1)) or "—"
    await safe_reply(
        update.message,
        f"🎯 الأساسي (GEMINI_MODEL): {info['primary']}\n\n"
        f"🔁 ترتيب التجربة:\n{order}\n\n"
        f"📋 كل النماذج المتاحة ({len(info['all'])}):",
    )
    text = ", ".join(info["all"]) or "—"
    for i in range(0, len(text), 3800):
        await safe_reply(update.message, text[i:i + 3800])


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    log.error("Unhandled exception", exc_info=context.error)
    msg = getattr(update, "effective_message", None)
    if msg:
        try:
            await msg.reply_text(f"❌ خطأ: {type(context.error).__name__}: {str(context.error)[:300]}")
        except Exception:  # noqa: BLE001
            pass


def main() -> None:
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        raise ValueError("TELEGRAM_BOT_TOKEN غير مضبوط.")

    app = Application.builder().token(token).post_init(post_init).build()
    app.add_handler(CommandHandler("start", start_cmd))
    app.add_handler(CommandHandler("status", status_cmd))
    app.add_handler(CommandHandler("models", models_cmd))
    app.add_handler(CommandHandler("resume", resume_cmd))
    app.add_handler(CommandHandler("video", video_cmd))
    app.add_handler(MessageHandler(filters.TEXT & filters.Regex(_VIDEO_RE), video_text_fallback))
    app.add_error_handler(on_error)
    register(app, jobs)  # /stop + زر الإيقاف + /assets + /delasset + رفع الأصول

    print("Bot is running...")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
