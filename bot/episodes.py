"""
bot/episodes.py — قايمة الحلقات المحفوظة في مخزن تليجرام + إرسال أي حلقة منها.

  /episodes [صفحة]        ← قايمة كل الحلقات (الأحدث الأول) بأزرار أرقام
  /getep <رقم> [raw|small] ← ابعت الحلقة رقم كذا (raw = الأصلية من غير ضغط، small = المضغوطة)

الفكرة: كل حلقة بتتسجل في فهرس المخزن بـ manifest_<id> (فيه العنوان وتاريخ الإنتاج ومفاتيح مشاهدها ومفاتيح نسختها المضغوطة).
- 📦 الأصلية: بتتنزّل مشاهد الحلقة من المخزن وتتدمج (بدون إعادة ترميز) وتتبعت من غير ضغط. محتاجة ARCHIVE_SCENES=true وقت الإنتاج.
- 🗜️ المضغوطة: بتتنزّل النسخة المضغوطة المحفوظة في المخزن وتتبعت فوراً.
الحلقات القديمة (قبل التحديث ده) ليها المضغوطة بس.
"""
import asyncio
import hashlib
import os
import re
import shutil
from pathlib import Path

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import CallbackQueryHandler, CommandHandler, ContextTypes

from bot.controls import is_admin
from engine.compress import compress_video
from engine.voice_and_concat import concat_scene_videos, split_for_telegram
from storage.telegram_vault import TelegramVaultManager

PAGE_SIZE = 30
_NEW_FINAL = re.compile(r"^final_\d{8}_\d{6}")
_PART = re.compile(r"_part\d+$")
_TASKS: set = set()  # مرجع للمهام الشغالة (عشان ما تتمسحش من الذاكرة) + منع تشغيل أكتر من واحدة
_KW = dict(read_timeout=300, write_timeout=300, connect_timeout=30)


# ---------------------------------------------------------------- القايمة
async def safe_answer(q, *args, **kwargs) -> None:
    """q.answer من غير ما يوقف الـ handler لو الضغطة قديمة (Query is too old بعد restart)."""
    try:
        await q.answer(*args, **kwargs)
    except Exception:  # noqa: BLE001
        pass


def list_episodes(index: dict) -> list[dict]:
    """كل الحلقات من فهرس المخزن، الأحدث الأول. الحلقات القديمة (من غير manifest) ليها المضغوطة بس."""
    eps: list[dict] = []
    for key, rec in index.items():
        meta = rec.get("meta") if isinstance(rec, dict) else None
        if not (key.startswith("manifest_") and isinstance(meta, dict) and meta.get("id")):
            continue
        scene_keys = list(meta.get("scene_keys") or [])
        eps.append({
            "ref": str(meta["id"]),
            "title": meta.get("title") or str(meta["id"]),
            "created": meta.get("created", ""),
            "total": int(meta.get("total_scenes") or 0),
            "scene_keys": scene_keys,
            "has_scenes": bool(scene_keys) and all(k in index for k in scene_keys),
            "final_keys": [k for k in (meta.get("final_keys") or []) if k in index],
            "legacy": False,
        })
    groups: dict[str, list[str]] = {}
    for key in index:
        if key.startswith("final_") and not _NEW_FINAL.match(key):
            groups.setdefault(_PART.sub("", key), []).append(key)
    for base, keys in groups.items():
        eps.append({
            "ref": "L" + hashlib.sha1(base.encode()).hexdigest()[:10],
            "title": base[len("final_"):], "created": "", "total": 0,
            "scene_keys": [], "has_scenes": False, "final_keys": sorted(keys), "legacy": True,
        })
    eps.sort(key=lambda e: (e["created"], e["ref"]), reverse=True)
    return eps


def _line(i: int, e: dict) -> str:
    marks = ("📦" if e["has_scenes"] else "") + ("🗜️" if e["final_keys"] else "")
    when = e["created"] or "قديمة"
    scenes = f" — {e['total']} مشهد" if e["total"] else ""
    return f"{i}. {e['title'][:60]} — {when}{scenes} {marks or '⚠️'}"


