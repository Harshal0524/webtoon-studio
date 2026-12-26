"""Assemble approved keyframes into a silent, playable 2D animatic.

No AI video is simulated: missing generated clips get camera motion only.
"""
import json
import re
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from app.services.character_assets import atomic_bytes

FPS = 24
WIDTH, HEIGHT = 1024, 576
MAX_DURATION = 600
MAX_VIDEO_BYTES = 128 * 1024 * 1024


def shot_file(run_directory, shot_id, kind):
    if not re.fullmatch(r"shot_[0-9]{3,}", shot_id):
        raise ValueError("Invalid shot ID")
    if kind == "keyframe":
        return Path(run_directory) / "keyframes" / f"{shot_id}.png"
    if kind == "motion":
        return Path(run_directory) / "motion" / f"{shot_id}.mp4"
    raise ValueError("Unknown shot asset")


def validate_shots(storyboard):
    shots = storyboard["shots"]
    if not 1 <= len(shots) <= 120:
        raise ValueError("Preview supports 1–120 shots")
    seen = set()
    total = 0
    for shot in shots:
        shot_id = shot["shot_id"]
        if not re.fullmatch(r"shot_[0-9]{3,}", shot_id) or shot_id in seen:
            raise ValueError("Invalid or duplicate shot ID")
        seen.add(shot_id)
        duration = shot["duration_seconds"]
        if type(duration) is not int or not 1 <= duration <= 60:
            raise ValueError("Invalid shot duration")
        total += duration
    if total > MAX_DURATION:
        raise ValueError("Preview is limited to 10 minutes")
    return shots, total


def available():
    return bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def run_ffmpeg(arguments, timeout=180):
    if not available():
        raise RuntimeError("Install ffmpeg and ffprobe first (sudo pacman -S ffmpeg).")
    try:
        result = subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
                                 *map(str, arguments)], capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("FFmpeg rendering timed out") from exc
    if result.returncode:
        raise RuntimeError(f"FFmpeg failed: {result.stderr.strip()[-1200:]}")


def probe_video(path):
    if not available():
        raise RuntimeError("ffmpeg and ffprobe are required")
    try:
        result = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                             "stream=width,height,codec_name:format=duration", "-of", "json", str(path)],
                            capture_output=True, text=True, timeout=30)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("FFprobe timed out") from exc
    if result.returncode:
        raise ValueError("Invalid motion video")
    info = json.loads(result.stdout)
    try:
        stream = info["streams"][0]
        duration = float(info["format"]["duration"])
        if not (0 < duration <= MAX_DURATION and 0 < stream["width"] <= 4096 and 0 < stream["height"] <= 4096):
            raise ValueError("Invalid motion video size or duration")
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise ValueError("Invalid motion video metadata") from exc
    return {"duration_seconds": duration, "width": stream["width"], "height": stream["height"]}


def camera_filter(camera, frames):
    """Translate a conservative set of camera cues into fixed FFmpeg expressions."""
    text = camera.lower().replace("-", " ")
    progress = f"on/{max(1, frames-1)}"
    zoom, x, y, mode = "1", "(iw-iw/zoom)/2", "(ih-ih/zoom)/2", "hold"
    if any(cue in text for cue in ("pan left", "pans left", "leftward pan")):
        zoom, x, mode = "1.12", f"(iw-iw/zoom)*(1-{progress})", "pan_left"
    elif any(cue in text for cue in ("pan right", "pans right", "rightward pan")):
        zoom, x, mode = "1.12", f"(iw-iw/zoom)*({progress})", "pan_right"
    elif any(cue in text for cue in ("zoom in", "push in", "dolly in", "zooming in")):
        zoom, mode = f"1+0.16*({progress})", "push_in"
    elif any(cue in text for cue in ("zoom out", "pull out", "pull back", "dolly out")):
        zoom, mode = f"1.16-0.16*({progress})", "pull_out"
    filt = ("scale=2048:1152:force_original_aspect_ratio=decrease,"
            "pad=2048:1152:(ow-iw)/2:(oh-ih)/2:color=black,"
            f"zoompan=z='{zoom}':x='{x}':y='{y}':d={frames}:s={WIDTH}x{HEIGHT}:fps={FPS},setsar=1")
    return filt, mode


