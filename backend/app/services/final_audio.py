"""Local media import and dialogue/SFX/music mixing; no music is fetched or generated."""
import json
import re
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from app.services import animation, dialogue

MAX_UPLOAD = 64 * 1024 * 1024
ALLOWED_SUFFIXES = {".wav", ".mp3", ".flac", ".ogg", ".m4a", ".aac", ".opus"}


def folder(root):
    return Path(root) / "finish" / "audio"


def asset_path(root, asset_id):
    if not re.fullmatch(r"[a-f0-9]{32}", asset_id):
        raise ValueError("Invalid audio asset ID")
    return folder(root) / f"{asset_id}.wav"


def audio_info(path):
    try:
        result = subprocess.run(["ffprobe", "-v", "error", "-protocol_whitelist", "file,pipe",
                             "-select_streams", "a:0", "-show_entries",
                             "stream=codec_name,sample_rate,channels:format=duration", "-of", "json", str(path)],
                            capture_output=True, text=True, timeout=30)
    except subprocess.TimeoutExpired as exc:
        raise ValueError("Audio inspection timed out") from exc
    if result.returncode:
        raise ValueError("Invalid or unsupported audio file")
    try:
        info = json.loads(result.stdout)
        duration = float(info["format"]["duration"])
        stream = info["streams"][0]
        if not 0 < duration <= animation.MAX_DURATION + 1 or not stream.get("codec_name"):
            raise ValueError("Audio must be between zero and ten minutes")
        return {"duration_seconds": duration, "codec": stream["codec_name"],
                "sample_rate": int(stream["sample_rate"]), "channels": int(stream["channels"])}
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise ValueError("Invalid audio metadata or file too long") from exc


def assets(root):
    result = []
    for path in sorted(folder(root).glob("*.json")):
        item = dialogue.read_json(path)
        if asset_path(root, item["id"]).is_file():
            result.append(item)
    return result


def add_asset(root, filename, data, kind):
    if kind not in ("music", "sfx"):
        raise ValueError("Choose background music or sound effect")
    suffix = Path(filename).suffix.lower()
    if suffix not in ALLOWED_SUFFIXES or not 0 < len(data) <= MAX_UPLOAD:
        raise ValueError("Upload WAV, MP3, FLAC, OGG, M4A, AAC or OPUS up to 64 MiB")
    if len(assets(root)) >= 20:
        raise ValueError("At most 20 soundtrack assets per production")
    target = folder(root)
    target.mkdir(parents=True, exist_ok=True)
    asset_id = uuid4().hex
    with TemporaryDirectory(dir=target) as temp:
        source = Path(temp) / ("input" + suffix)
        source.write_bytes(data)
        info = audio_info(source)
        limit = animation.MAX_DURATION if kind == "music" else 60
        if info["duration_seconds"] > limit:
            raise ValueError(f"{kind} is limited to {limit} seconds")
        converted = Path(temp) / "audio.wav"
        animation.run_ffmpeg(["-protocol_whitelist", "file,pipe", "-i", source, "-map", "0:a:0",
                               "-vn", "-t", limit, "-ar", 48000, "-ac", 2, "-c:a", "pcm_s16le", converted], timeout=120)
        metadata = audio_info(converted)
        converted.replace(asset_path(root, asset_id))
        item = {"id": asset_id, "name": Path(filename).name[:160], "kind": kind,
                "duration_seconds": metadata["duration_seconds"]}
        dialogue.write_json(target / f"{asset_id}.json", item)
    return item


def delete_asset(root, asset_id):
    path = asset_path(root, asset_id)
    if not path.is_file():
        raise ValueError("Unknown audio asset")
    path.with_suffix(".json").unlink(missing_ok=True)
    path.unlink(missing_ok=True)


def mix(root, target, duration, voice_path, tracks, shot_timings, voice_gain=1.0):
    """Mix provided local tracks against the effective (possibly retimed) timeline."""
    by_id = {asset["id"]: asset for asset in assets(root)}
    starts = {shot["shot_id"]: shot["start_seconds"] for shot in shot_timings}
    inputs = []
    chains = []
    labels = []
    index = 0
    if voice_path is not None:
        inputs += ["-i", voice_path]
        chains.append(f"[{index}:a:0]aresample=48000,aformat=channel_layouts=stereo,"
                      f"volume={voice_gain},apad,atrim=duration={duration}[a{index}]")
        labels.append(f"[a{index}]")
        index += 1
    seen = set()
    for track in tracks:
        asset = by_id.get(track["asset_id"])
        if not asset or track["asset_id"] in seen:
            raise ValueError("Missing or duplicate soundtrack asset")
        seen.add(track["asset_id"])
        shot_id = track.get("shot_id")
        if shot_id and shot_id not in starts:
            raise ValueError("Sound effect refers to an unknown shot")
        start = track["start_seconds"] + (starts[shot_id] if shot_id else 0)
        if not 0 <= start < duration:
            raise ValueError(f"Audio start is outside the final timeline: {asset['name']}")
        loop = bool(track.get("loop"))
        if loop and asset["kind"] != "music":
            raise ValueError("Only background music may loop")
        if loop:
            inputs += ["-stream_loop", "-1"]
        inputs += ["-i", asset_path(root, asset["id"])]
        # Delay uses integer milliseconds; voice timing remains sample-accurate.
        chains.append(f"[{index}:a:0]aresample=48000,aformat=channel_layouts=stereo,"
                      f"volume={track['gain']},atrim=duration={duration-start},"
                      f"adelay={round(start*1000)}:all=1,apad,atrim=duration={duration}[a{index}]")
        labels.append(f"[a{index}]")
        index += 1
    if not labels:
        animation.run_ffmpeg(["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
                               "-t", duration, "-c:a", "pcm_s16le", target])
    else:
        graph = ";".join([*chains, "".join(labels) +
                          f"amix=inputs={len(labels)}:duration=longest:normalize=0,"
                          f"alimiter=limit=0.95:level=false:latency=true,atrim=duration={duration}[mix]"])
        animation.run_ffmpeg([*inputs, "-filter_complex", graph, "-map", "[mix]",
                               "-t", duration, "-ar", 48000, "-ac", 2, "-c:a", "pcm_s16le", target], timeout=300)
    info = audio_info(target)
    if abs(info["duration_seconds"] - duration) > 0.05:
        raise RuntimeError("Audio mix does not match final timeline duration")
    return info
