"""Shot-local frame interpolation and anime upscaling with optional NCNN tools."""
import os
import shutil
import subprocess
from pathlib import Path

from app.services import animation


def executable(variable, fallback):
    raw = os.getenv(variable) or shutil.which(fallback)
    if not raw:
        raise ValueError(f"Install {fallback} or set {variable}")
    path = Path(raw).expanduser().absolute()
    if not path.is_file() or not os.access(path, os.X_OK):
        raise ValueError(f"{variable} is not executable")
    return path


def rife_config():
    binary = executable("WEBTOON_RIFE", "rife-ncnn-vulkan")
    model = Path(os.getenv("WEBTOON_RIFE_MODEL", str(binary.parent / "rife-v4.6"))).expanduser().absolute()
    if not model.is_dir():
        raise ValueError("Set WEBTOON_RIFE_MODEL to an installed RIFE v4 model directory")
    return binary, model


def esrgan_config():
    binary = executable("WEBTOON_REALESRGAN", "realesrgan-ncnn-vulkan")
    models = Path(os.getenv("WEBTOON_REALESRGAN_MODELS", str(binary.parent / "models"))).expanduser().absolute()
    if not models.is_dir():
        raise ValueError("Set WEBTOON_REALESRGAN_MODELS to the installed model directory")
    return binary, models


def status():
    result = {}
    for key, check in (("rife", rife_config), ("realesrgan", esrgan_config)):
        try:
            check()
            result[key] = {"configured": True, "message": "Local executable and model directory detected"}
        except (ValueError, OSError) as exc:
            result[key] = {"configured": False, "message": str(exc)}
    return result


def execute(args, cwd, timeout=1800):
    try:
        result = subprocess.run([str(arg) for arg in args], cwd=cwd, capture_output=True,
                                text=True, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("Frame enhancement timed out") from exc
    if result.returncode:
        raise RuntimeError(f"Frame enhancement failed: {(result.stderr or result.stdout)[-1200:]}")


def check_frames(folder, count):
    paths = sorted(folder.glob("*.png"))
    if len(paths) != count or any(not path.is_file() or path.stat().st_size == 0 for path in paths):
        raise RuntimeError(f"Expected {count} enhanced frames, got {len(paths)}")
    if len({path.stem for path in paths}) != count:
        raise RuntimeError("Frame names are not unique")
    return paths


def finish_shot(source, target, work, duration, interpolation, upscale, resolution):
    """Encode a uniform output shot. Interpolation never sees across a cut."""
    fps = 48 if interpolation != "off" else 24
    width, height = (1920, 1080) if resolution == "1080p" else (animation.WIDTH, animation.HEIGHT)
    if interpolation not in ("off", "rife", "duplicate") or upscale not in ("off", "realesrgan"):
        raise ValueError("Unknown frame enhancement option")
    if upscale == "realesrgan" and resolution != "1080p":
        raise ValueError("Select 1080p with Real-ESRGAN")
    work = Path(work)
    # Only one shot's frames on disk at a time. PNGs may be large; check a
    # conservative raw-byte estimate before starting either external model.
    if interpolation == "rife" or upscale == "realesrgan":
        total = duration * 24 * animation.WIDTH * animation.HEIGHT * 3
        multiplier = 1 + (2 if interpolation == "rife" else 0) + (8 if upscale == "realesrgan" else 0)
        if shutil.disk_usage(work).free < total * multiplier + 128 * 1024 * 1024:
            raise RuntimeError("Insufficient scratch disk for frame enhancement; shorten the shot or disable enhancement")
        frames = work / "frames"
        frames.mkdir()
        animation.run_ffmpeg(["-i", source, "-an", "-vf", "fps=24", "-frames:v", duration * 24,
                               "-start_number", 0, frames / "%08d.png"], timeout=600)
        paths = check_frames(frames, duration * 24)
        frame_rate = 24
        if interpolation == "rife":
            binary, model = rife_config()
            out = work / "interpolated"
            out.mkdir()
            execute([binary, "-i", frames.absolute(), "-o", out.absolute(), "-m", model,
                     "-n", duration * 48, "-f", "%08d.png", "-j", "1:1:1"], binary.parent)
            paths = check_frames(out, duration * 48)
            shutil.rmtree(frames)
            frames, frame_rate = out, 48
        if upscale == "realesrgan":
            binary, models = esrgan_config()
            out = work / "upscaled"
            out.mkdir()
            execute([binary, "-i", frames.absolute(), "-o", out.absolute(), "-m", models,
                     "-n", "realesr-animevideov3", "-s", "2", "-f", "png", "-j", "1:1:1"], binary.parent)
            upgraded = check_frames(out, duration * frame_rate)
            if [path.stem for path in upgraded] != [path.stem for path in paths]:
                raise RuntimeError("Real-ESRGAN changed frame numbering")
            shutil.rmtree(frames)
            frames = out
        # FFmpeg glob input is lexical; numeric names are fixed-width from
        # the tools. This also supports tools beginning output at 0 or 1.
        inputs = ["-framerate", frame_rate, "-pattern_type", "glob", "-i", frames / "*.png"]
    else:
        inputs = ["-i", source]
    animation.run_ffmpeg([*inputs, "-an", "-vf",
                          f"fps={fps},scale={width}:{height}:flags=lanczos,setsar=1",
                          "-frames:v", duration * fps, "-c:v", "libx264", "-pix_fmt", "yuv420p",
                          "-preset", "fast", "-crf", 19, "-threads", 2, target], timeout=1200)
    metadata = animation.probe_video(target)
    if abs(metadata["duration_seconds"] - duration) > 0.12 or (metadata["width"], metadata["height"]) != (width, height):
        raise RuntimeError("Enhanced shot does not match its expected duration or resolution")
    return metadata
