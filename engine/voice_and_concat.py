import asyncio
import concurrent.futures
import math
import os
import random
import subprocess
import threading
import time
from pathlib import Path

import edge_tts

TELEGRAM_SAFE_MB = float(os.getenv("TELEGRAM_SAFE_MB", "15"))  # أجزاء صغيرة عشان رامات السيرفر (مكتبة تليجرام بتحمّل الملف كله في الرامات)


async def _synthesize_async(text: str, output_mp3: str, voice: str, rate: str) -> None:
    Path(output_mp3).parent.mkdir(parents=True, exist_ok=True)
    await edge_tts.Communicate(text=text, voice=voice, rate=rate).save(output_mp3)


def _run_async(coro) -> None:
    """يشغّل coroutine سواء كان فيه event loop شغال في الـ thread أو لا."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        asyncio.run(coro)
        return
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        pool.submit(asyncio.run, coro).result()


# أقصى عدد اتصالات edge-tts في نفس الوقت (الكتير بيخلّي مايكروسوفت تقفل الاتصال: close code 1006)
_TTS_LIMIT = threading.BoundedSemaphore(max(1, int(os.getenv("EDGE_TTS_MAX", "2"))))
_FALLBACK_VOICES = ["ar-EG-SalmaNeural", "ar-SA-HamedNeural"]

# قاطع الدايرة: لو edge-tts فشل في مشهدين ورا بعض، نشغّل gTTS مباشرة لفترة (من غير ما نضيّع دقايق انتظار في كل مشهد)
_state_lock = threading.Lock()
_edge_fail_streak = 0
_edge_dead_until = 0.0
_EDGE_COOLDOWN = int(os.getenv("EDGE_TTS_COOLDOWN", "600"))  # ثواني


def edge_is_dead() -> bool:
    return time.time() < _edge_dead_until


def _provider() -> str:
    return os.getenv("TTS_PROVIDER", "auto").strip().lower()  # auto | edge | gtts


def _gtts_fallback(text: str, output_mp3: str) -> bool:
    """Google TTS (pip install gTTS): بديل لو edge-tts مقفول أو محظور على الاستضافة."""
    try:
        from gtts import gTTS  # type: ignore
    except Exception:  # noqa: BLE001
        return False
    for attempt in range(3):
        try:
            gTTS(text=text, lang="ar").save(output_mp3)
            p = Path(output_mp3)
            if p.exists() and p.stat().st_size > 0:
                return True
        except Exception:  # noqa: BLE001
            pass
        Path(output_mp3).unlink(missing_ok=True)
        time.sleep(1.5 * (attempt + 1) + random.uniform(0, 1))
    return False


def generate_narration(
    text: str,
    output_mp3: str,
    voice: str = "ar-EG-ShakirNeural",
    rate: str = "+5%",
    retries: int | None = None,
) -> str:
    """
    توليد ملف صوتي للتعليق:
      1) edge-tts بالصوت المطلوب (حد أقصى للاتصالات المتزامنة + انتظار تصاعدي)؛ بعد كام محاولة بيجرّب أصوات عربية بديلة.
      2) لو فشل: gTTS (Google) يكمّل المشهد.
      3) لو edge-tts فشل في مشهدين ورا بعض، بنعتبره واقع (EDGE_TTS_COOLDOWN ثانية) ونروح لـ gTTS على طول.
      TTS_PROVIDER=gtts لإجبار Google في كل المشاهد (صوت ثابت)، edge لإيقاف البدائل.
    """
    global _edge_fail_streak, _edge_dead_until
    clean_text = (text or "").strip() or "لحظة حاسمة في القصة."
    mode = _provider()
    allow_fb = os.getenv("TTS_ALLOW_FALLBACK", "true").strip().lower() in ("1", "true", "yes", "on")

    if mode == "gtts" or (mode == "auto" and allow_fb and edge_is_dead()):
        if _gtts_fallback(clean_text, output_mp3):
            return output_mp3

    retries = retries or (4 if (mode == "auto" and allow_fb) else 7)
    voices = [voice] + ([v for v in _FALLBACK_VOICES if v != voice] if allow_fb else [])
    last_err: Exception | None = None
    for attempt in range(retries):
        v = voices[0] if attempt < 2 else voices[(attempt - 1) % len(voices)]
        try:
            with _TTS_LIMIT:
                _run_async(_synthesize_async(clean_text, output_mp3, v, rate))
            p = Path(output_mp3)
            if p.exists() and p.stat().st_size > 0:
                with _state_lock:
                    _edge_fail_streak = 0
                return output_mp3
            last_err = RuntimeError("ملف الصوت فاضي")
        except Exception as e:  # noqa: BLE001
            last_err = e
        Path(output_mp3).unlink(missing_ok=True)
        time.sleep(min(2 ** (attempt + 1), 12) + random.uniform(0, 1.5))

    with _state_lock:
        _edge_fail_streak += 1
        if _edge_fail_streak >= 2:
            _edge_dead_until = time.time() + _EDGE_COOLDOWN
    if mode != "edge" and allow_fb and _gtts_fallback(clean_text, output_mp3):
        return output_mp3
    raise RuntimeError(f"فشل توليد الصوت بعد {retries} محاولات: {last_err}")


def _ffmpeg(cmd: list[str]) -> tuple[bool, str]:
    p = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    return p.returncode == 0, (p.stderr or "")[-500:]


def concat_scene_videos(
    scene_mp4_list: list[str],
    output_final_mp4: str,
    work_dir: str = "temp",
    cleanup_scenes: bool = True,
) -> str:
    """
    يدمج مقاطع المشاهد. بيجرّب الأول دمج بدون إعادة ترميز (-c copy: أسرع بعشرات المرات
    لأن كل المشاهد بنفس الإعدادات)، ولو فشل بيرجع لإعادة الترميز.
    """
    valid_paths = [str(Path(p).resolve()) for p in scene_mp4_list if p and Path(p).exists()]
    if not valid_paths:
        raise ValueError("لا توجد مقاطع مشاهد صالحة للدمج.")

    work_p = Path(work_dir)
    work_p.mkdir(parents=True, exist_ok=True)
    list_file = work_p / "concat_list.txt"
    with open(list_file, "w", encoding="utf-8") as f:
        for p in valid_paths:
            f.write("file '{}'\n".format(p.replace("'", "'\\''")))

    out_p = Path(output_final_mp4)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    base = ["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(list_file)]

    try:
        ok, err = _ffmpeg(base + ["-c", "copy", "-movflags", "+faststart", str(out_p)])
        if not ok or not out_p.exists() or out_p.stat().st_size == 0:
            out_p.unlink(missing_ok=True)
            ok, err = _ffmpeg(base + [
                "-c:v", "libx264", "-preset", "ultrafast", "-crf", "26", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", str(out_p),
            ])
        if not ok:
            raise RuntimeError(f"فشل دمج المشاهد: {err}")
        return str(out_p)
    finally:
        list_file.unlink(missing_ok=True)
        if cleanup_scenes:
            for p in valid_paths:
                Path(p).unlink(missing_ok=True)


def _duration(path: str) -> float:
    res = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", path],
        capture_output=True, text=True, check=True,
    )
    return float(res.stdout.strip())


def split_for_telegram(video_path: str, max_mb: float = TELEGRAM_SAFE_MB) -> list[str]:
    """
    لو الفيديو أكبر من حد تليجرام للبوتات (50MB) بيتقسّم لأجزاء متتابعة بدون إعادة ترميز.
    بيرجّع قايمة المسارات (جزء واحد لو الحجم مناسب).
    """
    src = Path(video_path)
    limit = max_mb * 1024 * 1024
    if src.stat().st_size <= limit:
        return [str(src)]

    duration = _duration(str(src))
    parts = math.ceil(src.stat().st_size / (limit * 0.85))  # هامش لأن القص بيتم عند الـ keyframes

    for _ in range(5):
        for old in src.parent.glob(f"{src.stem}_part*.mp4"):
            old.unlink(missing_ok=True)
        pattern = str(src.parent / f"{src.stem}_part%02d.mp4")
        ok, err = _ffmpeg([
            "ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-c", "copy", "-map", "0",
            "-f", "segment", "-segment_time", f"{duration / parts:.2f}",
            "-reset_timestamps", "1", pattern,
        ])
        if not ok:
            raise RuntimeError(f"فشل تقسيم الفيديو: {err}")
        files = sorted(src.parent.glob(f"{src.stem}_part*.mp4"))
        if files and all(f.stat().st_size <= (max_mb + 4) * 1024 * 1024 for f in files):
            return [str(f) for f in files]
        parts += 1
    raise RuntimeError("تعذّر تقسيم الفيديو لأجزاء أقل من حد تليجرام.")