def render_shot(run_directory, shot, target, use_motion=True):
    """Render one exact-duration, silent 24-fps shot without altering source files."""
    duration = shot["duration_seconds"]
    frames = duration * FPS
    source = shot_file(run_directory, shot["shot_id"], "motion")
    if use_motion and source.is_file():
        metadata = probe_video(source)
        filt = (f"fps={FPS},scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=decrease,"
                f"pad={WIDTH}:{HEIGHT}:(ow-iw)/2:(oh-ih)/2,setsar=1,"
                f"tpad=stop_mode=clone:stop_duration={duration},trim=duration={duration},setpts=PTS-STARTPTS")
        mode = "generated_motion"
    else:
        source = shot_file(run_directory, shot["shot_id"], "keyframe")
        filt, mode = camera_filter(shot.get("camera_movement", ""), frames)
        metadata = None
    run_ffmpeg(["-i", source, "-an", "-vf", filt, "-frames:v", frames,
                 "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "fast", "-crf", 23,
                 "-threads", 2, target])
    return {"shot_id": shot["shot_id"], "mode": mode, "duration_seconds": duration,
            "source_duration": metadata["duration_seconds"] if metadata else None}


def render_preview(run_directory, storyboard, use_motion=True, *, output_directory=None):
    shots, total = validate_shots(storyboard)
    run_directory = Path(run_directory)
    if not available():
        raise RuntimeError("Install ffmpeg first (sudo pacman -S ffmpeg).")
    for shot in shots:
        if not shot_file(run_directory, shot["shot_id"], "keyframe").is_file():
            raise ValueError(f"Missing approved keyframe: {shot['shot_id']}")
    target = Path(output_directory) if output_directory is not None else run_directory / "animation"
    target.mkdir(parents=True, exist_ok=True)
    modes = []
    with TemporaryDirectory(dir=target) as temp:
        folder = Path(temp)
        for i, shot in enumerate(shots):
            path = folder / f"{i:04d}.mp4"
            modes.append(render_shot(run_directory, shot, path, use_motion))
        playlist = folder / "concat.txt"
        playlist.write_text("".join(f"file '{i:04d}.mp4'\n" for i in range(len(shots))))
        result = folder / "preview.mp4"
        run_ffmpeg(["-f", "concat", "-safe", 1, "-i", playlist, "-c", "copy", "-movflags", "+faststart", result])
        metadata = probe_video(result)
        if abs(metadata["duration_seconds"] - total) > 0.15:
            raise RuntimeError("Rendered timeline duration does not match the storyboard")
        result.replace(target / "preview.mp4")
        atomic_bytes(target / "preview.json", json.dumps({"duration_seconds": total, "shots": modes,
            "generated_shots": sum(m["mode"] == "generated_motion" for m in modes)}, indent=2).encode())
    return metadata


def status(run_directory, run_id, storyboard):
    run_directory = Path(run_directory)
    base = f"/api/production/{run_id}"
    result = {"ffmpeg_available": available(), "preview_url": None, "preview": None, "motion_urls": {}}
    for shot in storyboard.get("shots", []):
        shot_id = shot["shot_id"]
        if shot_file(run_directory, shot_id, "motion").is_file():
            result["motion_urls"][shot_id] = f"{base}/shots/{shot_id}/motion"
    target = run_directory / "animation"
    if (target / "preview.mp4").is_file() and (target / "preview.json").is_file():
        result["preview_url"] = f"{base}/animation/preview"
        result["preview"] = json.loads((target / "preview.json").read_text())
    return result
