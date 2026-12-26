"""Local speech casting, sample-accurate dialogue timeline, and mouth-cue export."""
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import wave
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from app.services import animation
from app.services.character_assets import atomic_bytes

RATE = 24000
PAD = RATE // 5  # 0.2 second before, between and after lines.
MAX_LINES = 240
MAX_LINE_SECONDS = 60
VOICES = {
    "af_heart": "Heart · US feminine",
    "af_bella": "Bella · US feminine",
    "af_nicole": "Nicole · US feminine",
    "af_sarah": "Sarah · US feminine",
    "am_michael": "Michael · US masculine",
    "am_fenrir": "Fenrir · US masculine",
    "am_puck": "Puck · US masculine",
    "am_onyx": "Onyx · US masculine",
    "bf_emma": "Emma · UK feminine",
    "bm_george": "George · UK masculine",
}


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":")).encode()).hexdigest()


def write_json(path, value):
    atomic_bytes(path, json.dumps(value, ensure_ascii=False, indent=2).encode())


def read_json(path, default=None):
    if not path.is_file():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def worker_config():
    result = {}
    for field, variable in (("python", "WEBTOON_VOICE_PYTHON"),
                            ("model", "WEBTOON_KOKORO_MODEL"),
                            ("voices", "WEBTOON_KOKORO_VOICES")):
        value = os.getenv(variable)
        if not value:
            raise ValueError(f"Set {variable} to its local path")
        path = Path(value).expanduser().absolute()
        if not path.is_file():
            raise ValueError(f"{variable} does not point to an installed file")
        if field == "python" and not os.access(path, os.X_OK):
            raise ValueError("WEBTOON_VOICE_PYTHON is not executable")
        result[field] = str(path)
    return result


def rhubarb_path():
    value = os.getenv("WEBTOON_RHUBARB") or shutil.which("rhubarb")
    if not value:
        raise ValueError("Install Rhubarb or set WEBTOON_RHUBARB to its executable")
    path = Path(value).expanduser().absolute()
    if not path.is_file() or not os.access(path, os.X_OK):
        raise ValueError("WEBTOON_RHUBARB is not an executable file")
    return str(path)


def tool_status():
    result = {}
    for key, check, message in (("voice", worker_config, "Kokoro-ONNX CPU files detected"),
                                ("mouth_cues", rhubarb_path, "Rhubarb executable detected")):
        try:
            check()
            result[key] = {"configured": True, "message": message}
        except (OSError, ValueError) as exc:
            result[key] = {"configured": False, "message": str(exc)}
    return result


def plan(storyboard):
    shots, _ = animation.validate_shots(storyboard)
    result = []
    total = 0
    for shot in shots:
        lines = []
        for index, line in enumerate(shot.get("dialogue", []), start=1):
            speaker = " ".join(line["speaker"].split())
            text = line["line"].strip()
            if not speaker or len(speaker) > 200 or not text or len(text) > 1000:
                raise ValueError("Dialogue requires a speaker and 1–1000 characters of text")
            total += 1
            if total > MAX_LINES:
                raise ValueError(f"Dialogue is limited to {MAX_LINES} lines per production")
            lines.append({"line_id": f"{shot['shot_id']}_line_{index:03d}",
                          "speaker": speaker, "text": text})
        result.append({"shot_id": shot["shot_id"], "duration_seconds": shot["duration_seconds"], "lines": lines})
    return result


def series_file(run_directory, series):
    if not series:
        return None
    return Path(run_directory).parent / "voice_casts" / digest(series.strip()) / "cast.json"


def speakers(shot_plan):
    return list(dict.fromkeys(line["speaker"] for shot in shot_plan for line in shot["lines"]))


def validate_assignment(item):
    voice, speed = item["voice"], item["speed"]
    if not isinstance(voice, str) or voice not in VOICES:
        raise ValueError("Choose an available Kokoro voice")
    if type(speed) not in (int, float) or not math.isfinite(speed) or not 0.75 <= speed <= 1.3:
        raise ValueError("Voice speed must be between 0.75 and 1.30")
    return {"speaker": item["speaker"], "voice": voice, "speed": float(speed)}


