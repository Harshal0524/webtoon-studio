import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from PIL import Image, ImageDraw

from app.services import animation, dialogue, enhancement, final_audio, finishing, lip_sync
from test_2d_pipeline import png, shot
from test_dialogue import board, mock_synthesis, voice_env, write_test_wav


def atlas():
    image = Image.new("RGBA", (90, 90))
    draw = ImageDraw.Draw(image)
    for index, shape in enumerate(lip_sync.SHAPES):
        x, y = index % 3 * 30, index // 3 * 30
        color = (0, 0, 255, 255) if shape == "B" else (0, 255, 0, 255)
        draw.rectangle((x, y, x + 29, y + 29), fill=color)
    data = BytesIO()
    image.save(data, format="PNG")
    return data.getvalue()


def keyframes(root, storyboard):
    for shot_ in storyboard["shots"]:
        path = animation.shot_file(root, shot_["shot_id"], "keyframe")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(png("red"))


def simulate_rhubarb(args, timeout, env=None):
    path = Path(args[args.index("-o") + 1])
    path.write_text(json.dumps({"mouthCues": [
        {"start": 0, "end": 0.6, "value": "B"}, {"start": 0.6, "end": 1.3, "value": "X"}]}))


def options(**updates):
    return {**finishing.DEFAULT_OPTIONS, **updates}


class FinishingValidationTests(unittest.TestCase):
    def test_atlas_and_placement_validation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            rows = lip_sync.speaker_rows(board())
            self.assertEqual(len(rows), 2)
            with self.assertRaises(ValueError):
                lip_sync.save_placement(root, board(), rows[0]["id"], {"x": 0.99, "y": 0.2, "width": 0.2, "height": 0.2}, atlas())
            with self.assertRaises(ValueError):
                lip_sync.atlas_image(png())
            with self.assertRaises(ValueError):
                lip_sync.placement(root, board(), "../../escape")
            rect = {"x": 0.3, "y": 0.4, "width": 0.1, "height": 0.1}
            lip_sync.save_placement(root, board(), rows[0]["id"], rect, atlas())
            self.assertEqual(lip_sync.placements(root, board(), "run")[0]["rect"], rect)
            tiles = lip_sync.mouth_tiles(atlas(), rect)
            self.assertEqual(tiles["B"].getpixel((0, 0)), (0, 0, 255, 255))
            self.assertEqual(tiles["X"].getpixel((0, 0)), (0, 255, 0, 255))
            lip_sync.delete_placement(root, board(), rows[0]["id"])
            self.assertIsNone(lip_sync.placements(root, board(), "run")[0]["rect"])

    def test_missing_engines_and_path_limits(self):
        with patch.dict(os.environ, {}, clear=True), patch("app.services.enhancement.shutil.which", return_value=None):
            self.assertFalse(enhancement.status()["rife"]["configured"])
            self.assertFalse(lip_sync.musetalk_status()["configured"])
        with self.assertRaises(ValueError):
            final_audio.asset_path(Path("/tmp"), "../escape")
        with self.assertRaises(ValueError):
            finishing.export_folder(Path("/tmp"), "../escape")


