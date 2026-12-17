import json
import shutil
from pathlib import Path
from typing import Callable, Awaitable

from engine.script_gen import generate_story_part
from engine.voice_and_concat import generate_narration, concat_scene_videos
from engine.renderer import render_scene
from storage.telegram_vault import TelegramVaultManager


async def run_cartoon_episode_pipeline(
    topic: str,
    total_parts: int = 4,
    scenes_per_part: int = 22,
    assets_dir: str = "assets",
    work_dir: str = "temp",
    voice: str = "ar-EG-SalmaNeural",
    vault: TelegramVaultManager | None = None,
    archive_scenes_to_vault: bool = False,
    on_progress: Callable[[str], Awaitable[None]] | None = None,
) -> dict:
    """
    ينتج حلقة كرتون طويلة (مثلاً 4 أجزاء × ~22 مشهد ≈ 10-15 دقيقة حسب طول السرد)
    مع الحفاظ على استهلاك منخفض للذاكرة والمساحة.
    """
    work_p = Path(work_dir)
    episode_dir = work_p / "current_episode"
    if episode_dir.exists():
        shutil.rmtree(episode_dir, ignore_errors=True)
    episode_dir.mkdir(parents=True, exist_ok=True)

    all_scenes: list[dict] = []
    scene_mp4_paths: list[str] = []
    story_title = f"قصة: {topic[:50]}"
    previous_summary = ""
    global_scene_counter = 0

    async def notify(msg: str):
        if on_progress:
            await on_progress(msg)

    try:
        # 1. توليد السيناريو على أجزاء لتفادي ضغط التوكنز أو المخرجات
        for part_num in range(1, total_parts + 1):
            await notify(f"✍️ جاري توليد سيناريو الجزء {part_num} من {total_parts}...")
            part_data = generate_story_part(
                topic=topic,
                part_number=part_num,
                total_parts=total_parts,
                scenes_per_part=scenes_per_part,
                previous_summary=previous_summary,
            )
            if part_num == 1 and part_data.get("title"):
                story_title = part_data["title"]

            part_scenes = part_data.get("scenes", [])
            for sc in part_scenes:
                global_scene_counter += 1
                sc["id"] = global_scene_counter
                all_scenes.append(sc)

            # تحديث ملخص سريع للجزء التالي
            last_texts = [s.get("narration", "") for s in part_scenes[-3:] if s.get("narration")]
            previous_summary = " | ".join(last_texts)[:400]

        script_json_path = episode_dir / "script.json"
        script_json_path.write_text(
            json.dumps({"title": story_title, "scenes": all_scenes}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        if vault:
            await vault.upload_file(
                key_name=f"script_{story_title[:25]}",
                file_path=str(script_json_path),
                caption=f"📜 سيناريو: {story_title}",
                delete_local_after=False,
            )

        # 2. تنفيذ المشاهد مشهد-بمشهد (صوت -> فريمات -> فيديو مشهد -> تنظيف)
        total_scenes = len(all_scenes)
        for idx, scene in enumerate(all_scenes, start=1):
            if idx == 1 or idx % 10 == 0 or idx == total_scenes:
                await notify(f"🎬 جاري تنفيذ المشهد {idx} من {total_scenes}...")

            audio_file = episode_dir / f"voice_{idx:04d}.mp3"
            scene_mp4 = episode_dir / f"scene_{idx:04d}.mp4"

            generate_narration(
                text=scene.get("narration", ""),
                output_mp3=str(audio_file),
                voice=voice,
            )

            sfx_name = scene.get("sfx")
            sfx_file = Path(assets_dir) / "sfx" / f"{sfx_name}.mp3" if sfx_name else None
            sfx_path_str = str(sfx_file) if (sfx_file and sfx_file.exists()) else None

            render_scene(
                scene=scene,
                audio_path=str(audio_file),
                output_mp4=str(scene_mp4),
                assets_dir=assets_dir,
                work_dir=str(episode_dir / "frames_tmp"),
                resolution=(1280, 720),
                fps=12,
                sfx_path=sfx_path_str,
            )

            # حذف ملف الصوت فوراً بعد دمجه في مشهد الفيديو
            audio_file.unlink(missing_ok=True)

            if vault and archive_scenes_to_vault:
                # أرشفة المشهد في جروبات التخزين وحذفه من السيرفر ثم تحميله وقت الدمج النهائي
                rec = await vault.upload_file(
                    key_name=f"ep_scene_{idx:04d}",
                    file_path=str(scene_mp4),
                    caption=f"🎞️ {story_title} - مشهد {idx}",
                    delete_local_after=True,
                )
                scene_mp4_paths.append(rec["key"])
            else:
                scene_mp4_paths.append(str(scene_mp4))

        # لو كنا أرشفنا المشاهد في المخزن، نرجعها مؤقتاً للدمج ثم نحذفها بعد الدمج
        local_clips_for_concat: list[str] = []
        if vault and archive_scenes_to_vault:
            await notify("📥 جاري استرجاع المشاهد من مخزن تليجرام للدمج النهائي...")
            for key_or_path in scene_mp4_paths:
                restored = episode_dir / f"restored_{Path(key_or_path).name}.mp4"
                await vault.download_file(key_or_path, str(restored))
                local_clips_for_concat.append(str(restored))
        else:
            local_clips_for_concat = scene_mp4_paths

        # 3. الدمج النهائي للفيديو الكامل
        await notify("🧩 جاري دمج كل المشاهد في الفيديو النهائي...")
        final_video_path = str(episode_dir / "final_episode.mp4")
        concat_scene_videos(
            scene_mp4_list=local_clips_for_concat,
            output_final_mp4=final_video_path,
            work_dir=str(episode_dir / "concat_tmp"),
            cleanup_scenes=True,
        )

        vault_record = None
        if vault:
            await notify("☁️ جاري رفع الفيديو النهائي إلى مخزن تليجرام...")
            vault_record = await vault.upload_file(
                key_name=f"final_{story_title[:30]}",
                file_path=final_video_path,
                caption=f"🎬 الفيديو النهائي: {story_title}\nعدد المشاهد: {total_scenes}",
                delete_local_after=False,
            )

        return {
            "title": story_title,
            "total_scenes": total_scenes,
            "final_video_path": final_video_path,
            "vault_record": vault_record,
        }

    finally:
        # تنظيف مجلدات الفريمات المؤقتة المتبقية
        for sub in ["frames_tmp", "concat_tmp"]:
            p = episode_dir / sub
            if p.exists():
                shutil.rmtree(p, ignore_errors=True)