def casting(run_directory, series, shot_plan):
    root = Path(run_directory) / "dialogue"
    shared_path = series_file(run_directory, series)
    shared = read_json(shared_path, []) if shared_path else []
    local = read_json(root / "cast.json", [])
    saved = {item["speaker"]: validate_assignment(item) for item in [*shared, *local]}
    result = []
    voice_ids = list(VOICES)
    for speaker in speakers(shot_plan):
        default_index = int(digest([series, speaker])[:8], 16) % len(voice_ids)
        result.append(saved.get(speaker, {"speaker": speaker, "voice": voice_ids[default_index], "speed": 1.0}))
    return result


def save_cast(run_directory, series, shot_plan, assignments, remember_series=False):
    expected = set(speakers(shot_plan))
    entries = [validate_assignment(item) for item in assignments]
    if len(entries) != len(expected) or {item["speaker"] for item in entries} != expected:
        raise ValueError("Supply exactly one voice assignment for every storyboard speaker")
    # Keep a stable ordering, regardless of request order.
    indexed = {item["speaker"]: item for item in entries}
    entries = [indexed[speaker] for speaker in speakers(shot_plan)]
    write_json(Path(run_directory) / "dialogue" / "cast.json", entries)
    path = series_file(run_directory, series)
    if remember_series and path:
        previous = {item["speaker"]: validate_assignment(item) for item in read_json(path, [])}
        previous.update(indexed)
        write_json(path, list(previous.values()))
    return entries


def run_task(args, timeout, env=None):
    try:
        result = subprocess.run([str(arg) for arg in args], capture_output=True,
                                text=True, timeout=timeout, env=env)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("Local dialogue engine timed out") from exc
    if result.returncode:
        raise RuntimeError(f"Local dialogue engine failed: {(result.stderr or result.stdout)[-1800:]}")


def synthesize(config, lines, folder):
    """One model load per batch; output WAV per line. No shell execution."""
    job = folder / "job.json"
    entries = [{**line, "output": str((folder / f"{line['line_id']}.wav").absolute())}
               for line in lines]
    write_json(job, {"model": config["model"], "voices": config["voices"], "lines": entries})
    env = dict(os.environ, ONNX_PROVIDER="CPUExecutionProvider")
    run_task([config["python"], Path(__file__).with_name("voice_worker.py"), job.absolute()],
             timeout=1800, env=env)
    job.unlink(missing_ok=True)


def wav_samples(path):
    try:
        with wave.open(str(path), "rb") as stream:
            n = stream.getnframes()
            if (stream.getnchannels(), stream.getsampwidth(), stream.getframerate()) != (1, 2, RATE):
                raise ValueError("Expected mono 24 kHz PCM16 speech WAV")
            if not 0 < n <= MAX_LINE_SECONDS * RATE:
                raise ValueError("Generated speech line is empty or exceeds 60 seconds")
            audio = stream.readframes(n)
            if len(audio) != n * 2:
                raise ValueError("Generated speech file is incomplete")
            return audio, n
    except (wave.Error, EOFError) as exc:
        raise ValueError("Invalid generated speech WAV") from exc


def assemble(shot_plan, cast, folder):
    """Pad speech and extend, never truncate, a shot that is too short."""
    assignments = {item["speaker"]: item for item in cast}
    timeline = []
    shots = []
    global_sample = 0
    with wave.open(str(folder / "timeline.wav"), "wb") as output:
        output.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
        for shot in shot_plan:
            start = global_sample
            cursor = 0
            for line in shot["lines"]:
                audio, samples = wav_samples(folder / f"{line['line_id']}.wav")
                output.writeframesraw(b"\0" * (PAD * 2))
                cursor += PAD
                timeline.append({**line, **assignments[line["speaker"]], "shot_id": shot["shot_id"],
                                 "start_seconds": (start + cursor) / RATE,
                                 "shot_start_seconds": cursor / RATE,
                                 "duration_seconds": samples / RATE,
                                 "end_seconds": (start + cursor + samples) / RATE})
                output.writeframesraw(audio)
                cursor += samples
            needed = math.ceil((cursor + (PAD if shot["lines"] else 0)) / RATE)
            duration = max(shot["duration_seconds"], needed)
            if duration > 60 or start + duration * RATE > animation.MAX_DURATION * RATE:
                raise ValueError("Dialogue exceeds the 60-second shot or 10-minute production limit; split the dialogue")
            remaining = duration * RATE - cursor
            output.writeframesraw(b"\0" * (remaining * 2))
            global_sample += duration * RATE
            shots.append({"shot_id": shot["shot_id"], "original_seconds": shot["duration_seconds"],
                          "duration_seconds": duration, "start_seconds": start / RATE})
    return {"lines": timeline, "shots": shots, "duration_seconds": global_sample / RATE,
            "original_seconds": sum(shot["duration_seconds"] for shot in shot_plan),
            "extended_shots": sum(shot["duration_seconds"] > shot["original_seconds"] for shot in shots)}


