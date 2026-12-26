"""Artist-controlled Rhubarb sprite rendering and optional local MuseTalk 1.5."""
import json
import math
import os
import shutil
import subprocess
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, ImageOps

from app.services import animation, dialogue
from app.services.character_assets import atomic_bytes, check_png

SHAPES = "ABCDEFGHX"
MAX_ATLAS_BYTES = 12 * 1024 * 1024


def speaker_id(speaker):
    return dialogue.digest(speaker)[:24]


def speaker_rows(board):
    return [{"shot_id": shot["shot_id"], "speaker": speaker,
             "id": f"{shot['shot_id']}-{speaker_id(speaker)}"}
            for shot in dialogue.plan(board)
            for speaker in dict.fromkeys(line["speaker"] for line in shot["lines"])]


def atlas_image(data):
    if len(data) > MAX_ATLAS_BYTES:
        raise ValueError("Mouth atlas exceeds 12 MiB")
    check_png(data)
    with Image.open(BytesIO(data)) as image:
        if image.width % 3 or image.height % 3 or min(image.size) < 24:
            raise ValueError("Atlas must be an evenly divisible 3×3 PNG grid")
        return image.convert("RGBA")


def placement(root, board, row_id):
    row = next((row for row in speaker_rows(board) if row["id"] == row_id), None)
    if row is None:
        raise ValueError("Unknown shot/speaker placement")
    return row, Path(root) / "finish" / "mouths" / f"{row_id}.png"


def check_rect(rect):
    x, y, width, height = [rect[key] for key in ("x", "y", "width", "height")]
    if any(type(n) not in (float, int) or not math.isfinite(n) for n in (x, y, width, height)):
        raise ValueError("Invalid mouth rectangle")
    if not (0 <= x < 1 and 0 <= y < 1 and 0.005 <= width <= 1 and 0.005 <= height <= 1
            and x + width <= 1.000001 and y + height <= 1.000001):
        raise ValueError("Mouth rectangle must fit within the 0–1 frame coordinates")
    return {"x": x, "y": y, "width": width, "height": height}


def save_placement(root, board, row_id, rect, data=None):
    row, path = placement(root, board, row_id)
    rect = check_rect(rect)
    if data is not None:
        atlas_image(data)
        atomic_bytes(path, data)
    elif not path.is_file():
        raise ValueError("Upload a mouth atlas first")
    dialogue.write_json(path.with_suffix(".json"), rect)
    return {**row, **rect}


def delete_placement(root, board, row_id):
    _, path = placement(root, board, row_id)
    path.with_suffix(".json").unlink(missing_ok=True)
    path.unlink(missing_ok=True)


def placements(root, board, run_id):
    result = []
    for row in speaker_rows(board):
        _, path = placement(root, board, row["id"])
        rect = dialogue.read_json(path.with_suffix(".json"))
        result.append({**row, "rect": check_rect(rect) if rect and path.is_file() else None,
                       "atlas_url": (f"/api/production/{run_id}/finish/mouths/{row['id']}"
                                     if rect and path.is_file() else None)})
    return result


