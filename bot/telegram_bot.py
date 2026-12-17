import asyncio
import os
from pathlib import Path
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

from pipeline.story_pipeline import run_cartoon_episode_pipeline
from storage.telegram_vault import TelegramVaultManager

JOB_LOCK = asyncio.Lock()


def parse_vault_chat_ids() -> list[str]:
    raw = os.environ.get("VAULT_CHAT_IDS", "")
    return [x.strip() for x in raw.split(",") if x.strip()]


def get_vault_bot_token() -> str:
    vault_token = os.environ.get("VAULT_BOT_TOKEN", "").strip()
    if vault_token:
        return vault_token
    return os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()


async def start_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        "أهلاً بك! بوت إنتاج فيديوهات الكرتون جاهز.\n\n"
        "الأوامر المتاحة:\n"
        "/video <عنوان أو فكرة القصة> — لتوليد حلقة كرتون طويلة\n"
        "/status — لمعرفة حالة السيرفر والطابور"
    )


async def status_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    busy = JOB_LOCK.locked()
    vault_count = len(parse_vault_chat_ids())
    custom_vault_bot = bool(os.environ.get("VAULT_BOT_TOKEN", "").strip())
    await update.message.reply_text(
        f"📊 الحالة الحالية:\n"
        f"• التنفيذ الآن: {'مشغول بإنتاج فيديو' if busy else 'متاح'}\n"
        f"• عدد جروبات/قنوات التخزين المربوطة: {vault_count}\n"
        f"• بوت تخزين مستقل: {'مفعّل' if custom_vault_bot else 'يستخدم البوت الرئيسي'}"
    )


async def video_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    topic = " ".join(context.args).strip()
    if not topic:
        await update.message.reply_text("اكتب فكرة القصة بعد الأمر، مثال:\n/video شاب فتح طرد بالخطأ وغير حياته")
        return

    if JOB_LOCK.locked():
        await update.message.reply_text("⏳ في فيديو قيد التنفيذ حالياً لتجنب ضغط السيرفر المجاني. جرّب بعد انتهائه.")
        return

    async with JOB_LOCK:
        vault_token = get_vault_bot_token()
        vault_ids = parse_vault_chat_ids()
        vault = TelegramVaultManager(bot_token=vault_token, vault_chat_ids=vault_ids) if (vault_token and vault_ids) else None

        status_msg = await update.message.reply_text(f"🚀 بدء العمل على القصة: {topic}")

        async def on_progress(text: str):
            try:
                await status_msg.edit_text(text)
            except Exception:
                pass

        try:
            result = await run_cartoon_episode_pipeline(
                topic=topic,
                total_parts=int(os.environ.get("TOTAL_PARTS", "4")),
                scenes_per_part=int(os.environ.get("SCENES_PER_PART", "22")),
                assets_dir="assets",
                work_dir="temp",
                voice=os.environ.get("TTS_VOICE", "ar-EG-SalmaNeural"),
                vault=vault,
                archive_scenes_to_vault=os.environ.get("ARCHIVE_SCENES", "false").lower() == "true",
                on_progress=on_progress,
            )

            final_path = Path(result["final_video_path"])
            await status_msg.edit_text(
                f"✅ انتهى إنتاج الفيديو!\n"
                f"📌 العنوان: {result['title']}\n"
                f"🎞️ عدد المشاهد: {result['total_scenes']}"
            )

            if final_path.exists():
                size_mb = final_path.stat().st_size / (1024 * 1024)
                if size_mb <= 48:
                    with open(final_path, "rb") as vf:
                        await update.message.reply_video(video=vf, caption=f"🎬 {result['title']}", supports_streaming=True)
                else:
                    await update.message.reply_text(
                        f"📦 حجم الفيديو ({size_mb:.1f} MB) أكبر من حد الإرسال المباشر، وتم حفظه في جروب/مخزن تليجرام بنجاح!"
                    )
                final_path.unlink(missing_ok=True)

        except Exception as e:
            await update.message.reply_text(f"❌ حدث خطأ أثناء التنفيذ:\n{e}")


def main() -> None:
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        raise ValueError("TELEGRAM_BOT_TOKEN غير مضبوط.")

    app = Application.builder().token(token).build()
    app.add_handler(CommandHandler("start", start_cmd))
    app.add_handler(CommandHandler("status", status_cmd))
    app.add_handler(CommandHandler("video", video_cmd))

    print("Bot is running...")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
