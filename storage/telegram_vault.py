import asyncio
import json
import os
import shutil
from pathlib import Path

from telegram import Bot
from telegram.error import RetryAfter, TimedOut, NetworkError

from engine.compress import compress_video, LIMIT_MB

MAX_BOT_UPLOAD = 49 * 1024 * 1024  # حد رفع البوتات 50MB


class TelegramVaultManager:
    """
    يدير التخزين الخارجي على جروب واحد أو عدة جروبات/قنوات تليجرام
    لتقليل استهلاك مساحة السيرفر المجاني.
    """

    def __init__(self, bot_token: str, vault_chat_ids: list[int | str], index_path: str = "temp/vault_index.json",
                 backup_chat_id: int | str | None = None, backup_every: int | None = None):
        self.bot = Bot(token=bot_token)
        self.vault_chat_ids = [int(cid) for cid in vault_chat_ids if str(cid).strip()]
        if not self.vault_chat_ids:
            raise ValueError("يجب تمرير معرف جروب/قناة تليجرام واحد على الأقل في vault_chat_ids.")
        self.index_path = Path(index_path)
        self.index_path.parent.mkdir(parents=True, exist_ok=True)
        self._rr_pointer = 0
        # نسخة الفهرس الاحتياطية: جروب مخصص (اختياري) وإلا أول جروب تخزين
        raw_backup = backup_chat_id if backup_chat_id is not None else os.getenv("VAULT_BACKUP_CHAT_ID", "")
        self.backup_chat_id = int(raw_backup) if str(raw_backup).strip() else None
        self.backup_every = backup_every or int(os.getenv("VAULT_BACKUP_EVERY", "10"))
        self._since_backup = 0
        self._meta_path = self.index_path.with_suffix(".meta.json")
        self.index = self._load_index()

    @property
    def _bak_path(self) -> Path:
        return self.index_path.with_suffix(".json.bak")

    def _load_index(self) -> dict:
        """يقرأ الفهرس؛ لو الملف الأساسي تالف يرجع لآخر نسخة سليمة (.bak)."""
        for candidate in (self.index_path, self._bak_path):
            if candidate.exists():
                try:
                    data = json.loads(candidate.read_text(encoding="utf-8"))
                    if isinstance(data, dict):
                        return data
                except Exception:  # noqa: BLE001
                    continue
        return {}

    def _save_index(self) -> None:
        """كتابة atomic: ملف مؤقت ثم استبدال، مع الاحتفاظ بنسخة .bak من الإصدار السابق."""
        tmp = self.index_path.with_suffix(".json.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.index, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        if self.index_path.exists():
            try:
                shutil.copy2(self.index_path, self._bak_path)
            except Exception:  # noqa: BLE001
                pass
        os.replace(tmp, self.index_path)

    # ---------- نسخة احتياطية للفهرس على تليجرام ----------
    def _load_meta(self) -> dict:
        try:
            return json.loads(self._meta_path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return {}

    async def backup_index(self) -> bool:
        """يبعت vault_index.json لتليجرام؛ ولو فيه جروب مخصص بيثبّتها عشان الاسترجاع التلقائي."""
        if not self.index or not self.index_path.exists():
            return False
        chat = self.backup_chat_id or self.vault_chat_ids[0]
        try:
            snap = self.index_path.with_name("vault_index.json")
            if snap != self.index_path:
                shutil.copy2(self.index_path, snap)
            with open(snap, "rb") as f:
                msg = await self.bot.send_document(
                    chat_id=chat, document=f, filename="vault_index.json",
                    caption=f"🗂 VAULT_INDEX ({len(self.index)} ملف)", disable_notification=True,
                    read_timeout=120, write_timeout=120, connect_timeout=30)
            meta = self._load_meta()
            old = meta.get("message_id")
            if self.backup_chat_id:
                try:
                    await self.bot.pin_chat_message(chat, msg.message_id, disable_notification=True)
                except Exception:  # noqa: BLE001  البوت محتاج صلاحية تثبيت الرسائل
                    pass
            if old and meta.get("chat_id") == chat:  # امسح النسخة القديمة عشان ما تتراكمش
                try:
                    await self.bot.delete_message(chat, old)
                except Exception:  # noqa: BLE001
                    pass
            self._meta_path.write_text(json.dumps({"chat_id": chat, "message_id": msg.message_id}), encoding="utf-8")
            self._since_backup = 0
            return True
        except Exception:  # noqa: BLE001  فشل النسخ الاحتياطي ما يوقفش الإنتاج
            return False

    def merge_index_file(self, path: str) -> int:
        """يدمج ملف فهرس (نسخة احتياطية) في الفهرس الحالي؛ الإدخالات المحلية الأحدث بتفضل. يرجع عدد المضاف."""
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("ملف الفهرس غير صالح")
        added = 0
        for k, v in data.items():
            if k not in self.index and isinstance(v, dict) and v.get("file_id"):
                self.index[k] = v
                added += 1
        if added:
            self._save_index()
        return added

    async def restore_index_if_needed(self) -> int:
        """لو الفهرس المحلي فاضي (السيرفر اتمسح) هات النسخة المثبّتة من الجروب المخصص."""
        if self.index or not self.backup_chat_id:
            return 0
        try:
            chat = await self.bot.get_chat(self.backup_chat_id)
            doc = chat.pinned_message.document if chat.pinned_message else None
            if not doc:
                return 0
            tmp = self.index_path.with_name("vault_index.restored.json")
            tg_file = await self.bot.get_file(doc.file_id)
            await tg_file.download_to_drive(custom_path=str(tmp), read_timeout=120)
            n = self.merge_index_file(str(tmp))
            tmp.unlink(missing_ok=True)
            return n
        except Exception:  # noqa: BLE001
            return 0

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
        # فيديو أكبر من 20MB يتضغط الأول عشان نقدر نحمّله تاني من المخزن (حد getFile للبوتات)
        if path.suffix.lower() in (".mp4", ".mov", ".mkv") and path.stat().st_size > LIMIT_MB * 1024 * 1024:
            try:
                await asyncio.get_running_loop().run_in_executor(None, compress_video, str(path))
            except Exception:  # noqa: BLE001
                pass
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

        # نسخة احتياطية كل N رفعة، وفورًا بعد رفع الفيديو النهائي
        self._since_backup += 1
        if self._since_backup >= self.backup_every or key_name.startswith(("final_", "script_")):
            await self.backup_index()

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