def mouth_tiles(data, rect):
    image = atlas_image(data)
    w, h = image.width // 3, image.height // 3
    size = (max(1, round(rect["width"] * animation.WIDTH)),
            max(1, round(rect["height"] * animation.HEIGHT)))
    return {shape: image.crop((i % 3 * w, i // 3 * h, (i % 3 + 1) * w, (i // 3 + 1) * h))
            .resize(size, Image.Resampling.LANCZOS) for i, shape in enumerate(SHAPES)}


def cue_shape(cues, time, offset):
    for cue in cues:
        if offset + cue["start"] <= time < offset + cue["end"]:
            return cue["value"]
    return "X"


def render_sprites(root, board, shot, cues, target, work):
    """Composite actual mouth pixels on a static approved keyframe, at 24 fps.

    Position is user-reviewed, fixed relative to the padded canvas; this mode
    intentionally replaces camera/motion in that shot rather than drifting over it.
    """
    rows = [row for row in placements(root, board, "") if row["shot_id"] == shot["shot_id"]]
    if not rows or any(row["rect"] is None for row in rows):
        raise ValueError("Every speaker in the selected shot needs a mouth atlas and placement")
    lines = [line for line in cues["lines"] if line["shot_id"] == shot["shot_id"]]
    layers = []
    for row in rows:
        _, path = placement(root, board, row["id"])
        rect = row["rect"]
        own_lines = [line for line in lines if line["speaker"] == row["speaker"]]
        if not own_lines:
            raise ValueError("Mouth cues missing for selected speaker")
        layers.append((mouth_tiles(path.read_bytes(), rect),
                       (round(rect["x"] * animation.WIDTH), round(rect["y"] * animation.HEIGHT)), own_lines))
    with Image.open(animation.shot_file(root, shot["shot_id"], "keyframe")) as image:
        base = ImageOps.pad(ImageOps.exif_transpose(image).convert("RGBA"),
                            (animation.WIDTH, animation.HEIGHT), color=(0, 0, 0, 255))
    # Write a numbered sequence of actual composited frames. Cache identical
    # viseme combinations to avoid re-encoding an unchanged PNG repeatedly.
    frames = Path(work) / "mouth_frames"
    frames.mkdir()
    cache = {}
    for i in range(shot["duration_seconds"] * animation.FPS):
        time = (i + 0.5) / animation.FPS
        shapes = []
        for _, _, own in layers:
            value = "X"
            for line in own:
                if any(line["shot_start_seconds"] + cue["start"] <= time <
                       line["shot_start_seconds"] + cue["end"] for cue in line["mouth_cues"]):
                    value = cue_shape(line["mouth_cues"], time, line["shot_start_seconds"])
                    break
            shapes.append(value)
        key = tuple(shapes)
        frame = frames / f"{i:08d}.png"
        if key in cache:
            os.link(cache[key], frame)
        else:
            canvas = base.copy()
            for (tiles, position, _), shape in zip(layers, shapes):
                canvas.alpha_composite(tiles[shape], position)
            canvas.convert("RGB").save(frame, format="PNG")
            cache[key] = frame
    animation.run_ffmpeg(["-framerate", animation.FPS, "-start_number", 0, "-i", frames / "%08d.png",
                           "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "fast",
                           "-crf", 23, "-threads", 2, target], timeout=600)
    return {"mode": "rhubarb_sprites", "speakers": [row["speaker"] for row in rows]}


def musetalk_config():
    directory = os.getenv("WEBTOON_MUSETALK_DIR")
    python = os.getenv("WEBTOON_MUSETALK_PYTHON")
    if not directory or not python:
        raise ValueError("Set WEBTOON_MUSETALK_DIR and WEBTOON_MUSETALK_PYTHON")
    directory = Path(directory).expanduser().absolute()
    python = Path(python).expanduser().absolute()
    for path in (directory / "scripts/inference.py", directory / "models/musetalkV15/unet.pth",
                 directory / "models/musetalkV15/musetalk.json", python):
        if not path.is_file():
            raise ValueError(f"MuseTalk setup missing {path.name}")
    if not os.access(python, os.X_OK):
        raise ValueError("MuseTalk Python is not executable")
    return directory, python


def musetalk_status():
    try:
        musetalk_config()
        return {"configured": True, "message": "MuseTalk 1.5 files detected; test face detection locally"}
    except (OSError, ValueError) as exc:
        return {"configured": False, "message": str(exc)}


def musetalk_render(source, audio, target, duration):
    """Run official normal-inference entrypoint, then validate a silent result.

    MuseTalk invokes ffmpeg through a shell internally. Stage only controlled,
    whitespace-free paths, never pass user upload names or shell fragments.
    """
    directory, python = musetalk_config()
    with TemporaryDirectory(prefix="webtoon-muse-", dir="/tmp") as temp:
        temp = Path(temp)
        shutil.copyfile(source, temp / "input.mp4")
        shutil.copyfile(audio, temp / "speech.wav")
        config = temp / "task.json"  # OmegaConf accepts JSON as YAML.
        config.write_text(json.dumps({"task": {"video_path": str(temp / "input.mp4"),
                                  "audio_path": str(temp / "speech.wav"),
                                  "result_name": "synced.mp4"}}))
        args = [str(python), "-m", "scripts.inference", "--inference_config", str(config),
                "--result_dir", str(temp / "results"), "--unet_model_path", "models/musetalkV15/unet.pth",
                "--unet_config", "models/musetalkV15/musetalk.json", "--version", "v15",
                "--batch_size", "2", "--use_float16", "--ffmpeg_path",
                str(Path(shutil.which("ffmpeg") or "/usr/bin/ffmpeg").parent)]
        try:
            result = subprocess.run(args, cwd=directory, capture_output=True, text=True, timeout=1800)
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError("MuseTalk timed out") from exc
        output = temp / "results/v15/synced.mp4"
        if result.returncode or not output.is_file():
            raise RuntimeError("MuseTalk did not render the selected face: " +
                               (result.stderr or result.stdout)[-1000:])
        metadata = animation.probe_video(output)
        if abs(metadata["duration_seconds"] - duration) > 0.25:
            raise RuntimeError("MuseTalk output duration did not match the shot")
        animation.run_ffmpeg(["-i", output, "-an", "-vf",
                               f"fps=24,scale={animation.WIDTH}:{animation.HEIGHT}:force_original_aspect_ratio=decrease,"
                               f"pad={animation.WIDTH}:{animation.HEIGHT}:(ow-iw)/2:(oh-ih)/2,setsar=1,"
                               f"tpad=stop_mode=clone:stop_duration={duration},trim=duration={duration}",
                               "-frames:v", duration * animation.FPS, "-c:v", "libx264",
                               "-pix_fmt", "yuv420p", "-threads", 2, target], timeout=600)
