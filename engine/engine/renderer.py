import math
import os
import shutil
import subprocess
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont


def get_audio_duration(audio_path: str, fallback: float = 5.0) -> float:
    """معرفة مدة ملف الصوت بالثواني عبر ffprobe."""
    try:
        cmd = [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            audio_path,
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, check=True)
        val = float(res.stdout.strip())
        return max(val, 1.0)
    except Exception:
        return max(fallback, 1.0)


def load_image_safe(path: Path, fallback_size=(1280, 720), fallback_color=(40, 44, 52, 255)) -> Image.Image:
    if path.exists():
        return Image.open(path).convert("RGBA")
    return Image.new("RGBA", fallback_size, fallback_color)


def resolve_character_sprite(assets_dir: Path, char_name: str, emotion: str, action: str, frame_idx: int, fps: int) -> Image.Image:
    """
    يبحث عن صورة الشخصية حسب:
    1. وضع المشي: char_walk_1.png / char_walk_2.png
    2. تعبير الوجه: char_<emotion>.png
    3. الافتراضي: char_neutral.png أو مربع بديل بسيط لو الصورة غير موجودة بعد.
    """
    char_folder = assets_dir / "characters" / char_name

    if action == "walk":
        step = (frame_idx // max(1, fps // 4)) % 2 + 1
        walk_path = char_folder / f"walk_{step}.png"
        if walk_path.exists():
            return Image.open(walk_path).convert("RGBA")

    emotion_path = char_folder / f"{emotion}.png"
    if emotion_path.exists():
        return Image.open(emotion_path).convert("RGBA")

    neutral_path = char_folder / "neutral.png"
    if neutral_path.exists():
        return Image.open(neutral_path).convert("RGBA")

    # بديل مؤقت لو بتختبر الكود قبل رفع صور الشخصية
    box = Image.new("RGBA", (220, 340), (70, 130, 220, 255))
    draw = ImageDraw.Draw(box)
    draw.rectangle([10, 10, 210, 330], outline=(255, 255, 255, 255), width=4)
    draw.text((25, 140), f"{char_name}\n{emotion}\n{action}", fill=(255, 255, 255, 255))
    return box


def compute_position(pos_name: str, canvas_w: int, canvas_h: int, sprite_w: int, sprite_h: int, progress: float, action: str) -> tuple[int, int]:
    y_base = int(canvas_h * 0.88) - sprite_h

    if pos_name == "left_to_center" or action == "walk":
        start_x = -sprite_w // 2
        end_x = int(canvas_w * 0.42) - sprite_w // 2
        x = int(start_x + (end_x - start_x) * min(1.0, progress * 1.15))
    elif pos_name == "left":
        x = int(canvas_w * 0.22) - sprite_w // 2
    elif pos_name == "right":
        x = int(canvas_w * 0.78) - sprite_w // 2
    else:
        x = int(canvas_w * 0.5) - sprite_w // 2

    y = y_base
    if action == "walk":
        y += int(abs(math.sin(progress * math.pi * 8)) * -10)
    elif action == "idle":
        y += int(math.sin(progress * math.pi * 2) * 3)
    elif action == "idle_shake":
        x += int(math.sin(progress * math.pi * 24) * 6)
    elif action == "pop_in":
        pop_p = min(1.0, progress * 4)
        x = int((x - 120) + 120 * pop_p)

    return x, y


def apply_camera(frame: Image.Image, camera_mode: str, progress: float) -> Image.Image:
    w, h = frame.size
    zoom = 1.0
    offset_x = 0
    offset_y = 0

    if camera_mode == "zoom_in_slow":
        zoom = 1.0 + 0.15 * progress
    elif camera_mode == "snap_zoom_face":
        snap_p = min(1.0, progress * 3.0)
        zoom = 1.0 + 0.25 * snap_p
        offset_y = -int(h * 0.06 * snap_p)
    elif camera_mode == "pan_right":
        zoom = 1.12
        offset_x = int((w * 0.08) * progress)
    elif camera_mode == "pan_left":
        zoom = 1.12
        offset_x = -int((w * 0.08) * progress)

    if zoom <= 1.0 and offset_x == 0 and offset_y == 0:
        return frame

    new_w = int(w * zoom)
    new_h = int(h * zoom)
    resized = frame.resize((new_w, new_h), Image.Resampling.BICUBIC)

    crop_x = max(0, min(new_w - w, (new_w - w) // 2 + offset_x))
    crop_y = max(0, min(new_h - h, (new_h - h) // 2 + offset_y))
    return resized.crop((crop_x, crop_y, crop_x + w, crop_y + h))


def draw_caption(frame: Image.Image, text: str) -> Image.Image:
    if not text:
        return frame
    draw = ImageDraw.Draw(frame)
    w, h = frame.size
    font = ImageFont.load_default(size=36) if hasattr(ImageFont.load_default(), "size") or "size" in ImageFont.load_default.__init__.__code__.co_varnames else ImageFont.load_default()

    bbox = draw.textbbox((0, 0), text, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    pad_x, pad_y = 24, 12
    box_w = tw + pad_x * 2
    box_h = th + pad_y * 2
    bx = (w - box_w) // 2
    by = int(h * 0.10)

    draw.rounded_rectangle([bx, by, bx + box_w, by + box_h], radius=14, fill=(15, 15, 20, 210))
    draw.text((bx + pad_x, by + pad_y), text, fill=(255, 220, 60, 255), font=font)
    return frame


def render_scene(
    scene: dict,
    audio_path: str,
    output_mp4: str,
    assets_dir: str = "assets",
    work_dir: str = "temp",
    resolution: tuple[int, int] = (1280, 720),
    fps: int = 12,
    sfx_path: str | None = None,
) -> str:
    assets_p = Path(assets_dir)
    scene_id = scene.get("id", 1)
    frames_dir = Path(work_dir) / f"frames_scene_{scene_id:04d}"
    if frames_dir.exists():
        shutil.rmtree(frames_dir)
    frames_dir.mkdir(parents=True, exist_ok=True)

    duration = get_audio_duration(audio_path, fallback=float(scene.get("duration_hint", 5)))
    total_frames = max(1, int(round(duration * fps)))

    bg_name = scene.get("background", "bg_room")
    bg_img = load_image_safe(assets_p / "backgrounds" / f"{bg_name}.png", fallback_size=resolution)
    bg_img = bg_img.resize((int(resolution[0] * 1.25), int(resolution[1] * 1.25)), Image.Resampling.BILINEAR)

    camera_mode = scene.get("camera", "static")
    caption_text = scene.get("on_screen_text", "").strip()
    characters = scene.get("characters", [])

    has_walk = any(c.get("action") == "walk" for c in characters)

    try:
        for i in range(total_frames):
            progress = i / max(1, total_frames - 1)
            canvas = Image.new("RGBA", resolution, (0, 0, 0, 255))

            # Parallax للخلفية عند المشي
            bg_x = -int(progress * (bg_img.width - resolution[0]) * 0.6) if has_walk else -((bg_img.width - resolution[0]) // 2)
            bg_y = -(bg_img.height - resolution[1]) // 2
            canvas.paste(bg_img, (bg_x, bg_y))

            for ch in characters:
                emotion = ch.get("emotion", "neutral")
                action = ch.get("action", "idle")
                if ch.get("talking") and emotion == "neutral":
                    # تبديل بسيط أثناء الكلام لو في صورة talk موجودة
                    emotion = "talk" if (i // max(1, fps // 5)) % 2 == 0 else "neutral"

                sprite = resolve_character_sprite(assets_p, ch.get("name", "hero"), emotion, action, i, fps)
                # تحجيم مناسب للشخصية
                target_h = int(resolution[1] * 0.52)
                aspect = sprite.width / max(1, sprite.height)
                sprite = sprite.resize((int(target_h * aspect), target_h), Image.Resampling.BILINEAR)

                cx, cy = compute_position(
                    ch.get("position", "center"),
                    resolution[0],
                    resolution[1],
                    sprite.width,
                    sprite.height,
                    progress,
                    action,
                )
                canvas.paste(sprite, (cx, cy), sprite)

            canvas = apply_camera(canvas, camera_mode, progress)
            canvas = draw_caption(canvas, caption_text)

            frame_file = frames_dir / f"f_{i:04d}.jpg"
            canvas.convert("RGB").save(frame_file, "JPEG", quality=82, optimize=True)

        Path(output_mp4).parent.mkdir(parents=True, exist_ok=True)
        input_pattern = str(frames_dir / "f_%04d.jpg")

        # دمج الفريمات مع الصوت عبر FFmpeg
        cmd = [
            "ffmpeg",
            "-y",
            "-framerate",
            str(fps),
            "-i",
            input_pattern,
            "-i",
            audio_path,
        ]

        if sfx_path and Path(sfx_path).exists():
            cmd.extend(["-i", sfx_path, "-filter_complex", "[1:a][2:a]amix=inputs=2:duration=first:dropout_transition=2[aout]", "-map", "0:v", "-map", "[aout]"])
        else:
            cmd.extend(["-map", "0:v", "-map", "1:a"])

        cmd.extend([
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-crf",
            "25",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-shortest",
            output_mp4,
        ])

        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return output_mp4

    finally:
        # تنظيف الفريمات المؤقتة فوراً مهما حصل لتوفير مساحة السيرفر
        if frames_dir.exists():
            shutil.rmtree(frames_dir, ignore_errors=True)