def srt_timestamp(seconds):
    millis = round(seconds * 1000)
    whole, millis = divmod(millis, 1000)
    minutes, seconds = divmod(whole, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{millis:03d}"


def write_subtitles(folder, timeline):
    blocks = []
    for index, line in enumerate(timeline["lines"], start=1):
        # Plain SRT; remove empty lines which would prematurely end a cue.
        caption = " ".join(line["text"].split())
        blocks.append(f"{index}\n{srt_timestamp(line['start_seconds'])} --> {srt_timestamp(line['end_seconds'])}\n{line['speaker']}: {caption}\n")
    atomic_bytes(folder / "dialogue.srt", "\n".join(blocks).encode("utf-8"))


def fingerprint(shot_plan, cast):
    return digest({"plan": shot_plan, "cast": cast, "recipe": 1})


def revision_dir(run_directory, manifest):
    revision = manifest["revision"]
    if not re.fullmatch(r"[a-f0-9]{32}", revision):
        raise ValueError("Invalid dialogue revision")
    return Path(run_directory) / "dialogue" / revision


def active(run_directory, shot_plan, cast):
    manifest = read_json(Path(run_directory) / "dialogue" / "active.json")
    if not manifest or manifest.get("fingerprint") != fingerprint(shot_plan, cast):
        return None
    folder = revision_dir(run_directory, manifest)
    if not (folder / "timeline.wav").is_file() or not all(
            (folder / f"{line['line_id']}.wav").is_file() for line in manifest["lines"]):
        return None
    return manifest


def generate(run_directory, series, storyboard, regenerate=False):
    shot_plan = plan(storyboard)
    cast = casting(run_directory, series, shot_plan)
    if not cast:
        raise ValueError("There is no dialogue in this storyboard")
    config = worker_config()
    model_key = digest({field: [config[field], Path(config[field]).stat().st_size,
                                Path(config[field]).stat().st_mtime_ns] for field in ("model", "voices")})
    current = active(run_directory, shot_plan, cast)
    if current and not regenerate and current.get("model_key") == model_key:
        return current
    root = Path(run_directory) / "dialogue"
    root.mkdir(parents=True, exist_ok=True)
    assignment = {item["speaker"]: item for item in cast}
    jobs = [{**line, **assignment[line["speaker"]],
             "lang": "en-gb" if assignment[line["speaker"]]["voice"].startswith("b") else "en-us"}
            for shot in shot_plan for line in shot["lines"]]
    revision = uuid4().hex
    with TemporaryDirectory(dir=root) as temp:
        folder = Path(temp) / revision
        folder.mkdir()
        synthesize(config, jobs, folder)
        timeline = assemble(shot_plan, cast, folder)
        write_subtitles(folder, timeline)
        manifest = {"revision": revision, "fingerprint": fingerprint(shot_plan, cast),
                    "model_key": model_key, **timeline}
        folder.rename(root / revision)
        # Snapshot the exact cast so later series changes do not invalidate this take.
        save_cast(run_directory, series, shot_plan, cast)
        write_json(root / "active.json", manifest)
    return manifest


def require_active(run_directory, series, storyboard):
    shot_plan = plan(storyboard)
    manifest = active(run_directory, shot_plan, casting(run_directory, series, shot_plan))
    if manifest is None:
        raise ValueError("Generate dialogue for the current voice cast first")
    return manifest


def validate_cues(data, duration):
    """Validate Rhubarb's actual intervals without constructing fake phonemes."""
    if not isinstance(data, dict):
        raise ValueError("Rhubarb returned an invalid JSON object")
    raw = data.get("mouthCues")
    if not isinstance(raw, list) or not raw:
        raise ValueError("Rhubarb returned no mouth cues")
    result = []
    previous = 0.0
    for cue in raw:
        if not isinstance(cue, dict) or not {"start", "end", "value"}.issubset(cue):
            raise ValueError("Rhubarb returned an incomplete mouth cue")
        start, end, shape = cue["start"], cue["end"], cue["value"]
        if (type(start) not in (int, float) or type(end) not in (int, float)
                or not math.isfinite(start) or not math.isfinite(end)
                or abs(start - previous) > 0.021 or not 0 <= start < end <= duration + 0.021
                or not isinstance(shape, str) or shape not in "ABCDEFGHX" or len(shape) != 1):
            raise ValueError("Rhubarb returned invalid mouth cue timing")
        end = min(end, duration)
        if end <= start:
            raise ValueError("Mouth cue exceeds audio duration")
        result.append({"start": start, "end": end, "value": shape})
        previous = end
    # Rhubarb truncates timestamps to centiseconds.
    if abs(previous - duration) > 0.021:
        raise ValueError("Rhubarb cues do not cover the recording")
    return result


def generate_cues(run_directory, series, storyboard):
    manifest = require_active(run_directory, series, storyboard)
    binary = rhubarb_path()
    folder = revision_dir(run_directory, manifest)
    entries = []
    with TemporaryDirectory(dir=folder) as temp:
        temp = Path(temp)
        for line in manifest["lines"]:
            transcript = temp / "dialogue.txt"
            output = temp / "cue.json"
            output.unlink(missing_ok=True)
            transcript.write_text(line["text"], encoding="utf-8")
            run_task([binary, "-r", "pocketSphinx", "-f", "json", "-d", transcript,
                      "-o", output, folder / f"{line['line_id']}.wav"], timeout=120)
            cues = validate_cues(read_json(output, {}), line["duration_seconds"])
            entries.append({"line_id": line["line_id"], "shot_id": line["shot_id"],
                            "speaker": line["speaker"], "start_seconds": line["start_seconds"],
                            "shot_start_seconds": line["shot_start_seconds"],
                            "mouth_cues": [{**cue, "timeline_start": line["start_seconds"] + cue["start"],
                                            "timeline_end": line["start_seconds"] + cue["end"]}
                                           for cue in cues]})
    write_json(folder / "mouth-cues.json", {"revision": manifest["revision"], "engine": "rhubarb",
                                            "duration_seconds": manifest["duration_seconds"], "lines": entries})
    return manifest


def render_dubbed(run_directory, series, storyboard, use_motion=True):
    manifest = require_active(run_directory, series, storyboard)
    folder = revision_dir(run_directory, manifest)
    timings = {shot["shot_id"]: shot["duration_seconds"] for shot in manifest["shots"]}
    effective = {**storyboard, "shots": [{**shot, "duration_seconds": timings[shot["shot_id"]]}
                                          for shot in storyboard["shots"]]}
    with TemporaryDirectory(dir=folder) as temp:
        temp = Path(temp)
        animation.render_preview(run_directory, effective, use_motion, output_directory=temp)
        result = temp / "dubbed.mp4"
        animation.run_ffmpeg(["-i", temp / "preview.mp4", "-i", folder / "timeline.wav",
                              "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac",
                              "-b:a", "160k", "-movflags", "+faststart",
                              "-t", manifest["duration_seconds"], result])
        metadata = animation.probe_video(result)
        if abs(metadata["duration_seconds"] - manifest["duration_seconds"]) > 0.15:
            raise RuntimeError("Dubbed preview duration does not match speech timeline")
        result.replace(folder / "dubbed.mp4")
    return manifest


def status(run_directory, run_id, series, storyboard):
    shot_plan = plan(storyboard)
    cast = casting(run_directory, series, shot_plan)
    manifest = active(run_directory, shot_plan, cast)
    base = f"/api/production/{run_id}/dialogue"
    result = {**tool_status(), "ffmpeg_available": animation.available(), "cast": cast,
              "voices": [{"id": key, "label": label} for key, label in VOICES.items()],
              "line_count": sum(len(shot["lines"]) for shot in shot_plan),
              "timeline": None, "audio_url": None, "subtitles_url": None, "cues_url": None, "dubbed_url": None}
    if manifest:
        folder = revision_dir(run_directory, manifest)
        result["timeline"] = {key: manifest[key] for key in ("revision", "duration_seconds",
                              "original_seconds", "extended_shots", "shots", "lines")}
        for line in result["timeline"]["lines"]:
            line["audio_url"] = f"{base}/lines/{line['line_id']}"
        result["audio_url"] = f"{base}/audio"
        if (folder / "dialogue.srt").is_file():
            result["subtitles_url"] = f"{base}/subtitles"
        if (folder / "mouth-cues.json").is_file():
            result["cues_url"] = f"{base}/mouth-cues"
        if (folder / "dubbed.mp4").is_file():
            result["dubbed_url"] = f"{base}/dubbed"
    return result
