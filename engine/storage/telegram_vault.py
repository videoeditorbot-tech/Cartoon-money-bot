import json
from pathlib import Path
from telegram import Bot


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
            except Exception:
                return {}
        return {}

    def _save_index(self) -> None:
        self.index_path.write_text(json.dumps(self.index, ensure_ascii=False, indent=2), encoding="utf-8")

    def _next_chat_id(self) -> int:
        """اختيار الجروب التالي بنظام Round-Robin لتوزيع التخزين على أكتر من جروب."""
        cid = self.vault_chat_ids[self._rr_pointer % len(self.vault_chat_ids)]
        self._rr_pointer += 1
        return cid

    async def upload_file(self, key_name: str, file_path: str, caption: str = "", delete_local_after: bool = False) -> dict:
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"الملف غير موجود: {file_path}")

        target_chat = self._next_chat_id()
        cap = caption[:1000] if caption else f"📦 {key_name}"

        ext = path.suffix.lower()
        with open(path, "rb") as f:
            if ext in [".mp4", ".mov", ".mkv"]:
                msg = await self.bot.send_video(
                    chat_id=target_chat,
                    video=f,
                    caption=cap,
                    supports_streaming=True,
                )
                file_id = msg.video.file_id if msg.video else None
            elif ext in [".png", ".jpg", ".jpeg", ".webp"]:
                msg = await self.bot.send_photo(
                    chat_id=target_chat,
                    photo=f,
                    caption=cap,
                )
                file_id = msg.photo[-1].file_id if msg.photo else None
            else:
                msg = await self.bot.send_document(
                    chat_id=target_chat,
                    document=f,
                    caption=cap,
                )
                file_id = msg.document.file_id if msg.document else None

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
        await tg_file.download_to_drive(custom_path=str(dest))
        return str(dest)
