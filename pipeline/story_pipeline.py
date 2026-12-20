import asyncio
import functools
import json
import os
import shutil
import subprocess
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import threading
from pathlib import Path
from typing import Callable, Awaitable

from engine.assets_manager import ensure_scene_assets
from engine.script_gen import (discover_models, head_numbers_enabled, pick_thumbnail_scene, short_title, finalize_scenes, generate_outline, normalize_outfits, generate_story_part, model_chain,
                               classify_gemini_error)
from engine.voice_and_concat import edge_is_dead, generate_narration, concat_scene_videos, split_for_telegram, TELEGRAM_SAFE_MB
from engine.renderer import render_scene, render_thumbnail
from engine.compress import compress_video, LIMIT_MB
from storage.telegram_vault import TelegramVaultManager


def _parse_res(value: str, default: tuple[int, int]) -> tuple[int, int]:
    try:
        w, h = value.lower().split("x")
        return int(w), int(h)
    except Exception:  # noqa: BLE001
        return default


def _mem_limit_mb() -> int | None:
    """حد الرامات للحاوية (cgroup v2 ثم v1) بالميجا، أو None لو مش معروف/غير محدود."""
    for path in ("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory/memory.limit_in_bytes"):
        try:
            raw = Path(path).read_text().strip()
            if raw.isdigit() and int(raw) < 1 << 50:
                return int(raw) // (1024 * 1024)
        except Exception:  # noqa: BLE001
            continue
    return None


def _make_silence(path: str, seconds: float) -> None:
    """صوت صامت للمشاهد اللي ملهاش تعليق (بدل ما التوليد يفشل)."""
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono",
         "-t", str(max(1.0, seconds)), "-c:a", "libmp3lame", "-q:a", "9", path],
        check=True,
    )


def _fmt_eta(seconds: float) -> str:
    m, s = divmod(int(seconds), 60)
    return f"{m}د {s:02d}ث" if m else f"{s}ث"


