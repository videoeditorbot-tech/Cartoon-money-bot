"""رفع ملفات لتليجرام بالـ streaming (من غير ما الملف يتحمّل كله في الرامات).

مكتبة python-telegram-bot بتقرا الملف كله في الذاكرة وبتبني الـ multipart كمان (ملف 20-50MB ≈ 100-150MB رامات)،
وده اللي كان بيقتل البوت (exit=-9) على سيرفر 256MB. هنا aiohttp بيبعت الملف على دفعات صغيرة (64KB).
"""
import os
from pathlib import Path

import aiohttp
from telegram.error import NetworkError, RetryAfter, TimedOut

_METHODS = {"video": ("sendVideo", "video"), "document": ("sendDocument", "document"), "photo": ("sendPhoto", "photo")}


def _file_id(result: dict) -> str | None:
    if result.get("video"):
        return result["video"].get("file_id")
    if result.get("photo"):
        return result["photo"][-1].get("file_id")
    for k in ("document", "animation"):
        if result.get(k):
            return result[k].get("file_id")
    return None


async def stream_send(token: str, chat_id: int | str, path: str | Path, kind: str = "document",
                      caption: str = "", total_timeout: int = 900) -> dict:
    """يرفع ملف بالـ streaming. kind: video | document | photo. يرجّع {"message_id", "file_id"}."""
    method, field = _METHODS[kind]
    path = Path(path)
    url = f"https://api.telegram.org/bot{token}/{method}"
    try:
        with open(path, "rb") as f:
            form = aiohttp.FormData()
            form.add_field("chat_id", str(chat_id))
            if caption:
                form.add_field("caption", caption[:1000])
            if kind == "video":
                form.add_field("supports_streaming", "true")
            form.add_field(field, f, filename=path.name)
            timeout = aiohttp.ClientTimeout(total=total_timeout, sock_connect=30)
            async with aiohttp.ClientSession(timeout=timeout) as s:
                async with s.post(url, data=form) as r:
                    js = await r.json(content_type=None)
    except TimeoutError as e:
        raise TimedOut(str(e)) from e
    except aiohttp.ClientError as e:
        raise NetworkError(str(e)) from e
    if not js.get("ok"):
        retry = (js.get("parameters") or {}).get("retry_after")
        if retry:
            raise RetryAfter(retry)
        raise NetworkError(f"Telegram: {js.get('description', js)}")
    res = js["result"]
    return {"message_id": res.get("message_id"), "file_id": _file_id(res)}


def chat_id_of(message) -> int:
    """chat id من رسالة حقيقية أو من _ShimMessage."""
    return getattr(message, "chat_id", None) or getattr(message, "_chat_id")


async def reply_stream(message, path: str | Path, kind: str, caption: str = "") -> dict:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    return await stream_send(token, chat_id_of(message), path, kind, caption)


async def reply_media(message, *, file_id: str | None, path: str | Path | None, kind: str, caption: str = "") -> None:
    """يبعت من file_id (من مخزن تليجرام: من غير رفع ولا رامات)، ولو فشل يرفع الملف المحلي بالـ streaming."""
    if file_id:
        try:
            if kind == "photo":
                await message.reply_photo(file_id, caption=caption)
            else:  # الفيديو المتخزن file_id بتاعه فيديو، حتى لو الجزء متقسّم
                await message.reply_video(file_id, caption=caption, supports_streaming=True)
            return
        except Exception:  # noqa: BLE001  file_id قديم/غير صالح: ارجع للرفع المحلي
            if not path or not Path(path).exists():
                raise
    if not path:
        raise FileNotFoundError("مفيش file_id ولا ملف محلي للإرسال")
    await reply_stream(message, path, kind, caption)
