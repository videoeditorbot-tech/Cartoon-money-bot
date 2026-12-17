import asyncio
import shutil
import subprocess
from pathlib import Path
import edge_tts


async def _synthesize_async(text: str, output_mp3: str, voice: str = "ar-EG-SalmaNeural", rate: str = "+5%") -> None:
    Path(output_mp3).parent.mkdir(parents=True, exist_ok=True)
    communicate = edge_tts.Communicate(text=text, voice=voice, rate=rate)
    await communicate.save(output_mp3)


def generate_narration(
    text: str,
    output_mp3: str,
    voice: str = "ar-EG-SalmaNeural",
    rate: str = "+5%",
) -> str:
    """توليد ملف صوتي للتعليق الصوتي."""
    clean_text = (text or "").strip()
    if not clean_text:
        clean_text = "لحظة حاسمة في القصة."
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None

    if loop and loop.is_running():
        # لو بناديها من داخل event loop شغال بالفعل (زي بوت تليجرام)
        import concurrent.futures

        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            pool.submit(asyncio.run, _synthesize_async(clean_text, output_mp3, voice, rate)).result()
    else:
        asyncio.run(_synthesize_async(clean_text, output_mp3, voice, rate))

    return output_mp3


def concat_scene_videos(
    scene_mp4_list: list[str],
    output_final_mp4: str,
    work_dir: str = "temp",
    cleanup_scenes: bool = True,
) -> str:
    """
    يدمج عشرات أو مئات مقاطع المشاهد في فيديو واحد طويل (10-20 دقيقة)
    بطريقة آمنة وموفرة للذاكرة على السيرفرات المجانية.
    """
    valid_paths = [str(Path(p).resolve()) for p in scene_mp4_list if p and Path(p).exists()]
    if not valid_paths:
        raise ValueError("لا توجد مقاطع مشاهد صالحة للدمج.")

    work_p = Path(work_dir)
    work_p.mkdir(parents=True, exist_ok=True)
    list_file = work_p / "concat_list.txt"

    with open(list_file, "w", encoding="utf-8") as f:
        for p in valid_paths:
            safe_p = p.replace("'", "'\\''")
            f.write(f"file '{safe_p}'\n")

    out_p = Path(output_final_mp4)
    out_p.parent.mkdir(parents=True, exist_ok=True)

    # إعادة ترميز خفيفة وسريعة لضمان توافق الصوت والصورة عبر كل المقاطع لليوتيوب
    cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(list_file),
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-crf",
        "24",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        str(out_p),
    ]

    try:
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return str(out_p)
    finally:
        if list_file.exists():
            list_file.unlink(missing_ok=True)
        if cleanup_scenes:
            for p in valid_paths:
                Path(p).unlink(missing_ok=True)
