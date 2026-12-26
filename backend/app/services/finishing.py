"""Final episode export: shot-local animation, selected lip sync, enhancement and mix."""
import shutil
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from app.services import animation, dialogue, enhancement, final_audio, lip_sync, motion

DEFAULT_OPTIONS = {"use_motion": True, "generate_missing_motion": False, "include_dialogue": True, "generate_missing_dialogue": False,
                   "lip_sync": "off", "lip_shots": [], "interpolation": "off",
                   "upscale": "off", "resolution": "1080p", "voice_gain": 1.0, "tracks": []}


def now():
    return datetime.now(timezone.utc).isoformat()


def root_dir(root):
    return Path(root) / "finish"


def export_folder(root, revision):
    if len(revision) != 32 or any(c not in "0123456789abcdef" for c in revision):
        raise ValueError("Invalid export revision")
    return root_dir(root) / "exports" / revision


def active_dialogue(root, series, board):
    plan = dialogue.plan(board)
    return dialogue.active(root, plan, dialogue.casting(root, series, plan))


def validate_options(root, series, board, options):
    if not animation.available():
        raise ValueError("FFmpeg and ffprobe are required for final export")
    shots, _ = animation.validate_shots(board)
    for shot in shots:
        if not animation.shot_file(root, shot["shot_id"], "keyframe").is_file():
            raise ValueError(f"Missing approved keyframe for {shot['shot_id']}")
    if options.get("generate_missing_motion") and (not options["use_motion"] or not motion.status()["configured"]):
        raise ValueError("Configure a video workflow and enable generated motion before generating missing shots")
    if options["upscale"] == "realesrgan" and options["resolution"] != "1080p":
        raise ValueError("Real-ESRGAN requires 1080p export")
    if options["interpolation"] == "rife":
        enhancement.rife_config()
    if options["upscale"] == "realesrgan":
        enhancement.esrgan_config()
    selected = set(options["lip_shots"])
    if len(selected) != len(options["lip_shots"]):
        raise ValueError("Duplicate lip-sync shot selection")
    rows = lip_sync.placements(root, board, "")
    eligible = {row["shot_id"] for row in rows}
    if options["lip_sync"] != "off":
        if not options["include_dialogue"] or not selected or not selected.issubset(eligible):
            raise ValueError("Select dialogue and at least one speaking shot for lip sync")
        if options["lip_sync"] == "sprites":
            if any(row["rect"] is None for row in rows if row["shot_id"] in selected):
                raise ValueError("Every speaker in a selected sprite shot needs a mouth atlas")
            voice = active_dialogue(root, series, board)
            if not voice or not (dialogue.revision_dir(root, voice) / "mouth-cues.json").is_file():
                dialogue.rhubarb_path()
        elif options["lip_sync"] == "musetalk":
            lip_sync.musetalk_config()
            if any(sum(row["shot_id"] == shot_id for row in rows) != 1 for shot_id in selected):
                raise ValueError("MuseTalk is limited to user-selected, single-visible-speaker shots")
    elif selected:
        raise ValueError("Choose a lip-sync engine before selecting shots")
    if options["include_dialogue"] and eligible and active_dialogue(root, series, board) is None:
        if not options["generate_missing_dialogue"]:
            raise ValueError("Generate dialogue first or enable automatic dialogue generation")
        dialogue.worker_config()
    ids = {asset["id"] for asset in final_audio.assets(root)}
    if any(track["asset_id"] not in ids for track in options["tracks"]):
        raise ValueError("A selected soundtrack asset is missing")


def timings_for(board, voice):
    if voice:
        return voice["shots"]
    result = []
    start = 0
    for shot in animation.validate_shots(board)[0]:
        duration = shot["duration_seconds"]
        result.append({"shot_id": shot["shot_id"], "start_seconds": start,
                       "original_seconds": duration, "duration_seconds": duration})
        start += duration
    return result


