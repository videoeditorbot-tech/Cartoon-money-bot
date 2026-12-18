import asyncio
import json
from pathlib import Path

from telegram import Bot
from telegram.error import RetryAfter, TimedOut, NetworkError

MAX_BOT_UPLOAD = 49 * 1024 * 1024  # حد رفع البوتات 50MB


class TelegramVaultManager:
    """
    يدير التخزين الخارجي على جروب واحد أو عدة جروبات/قنوات تليجرام
    لتقليل استهلاك مساحة السيرفر المجاني.
    """

    def __init__(self, bot_token: str, vault_chat_ids: list[int | str], index_path: str = "temp/vault_index.json"):
        self.bot = Bot(token=bot_token)
        self.vault_chat_ids = [int(cid) for cid in vault_chat_ids if str(cid).strip()]
        if not self.vault_chat_ids:
            raise ValueError("يجب تمرير معرف جروب/قناة تليجرام واحد على الأقل في vault_chat_ids.")
        self.index_path = Path(index_path)
        self.index_path.parent.mkdir(parents=True, exist_ok=True)
        self._rr_pointer = 0
        self.index = self._load_index()

    def _load_index(self) -> dict:
        if self.index_path.exists():
            try:
                return json.loads(self.index_path.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                return {}
        return {}

    def _save_index(self) -> None:
        self.index_path.write_text(json.dumps(self.index, ensure_ascii=False, indent=2), encoding="utf-8")

    def _next_chat_id(self) -> int:
        """اختيار الجروب التالي بنظام Round-Robin لتوزيع التخزين على أكتر من جروب."""
        cid = self.vault_chat_ids[self._rr_pointer % len(self.vault_chat_ids)]
        self._rr_pointer += 1
        return cid

    async def _send(self, chat_id: int, path: Path, cap: str):
        """إرسال واحد؛ بيفتح الملف من جديد كل مرة (عشان إعادة المحاولة)."""
        ext = path.suffix.lower()
        kw = dict(read_timeout=300, write_timeout=300, connect_timeout=30, pool_timeout=30)
        with open(path, "rb") as f:
            if ext in (".mp4", ".mov", ".mkv"):
                msg = await self.bot.send_video(chat_id=chat_id, video=f, caption=cap, supports_streaming=True, **kw)
                return msg, (msg.video.file_id if msg.video else None)
            if ext in (".png", ".jpg", ".jpeg", ".webp"):
                msg = await self.bot.send_photo(chat_id=chat_id, photo=f, caption=cap, **kw)
                return msg, (msg.photo[-1].file_id if msg.photo else None)
            msg = await self.bot.send_document(chat_id=chat_id, document=f, caption=cap, **kw)
            return msg, (msg.document.file_id if msg.document else None)

    async def upload_file(self, key_name: str, file_path: str, caption: str = "", delete_local_after: bool = False) -> dict:
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"الملف غير موجود: {file_path}")
        if path.stat().st_size > MAX_BOT_UPLOAD:
            raise ValueError(f"الملف {path.name} أكبر من حد رفع البوتات (50MB).")

        target_chat = self._next_chat_id()
        cap = caption[:1000] if caption else f"📦 {key_name}"

        msg, file_id, last_err = None, None, None
        for attempt in range(4):
            try:
                msg, file_id = await self._send(target_chat, path, cap)
                break
            except RetryAfter as e:  # flood control: ~20 رسالة/دقيقة لكل جروب
                last_err = e
                await asyncio.sleep(float(getattr(e, "retry_after", 5)) + 1)
            except (TimedOut, NetworkError) as e:
                last_err = e
                await asyncio.sleep(3 * (attempt + 1))
        if msg is None:
            raise RuntimeError(f"فشل الرفع للمخزن بعد عدة محاولات: {last_err}")

        record = {
            "key": key_name,
            "chat_id": target_chat,
            "message_id": msg.message_id,
            "file_id": file_id,
            "filename": path.name,
        }
        self.index[key_name] = record
        self._save_index()

        if delete_local_after:
            path.unlink(missing_ok=True)
        return record

    async def download_file(self, key_name: str, dest_path: str) -> str:
        record = self.index.get(key_name)
        if not record or not record.get("file_id"):
            raise KeyError(f"المفتاح غير موجود في فهرس المخزن: {key_name}")

        dest = Path(dest_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        tg_file = await self.bot.get_file(record["file_id"])
        await tg_file.download_to_drive(custom_path=str(dest), read_timeout=300)
        return str(dest)