@unittest.skipUnless(animation.available(), "FFmpeg unavailable")
class RealFinishingTests(unittest.TestCase):
    def test_full_dubbed_sprite_export_soundtrack_and_subtitles(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            run = root / "run"
            storyboard = board()
            keyframes(run, storyboard)
            with patch.dict(os.environ, voice_env(root), clear=True), \
                 patch.object(dialogue, "synthesize", side_effect=mock_synthesis):
                voice = dialogue.generate(run, "North", storyboard)
                with patch.object(dialogue, "run_task", side_effect=simulate_rhubarb):
                    dialogue.generate_cues(run, "North", storyboard)
            # Test data only: PCM fixture used to exercise local import/mixing.
            sound = root / "test.wav"
            write_test_wav(sound, 0.5)
            sfx = final_audio.add_asset(run, "effect.wav", sound.read_bytes(), "sfx")
            music = final_audio.add_asset(run, "bed.wav", sound.read_bytes(), "music")
            for row, rect in zip(lip_sync.speaker_rows(storyboard),
                                 [{"x": 0.3, "y": 0.4, "width": 0.12, "height": 0.12},
                                  {"x": 0.6, "y": 0.4, "width": 0.12, "height": 0.12}]):
                lip_sync.save_placement(run, storyboard, row["id"], rect, atlas())
            revision = uuid4().hex
            updates = []
            config = options(resolution="preview", use_motion=False, lip_sync="sprites", lip_shots=["shot_001"],
                             interpolation="duplicate", tracks=[
                                 {"asset_id": sfx["id"], "shot_id": "shot_002", "start_seconds": 0.2, "gain": 0.5, "loop": False},
                                 {"asset_id": music["id"], "shot_id": None, "start_seconds": 0, "gain": 0.1, "loop": True}])
            report = finishing.make_final(run, "North", storyboard, config, revision,
                                          lambda *args: updates.append(args))
            self.assertEqual(report["duration_seconds"], 6)
            self.assertEqual(report["fps"], 48)
            self.assertEqual(report["lip_synced_shots"], 1)
            self.assertEqual(report["dialogue_revision"], voice["revision"])
            self.assertEqual(report["shots"][0]["mode"], "rhubarb_sprites")
            self.assertEqual(report["shots"][1]["start_seconds"], 4)
            path = finishing.export_folder(run, revision)
            self.assertTrue((path / "dialogue.srt").is_file())
            self.assertAlmostEqual(final_audio.audio_info(path / "mix.wav")["duration_seconds"], 6, places=2)
            info = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries",
                           "stream=codec_type,r_frame_rate", "-of", "json", str(path / "episode.mp4")]))
            self.assertEqual({s["codec_type"] for s in info["streams"]}, {"video", "audio", "subtitle"})
            self.assertEqual(next(s["r_frame_rate"] for s in info["streams"] if s["codec_type"] == "video"), "48/1")
            # Decode two genuine frames from the final MP4 to verify pixel change.
            colors = []
            for stamp in ("0.05", "0.40"):
                frame = subprocess.check_output(["ffmpeg", "-v", "error", "-ss", stamp, "-i",
                     str(path / "episode.mp4"), "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "-threads", "1", "-"])
                with Image.open(BytesIO(frame)) as image:
                    colors.append(image.getpixel((350, 255)))
            self.assertGreater(colors[0][1], colors[0][2])
            self.assertGreater(colors[1][2], colors[1][1])
            self.assertTrue(updates)
            self.assertEqual(finishing.status(run, "North", "run", storyboard)["latest"]["revision"], revision)
            with self.assertRaises(ValueError):
                finishing.make_final(run, "North", storyboard, {**config, "lip_shots": ["shot_002"]}, uuid4().hex)
            self.assertEqual(finishing.status(run, "North", "run", storyboard)["latest"]["revision"], revision)

    def test_export_without_any_optional_model(self):
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory)
            storyboard = {"shots": [shot()], "total_duration": 1}
            keyframes(run, storyboard)
            revision = uuid4().hex
            report = finishing.make_final(run, "", storyboard, options(resolution="preview", include_dialogue=False), revision)
            path = finishing.export_folder(run, revision)
            self.assertEqual(report["duration_seconds"], 1)
            self.assertEqual(report["lip_synced_shots"], 0)
            self.assertEqual(final_audio.audio_info(path / "episode.mp4")["channels"], 2)
            self.assertIsNone(finishing.status(run, "", "run", storyboard)["latest"]["subtitles_url"])

    def test_rife_realesrgan_adapter_and_exact_frames(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            storyboard = {"shots": [shot()]}
            keyframes(root, storyboard)
            source = root / "source.mp4"
            animation.render_shot(root, shot(), source, False)
            work = root / "work"
            work.mkdir()
            calls = []
            def fake_execute(args, cwd, timeout=1800):
                calls.append(args[0].name)
                incoming = Path(args[args.index("-i") + 1])
                outgoing = Path(args[args.index("-o") + 1])
                frames = sorted(incoming.glob("*.png"))
                if args[0].name == "rife":
                    self.assertEqual(args[args.index("-n") + 1], 48)
                    for i in range(48):
                        os.link(frames[i // 2], outgoing / f"{i:08d}.png")
                else:
                    self.assertEqual(args[args.index("-n") + 1], "realesr-animevideov3")
                    self.assertEqual(args[args.index("-s") + 1], "2")
                    # Test adapter only: make correctly sized images without model inference.
                    with Image.open(frames[0]) as frame:
                        frame.resize((2048, 1152)).save(outgoing / frames[0].name)
                    for frame in frames[1:]:
                        os.link(outgoing / frames[0].name, outgoing / frame.name)
            with patch.object(enhancement, "rife_config", return_value=(root / "rife", root)), \
                 patch.object(enhancement, "esrgan_config", return_value=(root / "esrgan", root)), \
                 patch.object(enhancement, "execute", side_effect=fake_execute):
                result = enhancement.finish_shot(source, root / "enhanced.mp4", work, 1, "rife", "realesrgan", "1080p")
            self.assertEqual(calls, ["rife", "esrgan"])
            self.assertEqual((result["width"], result["height"]), (1920, 1080))
            self.assertAlmostEqual(result["duration_seconds"], 1, places=1)

    def test_musetalk_command_and_missing_output(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            keyframes(root, {"shots": [shot()]})
            source = root / "source.mp4"
            animation.render_shot(root, shot(), source, False)
            audio = root / "audio.wav"
            write_test_wav(audio, 1)
            real_run = subprocess.run
            calls = []
            def execute(args, **kwargs):
                if args[0] == sys.executable:
                    calls.append(args)
                    config = json.loads(Path(args[args.index("--inference_config") + 1]).read_text())
                    output = Path(args[args.index("--result_dir") + 1]) / "v15"
                    output.mkdir(parents=True)
                    shutil.copyfile(config["task"]["video_path"], output / "synced.mp4")
                    return subprocess.CompletedProcess(args, 0, "", "")
                return real_run(args, **kwargs)
            with patch.object(lip_sync, "musetalk_config", return_value=(root, Path(sys.executable))), \
                 patch.object(lip_sync.subprocess, "run", side_effect=execute):
                lip_sync.musetalk_render(source, audio, root / "sync.mp4", 1)
            self.assertIn("--use_float16", calls[0])
            self.assertAlmostEqual(animation.probe_video(root / "sync.mp4")["duration_seconds"], 1, places=1)