def make_final(root, series, board, options, revision, progress=lambda *args: None):
    """Produce an atomic versioned export; existing media and exports are untouched."""
    validate_options(root, series, board, options)
    voice = None
    voice_folder = None
    lines = sum(len(shot["lines"]) for shot in dialogue.plan(board))
    if options["include_dialogue"] and lines:
        progress("Preparing dialogue", 0, len(board["shots"]))
        voice = active_dialogue(root, series, board)
        if voice is None:
            voice = dialogue.generate(root, series, board)
        voice_folder = dialogue.revision_dir(root, voice)
    timings = timings_for(board, voice)
    timing_map = {shot["shot_id"]: shot for shot in timings}
    duration = sum(shot["duration_seconds"] for shot in timings)
    if duration > animation.MAX_DURATION:
        raise ValueError("Final episode exceeds the ten-minute timeline limit")
    selected = set(options["lip_shots"])
    cues = None
    if options["lip_sync"] == "sprites":
        progress("Preparing mouth cues", 0, len(board["shots"]))
        path = voice_folder / "mouth-cues.json"
        if not path.is_file():
            dialogue.generate_cues(root, series, board)
        cues = dialogue.read_json(path)
        if cues.get("revision") != voice["revision"]:
            raise ValueError("Mouth cues do not match the active dialogue")
    destination = export_folder(root, revision)
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        raise ValueError("Export revision already exists")
    reports = []
    with TemporaryDirectory(dir=destination.parent) as temp:
        staging = Path(temp) / revision
        staging.mkdir()
        with TemporaryDirectory(dir=staging) as assembly:
            assembly = Path(assembly)
            for index, original in enumerate(board["shots"]):
                shot_id = original["shot_id"]
                timing = timing_map[shot_id]
                shot = {**original, "duration_seconds": timing["duration_seconds"]}
                progress(f"Rendering {shot_id}", index, len(board["shots"]))
                with TemporaryDirectory(dir=assembly) as work:
                    work = Path(work)
                    base = work / "base.mp4"
                    if options["lip_sync"] == "sprites" and shot_id in selected:
                        mode = lip_sync.render_sprites(root, board, shot, cues, base, work)
                    else:
                        mode = animation.render_shot(root, shot, base, options["use_motion"])
                        if options["lip_sync"] == "musetalk" and shot_id in selected:
                            progress(f"Lip-sync {shot_id} (MuseTalk)", index, len(board["shots"]))
                            audio = work / "speech.wav"
                            animation.run_ffmpeg(["-ss", timing["start_seconds"], "-i", voice_folder / "timeline.wav",
                                                   "-t", timing["duration_seconds"], "-ar", 24000, "-ac", 1,
                                                   "-c:a", "pcm_s16le", audio])
                            synced = work / "synced.mp4"
                            lip_sync.musetalk_render(base, audio, synced, timing["duration_seconds"])
                            base = synced
                            mode = {"mode": "musetalk", "original_mode": mode["mode"]}
                    if options["interpolation"] == "rife" or options["upscale"] == "realesrgan":
                        progress(f"Enhancing {shot_id}", index, len(board["shots"]))
                    target = assembly / f"{index:04d}.mp4"
                    enhancement.finish_shot(base, target, work, timing["duration_seconds"],
                                            options["interpolation"], options["upscale"], options["resolution"])
                    reports.append({**mode, **timing})
            progress("Assembling episode and mixing audio", len(board["shots"]), len(board["shots"]))
            playlist = assembly / "concat.txt"
            playlist.write_text("".join(f"file '{i:04d}.mp4'\n" for i in range(len(board["shots"]))))
            silent = assembly / "video.mp4"
            animation.run_ffmpeg(["-f", "concat", "-safe", 1, "-i", playlist,
                                   "-c", "copy", silent], timeout=600)
            mix = staging / "mix.wav"
            final_audio.mix(root, mix, duration, voice_folder / "timeline.wav" if voice else None,
                            options["tracks"], timings, options["voice_gain"])
            args = ["-i", silent, "-i", mix]
            mappings = ["-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k"]
            if voice and (voice_folder / "dialogue.srt").is_file():
                subs = staging / "dialogue.srt"
                shutil.copyfile(voice_folder / "dialogue.srt", subs)
                args += ["-i", subs]
                mappings += ["-map", "2:s:0", "-c:s", "mov_text", "-metadata:s:s:0", "language=eng"]
            target = staging / "episode.mp4"
            animation.run_ffmpeg([*args, *mappings, "-t", duration, "-movflags", "+faststart", target], timeout=900)
            video = animation.probe_video(target)
            audio = final_audio.audio_info(target)
            if abs(video["duration_seconds"] - duration) > 0.15 or abs(audio["duration_seconds"] - duration) > 0.15:
                raise RuntimeError("Final MP4 duration does not match the episode timeline")
        report = {"revision": revision, "created_at": now(), "duration_seconds": duration,
                  "width": video["width"], "height": video["height"],
                  "fps": 24 if options["interpolation"] == "off" else 48,
                  "dialogue_revision": voice["revision"] if voice else None,
                  "lip_synced_shots": sum(row["mode"] in ("rhubarb_sprites", "musetalk") for row in reports),
                  "speaking_shots": len({row["shot_id"] for row in lip_sync.speaker_rows(board)}),
                  "shots": reports, "options": options}
        dialogue.write_json(staging / "report.json", report)
        staging.rename(destination)
        dialogue.write_json(root_dir(root) / "latest.json", report)
    return report


def needs_gpu(options):
    return (options["lip_sync"] == "musetalk" or options["interpolation"] == "rife"
            or options["upscale"] == "realesrgan")


def status(root, series, run_id, board):
    voice = active_dialogue(root, series, board)
    latest = dialogue.read_json(root_dir(root) / "latest.json")
    base = f"/api/production/{run_id}/finish"
    result = {**enhancement.status(), "musetalk": lip_sync.musetalk_status(),
              "ffmpeg_available": animation.available(), "voice_tools": dialogue.tool_status(),
              "dialogue_ready": voice is not None,
              "cues_ready": bool(voice and (dialogue.revision_dir(root, voice) / "mouth-cues.json").is_file()),
              "dialogue_lines": sum(len(shot["lines"]) for shot in dialogue.plan(board)),
              "motion_engine": motion.status(),
              "motion_shots": sum(animation.shot_file(root, shot["shot_id"], "motion").is_file() for shot in board["shots"]),
              "shot_count": len(board["shots"]), "placements": lip_sync.placements(root, board, run_id),
              "audio": [{**item, "url": f"{base}/audio/{item['id']}"} for item in final_audio.assets(root)],
              "latest": None, "job": dialogue.read_json(root_dir(root) / "job.json")}
    if latest:
        path = export_folder(root, latest["revision"])
        if (path / "episode.mp4").is_file():
            result["latest"] = {**latest, "video_url": f"{base}/exports/{latest['revision']}/video",
                                "audio_url": f"{base}/exports/{latest['revision']}/audio",
                                "report_url": f"{base}/exports/{latest['revision']}/report",
                                "subtitles_url": (f"{base}/exports/{latest['revision']}/subtitles"
                                                  if (path / "dialogue.srt").is_file() else None)}
    return result