def _page_view(eps: list[dict], page: int) -> tuple[str, InlineKeyboardMarkup]:
    pages = max(1, -(-len(eps) // PAGE_SIZE))
    page = min(max(1, page), pages)
    start = (page - 1) * PAGE_SIZE
    chunk = eps[start:start + PAGE_SIZE]
    text = (f"🎞️ الحلقات المحفوظة ({len(eps)}) — صفحة {page}/{pages}\n\n"
            + "\n".join(_line(start + n, e) for n, e in enumerate(chunk, start=1))
            + "\n\n📦 = الأصلية (من المشاهد)  🗜️ = المضغوطة\nاضغط رقم الحلقة (أو /getep رقم)")
    rows, row = [], []
    for n, e in enumerate(chunk, start=1):
        row.append(InlineKeyboardButton(str(start + n), callback_data=f"ep_pick:{e['ref']}"))
        if len(row) == 6:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    nav = []
    if page > 1:
        nav.append(InlineKeyboardButton("◀️ الأحدث", callback_data=f"ep_page:{page - 1}"))
    if page < pages:
        nav.append(InlineKeyboardButton("الأقدم ▶️", callback_data=f"ep_page:{page + 1}"))
    if nav:
        rows.append(nav)
    return text, InlineKeyboardMarkup(rows)


# ---------------------------------------------------------------- المخزن
async def _open_vault():
    token = os.environ.get("VAULT_BOT_TOKEN") or os.environ.get("TELEGRAM_BOT_TOKEN", "")
    ids = [x.strip() for x in os.environ.get("VAULT_CHAT_IDS", "").split(",") if x.strip()]
    if not (token and ids):
        return None
    vault = TelegramVaultManager(bot_token=token, vault_chat_ids=ids)
    await vault.restore_index_if_needed()  # لو السيرفر اتمسح: رجّع الفهرس من النسخة المثبّتة (VAULT_BACKUP_CHAT_ID)
    return vault


async def _say(msg, text: str) -> None:
    try:
        await msg.edit_text(text)
    except Exception:  # noqa: BLE001  نفس النص/رسالة اتمسحت: مش مهم
        pass


# ---------------------------------------------------------------- الإرسال
async def _deliver(update: Update, vault, ep: dict, mode: str, jobs) -> None:
    """mode: raw (الأصلية من المشاهد) | small (المضغوطة)."""
    reply = update.effective_message
    title = ep["title"][:60]
    msg = await reply.reply_text(f"⏳ {title}: جاري التجهيز...")
    work = Path("temp") / f"rebuild_{ep['ref']}"
    loop = asyncio.get_running_loop()
    try:
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True, exist_ok=True)

        async def send_paths(paths: list[str], prefix: str, as_document: bool) -> None:
            for n, p in enumerate(paths, start=1):
                cap = f"{prefix}{title}" + (f" — جزء {n}/{len(paths)}" if len(paths) > 1 else "")
                await _say(msg, f"📤 جاري إرسال {n}/{len(paths)} ({Path(p).stat().st_size / 1048576:.1f}MB)...")
                with open(p, "rb") as f:
                    if len(paths) == 1 and not as_document:
                        await reply.reply_video(f, caption=cap, supports_streaming=True, **_KW)
                    else:
                        await reply.reply_document(f, caption=cap, **_KW)

        if mode == "small" and ep["final_keys"]:
            # النسخة المضغوطة محفوظة في المخزن: نزّلها وابعتها (من غير رسم ولا دمج)
            keys = ep["final_keys"]
            for n, key in enumerate(keys, start=1):
                await _say(msg, f"📥 تحميل {n}/{len(keys)} من المخزن...")
                path = await vault.download_file(key, str(work / f"{key}.mp4"))
                await send_paths([path], "🗜️ " if len(keys) == 1 else f"🗜️ (جزء {n}/{len(keys)}) ",
                                 as_document=len(keys) > 1)
                Path(path).unlink(missing_ok=True)
        else:
            if not ep["has_scenes"]:
                await _say(msg, "❌ مشاهد الحلقة دي مش كلها في المخزن (محتاجة ARCHIVE_SCENES=true وقت الإنتاج).")
                return
            keys = ep["scene_keys"]
            sem, done = asyncio.Semaphore(3), 0

            async def dl(i: int, key: str) -> str:
                nonlocal done
                async with sem:
                    path = await vault.download_file(key, str(work / f"scene_{i:04d}.mp4"))
                done += 1
                if done % 10 == 0 or done == len(keys):
                    await _say(msg, f"📥 نزّلت {done}/{len(keys)} مشهد من المخزن...")
                return path

            clips = list(await asyncio.gather(*[dl(i, k) for i, k in enumerate(keys, start=1)]))
            await _say(msg, "🧩 جاري دمج المشاهد...")
            final = work / "final_episode.mp4"
            await loop.run_in_executor(None, lambda: concat_scene_videos(
                clips, str(final), work_dir=str(work / "concat_tmp"), cleanup_scenes=True))
            if mode == "small":  # ما فيش نسخة مضغوطة محفوظة: اضغط المدموج
                await _say(msg, "🗜️ جاري الضغط...")
                src = await loop.run_in_executor(None, lambda: compress_video(str(final), dest=str(work / "final_small.mp4")))
                paths = await loop.run_in_executor(None, split_for_telegram, src)
                await send_paths(paths, "🗜️ ", as_document=len(paths) > 1)
            else:  # الأصلية: كـ ملفات عشان تتحمّل بجودتها الكاملة (بتتقسّم لأجزاء أقل من 45MB من غير إعادة ترميز)
                paths = await loop.run_in_executor(None, split_for_telegram, str(final))
                if len(paths) > 1:
                    final.unlink(missing_ok=True)  # وفّر مساحة الديسك: الأجزاء كفاية
                await send_paths(paths, "📦 النسخة الأصلية بدون ضغط — ", as_document=True)
        await _say(msg, f"✅ اتبعتت: {title}")
    except Exception as e:  # noqa: BLE001
        await _say(msg, f"❌ فشل: {str(e)[:250]}")
    finally:
        shutil.rmtree(work, ignore_errors=True)


async def _start(update: Update, ref_or_ep: dict, mode: str, jobs) -> None:
    reply = update.effective_message
    if jobs.busy:
        await reply.reply_text("⏳ فيه فيديو بيتنتج دلوقتي، استنى لما يخلص.")
        return
    if _TASKS:
        await reply.reply_text("⏳ فيه حلقة بتتجهّز للإرسال دلوقتي، استنى لما تخلص.")
        return
    vault = await _open_vault()
    if not vault:
        await reply.reply_text("⚠️ المخزن مش مضبوط (VAULT_CHAT_IDS).")
        return
    task = asyncio.create_task(_deliver(update, vault, ref_or_ep, mode, jobs), name="send_episode")
    _TASKS.add(task)
    task.add_done_callback(_TASKS.discard)


# ---------------------------------------------------------------- الأوامر والأزرار
def register_episodes(app, jobs) -> None:
    async def _load(update: Update):
        if not is_admin(update):
            await update.effective_message.reply_text("⛔ مش مسموحلك.")
            return None, []
        vault = await _open_vault()
        if not vault:
            await update.effective_message.reply_text("⚠️ المخزن مش مضبوط (VAULT_CHAT_IDS).")
            return None, []
        return vault, list_episodes(vault.index)

    async def cmd_episodes(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        vault, eps = await _load(update)
        if vault is None:
            return
        if not eps:
            await update.effective_message.reply_text("مفيش حلقات محفوظة في المخزن لسه.")
            return
        page = int(context.args[0]) if context.args and context.args[0].isdigit() else 1
        text, kb = _page_view(eps, page)
        await update.effective_message.reply_text(text, reply_markup=kb)

    async def cmd_getep(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        vault, eps = await _load(update)
        if vault is None:
            return
        args = context.args or []
        if not args or not args[0].isdigit() or not (1 <= int(args[0]) <= len(eps)):
            await update.effective_message.reply_text("الاستخدام: /getep 3  أو  /getep 3 small  (الرقم من /episodes)")
            return
        ep = eps[int(args[0]) - 1]
        mode = args[1].lower() if len(args) > 1 and args[1].lower() in ("raw", "small") else ("raw" if ep["has_scenes"] else "small")
        await _start(update, ep, mode, jobs)

    async def on_page(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        q = update.callback_query
        if not is_admin(update):
            await safe_answer(q, "مش مسموحلك", show_alert=True)
            return
        await safe_answer(q)
        vault, eps = await _load(update)
        if vault is None or not eps:
            return
        text, kb = _page_view(eps, int(q.data.split(":")[1]))
        try:
            await q.edit_message_text(text, reply_markup=kb)
        except Exception:  # noqa: BLE001
            pass

    async def on_pick(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        q = update.callback_query
        if not is_admin(update):
            await safe_answer(q, "مش مسموحلك", show_alert=True)
            return
        await safe_answer(q)
        vault, eps = await _load(update)
        if vault is None:
            return
        ref = q.data.split(":", 1)[1]
        ep = next((e for e in eps if e["ref"] == ref), None)
        if not ep:
            await update.effective_message.reply_text("❌ الحلقة دي مش موجودة في الفهرس.")
            return
        options = []
        if ep["has_scenes"]:
            options.append(InlineKeyboardButton("📦 الأصلية (بدون ضغط)", callback_data=f"ep_get:raw:{ref}"))
        if ep["final_keys"] or ep["has_scenes"]:
            options.append(InlineKeyboardButton("🗜️ المضغوطة", callback_data=f"ep_get:small:{ref}"))
        if not options:
            await update.effective_message.reply_text("❌ مفيش أي نسخة محفوظة للحلقة دي في المخزن.")
            return
        if len(options) == 1:  # نسخة واحدة بس: ابعتها على طول
            await _start(update, ep, "raw" if ep["has_scenes"] and not ep["final_keys"] else "small", jobs)
            return
        await update.effective_message.reply_text(f"{ep['title'][:60]}\nاختار النسخة:", reply_markup=InlineKeyboardMarkup([options]))

    async def on_get(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        q = update.callback_query
        if not is_admin(update):
            await safe_answer(q, "مش مسموحلك", show_alert=True)
            return
        await safe_answer(q, "تمام، جاري التجهيز...")
        vault, eps = await _load(update)
        if vault is None:
            return
        _, mode, ref = q.data.split(":", 2)
        ep = next((e for e in eps if e["ref"] == ref), None)
        if not ep:
            await update.effective_message.reply_text("❌ الحلقة دي مش موجودة في الفهرس.")
            return
        await _start(update, ep, mode, jobs)

    app.add_handler(CommandHandler("episodes", cmd_episodes))
    app.add_handler(CommandHandler("getep", cmd_getep))
    app.add_handler(CallbackQueryHandler(on_page, pattern=r"^ep_page:\d+$"))
    app.add_handler(CallbackQueryHandler(on_pick, pattern=r"^ep_pick:"))
    app.add_handler(CallbackQueryHandler(on_get, pattern=r"^ep_get:(raw|small):"))