async def run_cartoon_episode_pipeline(
    topic: str,
    total_parts: int = 4,
    scenes_per_part: int = 22,
    assets_dir: str = "assets",
    work_dir: str = "temp",
    voice: str = "ar-EG-ShakirNeural",
    vault: TelegramVaultManager | None = None,
    archive_scenes_to_vault: bool = False,
    on_progress: Callable[[str], Awaitable[None]] | None = None,
    render_workers: int | None = None,
    resolution: tuple[int, int] | None = None,
    fps: int | None = None,
    cancel_event: threading.Event | None = None,
    pause_event: threading.Event | None = None,  # لو اتعمل set الإنتاج يستنى عند أقرب نقطة آمنة
    auto_assets: bool = True,
    resume: bool = False,
) -> dict:
    """
    ينتج حلقة كرتون طويلة. التحسينات:
    - كل الدوال الثقيلة بتشتغل في threads فلا تحجب event loop الخاص بالبوت.
    - التعليق الصوتي (شبكة) والرسم (CPU) والرفع (شبكة) بيتداخلوا بدل ما يتنفذوا ورا بعض.
    - ضبط السرعة من env: RENDER_WORKERS (افتراضي 2)، RENDER_RES (مثلاً 854x480)، RENDER_FPS.
    """
    # الافتراضي بيتظبط على رامات السيرفر: ≤ 512MB → عامل واحد و 854x480 (أمان من قتل ffmpeg)
    mem = _mem_limit_mb()
    low_mem = mem is not None and mem <= 512
    workers = render_workers or int(os.getenv("RENDER_WORKERS", "1" if low_mem else "2"))
    resolution = resolution or _parse_res(
        os.getenv("RENDER_RES", "854x480" if low_mem else "1280x720"), (854, 480) if low_mem else (1280, 720)
    )
    fps = fps or int(os.getenv("RENDER_FPS", "12"))
    tts_concurrency = int(os.getenv("TTS_CONCURRENCY", "2"))
    upload_concurrency = int(os.getenv("UPLOAD_CONCURRENCY", "2"))

    work_p = Path(work_dir)
    episode_dir = work_p / "current_episode"
    if episode_dir.exists() and not resume:
        shutil.rmtree(episode_dir, ignore_errors=True)
    episode_dir.mkdir(parents=True, exist_ok=True)

    # ---- نقاط الحفظ: بتخلّي الحلقة تكمّل بعد أي إيقاف/restart من آخر حاجة خلصت ----
    progress_path = episode_dir / "progress.json"
    progress: dict = {"scenes": {}, "final": None}
    if resume and progress_path.exists():
        try:
            progress = json.loads(progress_path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            progress = {"scenes": {}, "final": None}
    if resume:  # امسح أي ملفات نص-مكتملة من التشغيل اللي اتقطع
        for sub in ["frames_tmp", "concat_tmp"]:
            shutil.rmtree(episode_dir / sub, ignore_errors=True)
        for leftover in list(episode_dir.glob("voice_*.mp3")) + list(episode_dir.glob("*.part.mp4")) + list(episode_dir.glob("*.cmp.mp4")):
            leftover.unlink(missing_ok=True)

    def _atomic_write(path: Path, text: str) -> None:
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)

    def save_progress() -> None:
        _atomic_write(progress_path, json.dumps(progress, ensure_ascii=False))

    cancel_event = cancel_event or threading.Event()
    started = time.monotonic()
    pool = ThreadPoolExecutor(max_workers=workers + tts_concurrency + upload_concurrency + 2)
    loop = asyncio.get_running_loop()
    pause_event = pause_event or threading.Event()

    async def checkpoint():
        """نقطة توقف مؤقت آمنة: لو اتطلب إيقاف مؤقت يستنى هنا لحد الاستئناف (والإيقاف النهائي يفضل شغال)."""
        nonlocal started
        if cancel_event.is_set():
            raise asyncio.CancelledError()
        if not pause_event.is_set():
            return
        t0 = time.monotonic()
        await notify("⏸ الإنتاج متوقف مؤقتاً (المشاهد اللي بتترسم دلوقتي هتخلص الأول). اضغط ▶️ استئناف للمتابعة.")
        while pause_event.is_set():
            if cancel_event.is_set():
                raise asyncio.CancelledError()
            await asyncio.sleep(1)
        started += time.monotonic() - t0  # وقت التوقف ما يتحسبش في الوقت المتبقي
        await notify("▶️ تم الاستئناف، بكمّل الإنتاج...")

    async def run_blocking(fn, **kwargs):
        return await loop.run_in_executor(pool, functools.partial(fn, **kwargs))

    async def notify(msg: str):
        if on_progress:
            try:
                await on_progress(msg)
            except Exception:  # noqa: BLE001  فشل إشعار لا يجب أن يوقف الإنتاج
                pass

    async def compress_if_big(path: str) -> None:
        """لو الفيديو أكبر من حد التحميل (20MB) يتضغط في مكانه."""
        try:
            size = Path(path).stat().st_size
            if size > LIMIT_MB * 1024 * 1024:
                await notify(f"🗜️ الفيديو {size / 1048576:.0f}MB — جاري ضغطه لأقل من {LIMIT_MB:.0f}MB...")
                await run_blocking(compress_video, src=path)
                await notify(f"✅ بعد الضغط: {Path(path).stat().st_size / 1048576:.1f}MB")
        except Exception as e:  # noqa: BLE001  فشل الضغط ما يوقفش الإنتاج (التقسيم هيشتغل بعده)
            await notify(f"⚠️ تعذّر ضغط الفيديو: {str(e)[:120]}")

    async def prepare_delivery(final_path: str) -> tuple[list[str], str | None, str]:
        """يجهّز الإرسال من غير ما يلمس الأصلي:
        - ≤ حد تليجرام: يتبعت الأصلي كما هو (جزء واحد).
        - أكبر: الأصلي يتقسّم لأجزاء + نسخة كاملة مضغوطة (small) تتبعت معاهم.
        يرجّع (الأجزاء، مسار النسخة المضغوطة أو None، الملف اللي هيتخزّن في المخزن ≤ حد التحميل)."""
        fp = Path(final_path)
        for old in fp.parent.glob(f"{fp.stem}_part*.mp4"):  # أجزاء قديمة من نسخة سابقة
            old.unlink(missing_ok=True)
        size = fp.stat().st_size
        small_p = fp.with_name(fp.stem + "_small.mp4")
        small: str | None = None
        vault_src = str(fp)
        if size > LIMIT_MB * 1024 * 1024:
            try:
                if not (small_p.exists() and small_p.stat().st_size > 0 and small_p.stat().st_mtime >= fp.stat().st_mtime):
                    await notify(f"🗜️ الفيديو {size / 1048576:.0f}MB — بعمل نسخة كاملة مضغوطة (أقل من {LIMIT_MB:.0f}MB)...")
                    await run_blocking(compress_video, src=str(fp), dest=str(small_p))
                vault_src = str(small_p)
                if size > TELEGRAM_SAFE_MB * 1024 * 1024:
                    small = str(small_p)  # هتتبعت مع الأجزاء
            except Exception as e:  # noqa: BLE001
                small_p.unlink(missing_ok=True)
                await notify(f"⚠️ تعذّر عمل النسخة المضغوطة: {str(e)[:120]}")
        parts: list[str] = await run_blocking(split_for_telegram, video_path=str(fp))
        if len(parts) > 1:
            await notify(f"✂️ الفيديو {size / 1048576:.0f}MB أكبر من حد تليجرام: اتقسّم لـ {len(parts)} أجزاء بالجودة الأصلية" +
                         (" + نسخة كاملة مضغوطة." if small else "."))
        return parts, small, vault_src

    async def gemini_retry(label: str, func, **kwargs):
        """يشغّل دالة Gemini: 404 → يكتشف الموديلات المتاحة فعلاً على المفتاح ويشيل الميّت؛ 503/429 → يبدّل موديل وينتظر تصاعدياً."""
        chain, midx, fails, cycles, last_err = model_chain(), 0, 0, 0, None
        dead: set[str] = set()
        discovered = False
        for attempt in range(12):
            try:
                return await run_blocking(func, model_name=chain[midx], **kwargs)
            except Exception as e:  # noqa: BLE001
                last_err = e
                kind, why = classify_gemini_error(e)
                if kind == "fatal" or attempt == 11:
                    break
                if kind == "model":
                    dead.add(chain[midx])
                    if not discovered:
                        discovered = True
                        try:
                            found = await run_blocking(discover_models)
                        except Exception:  # noqa: BLE001
                            found = []
                        alive = [m for m in found if m not in dead]
                        if alive:
                            chain, midx, fails = alive, 0, 0
                            await notify(f"🔎 الموديل {', '.join(sorted(dead))} مش متاح. هستخدم المتاح على مفتاحك: {', '.join(alive[:4])}")
                            continue
                    chain = [m for m in chain if m not in dead]
                    if not chain:
                        break
                    midx %= len(chain)
                    await asyncio.sleep(1)
                    continue
                fails += 1
                if kind == "backoff" or fails >= 2:
                    midx = (midx + 1) % len(chain)
                    fails = 0
                if kind == "quick":
                    wait = 3
                elif midx != 0:
                    wait = 3
                else:
                    wait = min(10 * 2 ** cycles, 60)
                    cycles += 1
                await notify(f"⏳ تعذّر {label}: {why}\nإعادة المحاولة بعد {wait}ث ({attempt + 2}/12) — الموديل: {chain[midx]}")
                await asyncio.sleep(wait)
        extra = f" (موديلات مش متاحة: {', '.join(sorted(dead))})" if dead else ""
        raise RuntimeError(f"فشل {label}: {last_err}{extra}")

    all_scenes: list[dict] = []
    outline: dict | None = None
    previous_tail: list[str] = []
    story_title = f"قصة: {topic[:50]}"
    previous_summary = ""
    part_summaries: list[str] = []
    outfit_state: dict = {}  # آخر زي لكل شخصية (بيتنقل من جزء للتاني)
    global_scene_counter = 0
    tasks: list[asyncio.Task] = []

    try:
        # ---------- 0. خطة القصة كاملة (بداية/عقدة/مفاجأة/نهاية) عشان الأجزاء تكمّل بعض ومفيش تكرار ----------
        outline_file = episode_dir / "outline.json"
        if resume and outline_file.exists():
            try:
                outline = json.loads(outline_file.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                outline = None
        if outline is None:
            await notify("🧠 جاري كتابة خطة القصة (البداية والعقدة والمفاجأة والنهاية)...")
            try:
                outline = await gemini_retry(
                    "كتابة خطة القصة", generate_outline,
                    topic=topic, total_parts=total_parts, scenes_per_part=scenes_per_part, assets_dir=assets_dir)
                _atomic_write(outline_file, json.dumps(outline, ensure_ascii=False))
            except Exception as e:  # noqa: BLE001  لو الخطة فشلت نكمّل من غيرها بدل ما نوقف الحلقة
                outline = None
                await notify(f"⚠️ تعذّرت كتابة الخطة ({str(e)[:100]}) — هكمّل بدونها.")
        if outline and outline.get("title"):
            story_title = outline["title"]

        # ---------- 1. السيناريو (متسلسل لأن كل جزء يعتمد على ملخص اللي قبله) ----------
        for part_num in range(1, total_parts + 1):
            await checkpoint()
            part_file = episode_dir / f"part_{part_num:02d}.json"
            part_data, last_err = None, None
            if resume and part_file.exists():
                try:
                    part_data = json.loads(part_file.read_text(encoding="utf-8"))
                    await notify(f"♻️ استرجاع سيناريو الجزء {part_num} من {total_parts} (كان متولّد قبل التوقف)")
                except Exception:  # noqa: BLE001
                    part_data = None
            if part_data is None:
                await notify(f"✍️ جاري توليد سيناريو الجزء {part_num} من {total_parts}...")
            if part_data is None:
                part_data = await gemini_retry(
                    f"توليد الجزء {part_num}",
                    generate_story_part,
                    topic=topic,
                    part_number=part_num,
                    total_parts=total_parts,
                    scenes_per_part=scenes_per_part,
                    previous_summary=previous_summary,
                    previous_tail=previous_tail,
                    outline=outline,
                    outfit_state=dict(outfit_state),
                    background_usage=dict(Counter(x.get("background") for x in all_scenes if x.get("background"))),
                    character_usage=dict(Counter(c.get("name") for x in all_scenes for c in x.get("characters", []) if c.get("name"))),
                    known_characters=sorted({c.get("name") for x in all_scenes for c in x.get("characters", []) if c.get("name")}),
                    known_backgrounds=sorted({x.get("background") for x in all_scenes if x.get("background")}),
                    assets_dir=assets_dir,
                )
            if not part_file.exists():
                _atomic_write(part_file, json.dumps(part_data, ensure_ascii=False))

            if part_num == 1 and part_data.get("title"):
                story_title = part_data["title"]

            part_scenes = part_data.get("scenes", [])
            outfit_state = normalize_outfits(part_scenes, outfit_state)  # يشتغل مع الأجزاء الجديدة والمسترجعة
            for sc in part_scenes:
                global_scene_counter += 1
                sc["id"] = global_scene_counter
                all_scenes.append(sc)

            narr = [x.get("narration", "") for x in part_scenes if x.get("narration")]
            summ = (part_data.get("summary") or "").strip()
            if not summ and narr:  # أجزاء قديمة من غير summary: اقتطاف احتياطي
                picks = narr[:2] + narr[len(narr) // 2: len(narr) // 2 + 1] + narr[-3:]
                summ = " | ".join(dict.fromkeys(picks))
            if summ:
                part_summaries.append(f"[ج{part_num}] {summ}")
            previous_summary = "\n".join(part_summaries)[-3500:]
            previous_tail = narr[-3:]

        # تنضيف نهائي: شيل "يتبع"، طابق الخلفية/المؤثر مع الكابشن، كسّر التكرار، وظبّط العدّاد التنازلي
        finalize_scenes(all_scenes, assets_dir, outline=outline, numbers=head_numbers_enabled(topic))

        script_json_path = episode_dir / "script.json"
        script_json_path.write_text(
            json.dumps({"title": story_title, "scenes": all_scenes}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        if vault:
            try:
                await vault.upload_file(
                    key_name=f"script_{story_title[:25]}",
                    file_path=str(script_json_path),
                    caption=f"📜 سيناريو: {story_title}",
                    delete_local_after=False,
                )
            except Exception:  # noqa: BLE001  فشل أرشفة السيناريو لا يوقف الإنتاج
                pass

        # ---------- 1.5 توليد أي أصول ناقصة (خلفيات/شخصيات) تلقائياً ----------
        if auto_assets:
            generated = await run_blocking(ensure_scene_assets, scenes=all_scenes, assets_dir=assets_dir)
            if generated:
                await notify(f"🎨 تم توليد {len(generated)} أصل ناقص تلقائياً (استبدلها بصورك متى شئت)")

        final_info = progress.get("final") if resume else None
        total_scenes = len(all_scenes)
        if final_info and final_info.get("parts") and all(Path(x).exists() for x in final_info["parts"]):
            await notify("♻️ الفيديو النهائي كان جاهز قبل التوقف، بكمّل من مرحلة الإرسال.")
            final_video_path = final_info["path"]
            final_parts = list(final_info["parts"])
            small_path = None
            vault_src = final_video_path
            if Path(final_video_path).exists():
                final_parts, small_path, vault_src = await prepare_delivery(final_video_path)
                progress["final"] = {"path": final_video_path, "parts": list(final_parts), "small": small_path}
                save_progress()
        else:
            # ---------- 2. المشاهد: صوت ∥ رسم ∥ رفع بشكل متداخل ----------
            total_scenes = len(all_scenes)
            tts_sem = asyncio.Semaphore(tts_concurrency)
            tts_warned: list[bool] = []
            render_sem = asyncio.Semaphore(workers)
            upload_sem = asyncio.Semaphore(upload_concurrency)
            done = 0
            new_done = 0
            archive = bool(vault and archive_scenes_to_vault)

            resumed_n = sum(1 for v in progress["scenes"].values() if v) if resume else 0
            if resumed_n:
                await notify(f"♻️ استكمال: {resumed_n} مشهد جاهز من قبل، باقي {total_scenes - resumed_n}")
            await notify(
                f"🎬 بدء تنفيذ {total_scenes} مشهد ({resolution[0]}x{resolution[1]} @ {fps}fps، {workers} عمّال)..."
            )

            async def process_scene(idx: int, scene: dict) -> tuple[str, str]:
                nonlocal done, new_done
                await checkpoint()
                audio_file = episode_dir / f"voice_{idx:04d}.mp3"
                scene_mp4 = episode_dir / f"scene_{idx:04d}.mp4"
                scene_tmp = episode_dir / f"scene_{idx:04d}.part.mp4"

                # مشهد اتعمل قبل التوقف؟ استخدمه وما تعيدش رسمه
                prev = progress["scenes"].get(str(idx)) if resume else None
                if prev:
                    kind_p, val_p = prev
                    if kind_p == "vault" or (Path(val_p).exists() and Path(val_p).stat().st_size > 0):
                        done += 1
                        return (kind_p, val_p)

                text = (scene.get("narration") or "").strip()
                async with tts_sem:
                    if text:
                        await run_blocking(generate_narration, text=text, output_mp3=str(audio_file), voice=voice)
                        if edge_is_dead() and not tts_warned:
                            tts_warned.append(True)
                            await notify("⚠️ خدمة صوت مايكروسوفت (edge-tts) واقفة على السيرفر دلوقتي، كمّلت بصوت Google للمشاهد الجاية.")
                    else:
                        await run_blocking(_make_silence, path=str(audio_file),
                                           seconds=float(scene.get("duration_hint", 4)))

                sfx_name = scene.get("sfx")
                sfx_file = Path(assets_dir) / "sfx" / f"{sfx_name}.mp3" if sfx_name else None
                sfx_path_str = str(sfx_file) if (sfx_file and sfx_file.exists()) else None

                await checkpoint()
                async with render_sem:
                    for render_try in range(3):  # ffmpeg ممكن يتقتل لنقص الرامات: حاول تاني
                        try:
                            await run_blocking(
                                render_scene,
                                scene=scene,
                                audio_path=str(audio_file),
                                output_mp4=str(scene_tmp),
                                assets_dir=assets_dir,
                                work_dir=str(episode_dir / "frames_tmp"),
                                resolution=resolution,
                                fps=fps,
                                sfx_path=sfx_path_str,
                                should_stop=cancel_event.is_set,
                            )
                            break
                        except RuntimeError:
                            if render_try == 2 or cancel_event.is_set():
                                raise
                            scene_tmp.unlink(missing_ok=True)
                            await asyncio.sleep(3)
                audio_file.unlink(missing_ok=True)
                os.replace(scene_tmp, scene_mp4)  # المشهد ما يتعتبرش جاهز إلا بعد اكتماله

                result = ("local", str(scene_mp4))
                if archive:
                    async with upload_sem:
                        try:
                            rec = await vault.upload_file(
                                key_name=f"ep_scene_{idx:04d}",
                                file_path=str(scene_mp4),
                                caption=f"🎞️ {story_title} - مشهد {idx}",
                                delete_local_after=True,
                            )
                            result = ("vault", rec["key"])
                        except Exception:  # noqa: BLE001  لو الرفع فشل يفضل المشهد محلياً
                            pass

                done += 1
                new_done += 1
                progress["scenes"][str(idx)] = [result[0], result[1]]
                save_progress()
                if done == 1 or done % 10 == 0 or done == total_scenes:
                    elapsed = time.monotonic() - started
                    eta = (elapsed / max(new_done, 1)) * (total_scenes - done)
                    await notify(f"🎬 اكتمل {done}/{total_scenes} مشهد — المتبقي تقريباً {_fmt_eta(eta)}")
                return result

            tasks = [asyncio.create_task(process_scene(i, sc)) for i, sc in enumerate(all_scenes, start=1)]
            scene_results: list[tuple[str, str]] = list(await asyncio.gather(*tasks))  # يحافظ على ترتيب المشاهد

            # ---------- استرجاع المشاهد المؤرشفة (بالتوازي) ----------
            if any(kind == "vault" for kind, _ in scene_results):
                await notify("📥 جاري استرجاع المشاهد من مخزن تليجرام للدمج النهائي...")
                dl_sem = asyncio.Semaphore(3)

                async def restore(i: int, kind: str, val: str) -> str:
                    if kind == "local":
                        return val
                    dest = episode_dir / f"restored_{i:04d}.mp4"
                    async with dl_sem:
                        await vault.download_file(val, str(dest))
                    return str(dest)

                local_clips = list(await asyncio.gather(
                    *[restore(i, k, v) for i, (k, v) in enumerate(scene_results, start=1)]
                ))
            else:
                local_clips = [v for _, v in scene_results]

            # ---------- 3. الدمج النهائي ----------
            await checkpoint()
            await notify("🧩 جاري دمج كل المشاهد في الفيديو النهائي...")
            final_video_path = str(episode_dir / "final_episode.mp4")
            await run_blocking(
                concat_scene_videos,
                scene_mp4_list=local_clips,
                output_final_mp4=final_video_path,
                work_dir=str(episode_dir / "concat_tmp"),
                cleanup_scenes=True,
            )

            # احفظ نقطة "الدمج خلص" فوراً (قبل الضغط/التقسيم): لو السيرفر وقع هنا الاستكمال يكمّل من الضغط والإرسال
            # من غير ما يعيد رسم المشاهد (المشاهد بتتمسح بعد الدمج).
            progress["final"] = {"path": final_video_path, "parts": [final_video_path]}
            save_progress()

            final_parts, small_path, vault_src = await prepare_delivery(final_video_path)
            progress["final"] = {"path": final_video_path, "parts": list(final_parts), "small": small_path}
            save_progress()

        vault_records: list[dict] = []
        if vault:
            await notify("☁️ جاري رفع الفيديو النهائي إلى مخزن تليجرام...")
            try:
                _key = f"final_{story_title[:30]}"
                _old = vault.index.get(_key)
                if resume and _old and _old.get("file_id"):  # اترفع قبل الـ restart: ما نرفعوش تاني
                    vault_records.append(_old)
                else:
                    vault_records.append(await vault.upload_file(
                        key_name=_key, file_path=vault_src,
                        caption=f"🎬 {story_title}\nعدد المشاهد: {total_scenes}", delete_local_after=False))
            except Exception as e:  # noqa: BLE001
                await notify(f"⚠️ تعذّر رفع الفيديو للمخزن: {str(e)[:120]}")

        # صورة مصغّرة + عناوين مقترحة (نصايح يوتيوب: عنوان قصير، صورة بكلمة كبيرة واضحة)
        thumb_path = ""
        titles = list((outline or {}).get("titles") or [short_title(story_title)])
        try:
            if os.getenv("THUMBNAIL", "true").strip().lower() not in ("0", "false", "off", "no"):
                scene_pick = pick_thumbnail_scene(all_scenes)
                if scene_pick:
                    ttext = (outline or {}).get("thumbnail_text") or " ".join(short_title(story_title).split()[:3])
                    thumb_path = await run_blocking(
                        render_thumbnail, scene=scene_pick, text=ttext,
                        out_jpg=str(episode_dir / "thumbnail.jpg"), assets_dir=assets_dir)
        except Exception as e:  # noqa: BLE001  الصورة المصغّرة إضافية، ما توقفش الحلقة
            thumb_path = ""
            await notify(f"⚠️ تعذّر عمل الصورة المصغّرة: {str(e)[:100]}")

        return {
            "title": story_title,
            "thumbnail_path": thumb_path,
            "titles": titles,
            "total_scenes": total_scenes,
            "final_video_path": final_video_path,
            "final_parts": final_parts,
            "small_path": small_path,
            "vault_matches_final": bool(vault_records) and vault_src == final_video_path and len(final_parts) == 1,
            "vault_matches_small": bool(vault_records) and bool(small_path) and vault_src == small_path,
            "vault_record": vault_records[0] if vault_records else None,
            "vault_records": vault_records,
            "elapsed_sec": int(time.monotonic() - started),
        }

    except asyncio.CancelledError:
        cancel_event.set()  # يوقف الـ threads اللي بترسم دلوقتي
        raise

    finally:
        # لو حصل خطأ: أوقف باقي المهام المعلّقة بدل ما تكمل في الخلفية
        cancel_event.set()
        for t in tasks:
            if not t.done():
                t.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        pool.shutdown(wait=False, cancel_futures=True)

        for sub in ["frames_tmp", "concat_tmp"]:
            p = episode_dir / sub
            if p.exists():
                shutil.rmtree(p, ignore_errors=True)
        for leftover in episode_dir.glob("voice_*.mp3"):
            leftover.unlink(missing_ok=True)
