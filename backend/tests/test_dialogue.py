import json
import os
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from app.services import animation, dialogue
from test_2d_pipeline import png, shot


def board():
    first = dict(shot(), dialogue=[{"speaker": "Mira", "line": "We should go."},
                                   {"speaker": "Ren", "line": "Not yet."}])
    second = dict(shot(2), duration_seconds=2, dialogue=[])
    return {"shots": [first, second], "total_shots": 2, "total_duration": 3}


def write_test_wav(path, seconds=1.3):
    # A simple PCM test fixture, not simulated model speech or production audio.
    with wave.open(str(path), "wb") as stream:
        stream.setparams((1, 2, dialogue.RATE, 0, "NONE", "not compressed"))
        stream.writeframes(b"\x10\x00" * round(seconds * dialogue.RATE))


def mock_synthesis(config, jobs, folder):
    for entry in jobs:
        assert entry["lang"] in ("en-us", "en-gb")
        write_test_wav(folder / f"{entry['line_id']}.wav")


def voice_env(root):
    model, voices = root / "model.onnx", root / "voices.bin"
    model.write_bytes(b"test model")
    voices.write_bytes(b"test voices")
    return {"WEBTOON_VOICE_PYTHON": sys.executable, "WEBTOON_KOKORO_MODEL": str(model),
            "WEBTOON_KOKORO_VOICES": str(voices), "WEBTOON_RHUBARB": sys.executable}


class DialogueTests(unittest.TestCase):
    def test_series_cast_and_validation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            plan = dialogue.plan(board())
            defaults = dialogue.casting(root / "one", "North", plan)
            self.assertEqual(len(defaults), 2)
            self.assertEqual(defaults, dialogue.casting(root / "two", "North", plan))
            custom = [dict(defaults[0], voice="af_heart", speed=0.9),
                      dict(defaults[1], voice="am_michael", speed=1.1)]
            dialogue.save_cast(root / "one", "North", plan, custom, remember_series=True)
            self.assertEqual(dialogue.casting(root / "two", "North", plan), custom)
            dialogue.save_cast(root / "three", "North", plan, defaults, remember_series=False)
            self.assertEqual(dialogue.casting(root / "three", "North", plan), defaults)
            self.assertEqual(dialogue.casting(root / "two", "North", plan), custom)
            with self.assertRaises(ValueError):
                dialogue.save_cast(root / "one", "North", plan, [custom[0]])
            with self.assertRaises(ValueError):
                dialogue.save_cast(root / "one", "North", plan,
                                   [dict(custom[0], voice="../unknown"), custom[1]])
            with self.assertRaises(ValueError):
                dialogue.save_cast(root / "one", "North", plan,
                                   [dict(custom[0], speed=float("nan")), custom[1]])
            invalid = board()
            invalid["shots"][0]["dialogue"][0]["line"] = ""
            with self.assertRaises(ValueError):
                dialogue.plan(invalid)

    def test_voice_batch_timing_reuse_and_stale_cast(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            run = root / "run"
            with patch.dict(os.environ, voice_env(root), clear=True), \
                 patch.object(dialogue, "synthesize", side_effect=mock_synthesis) as synth:
                first = dialogue.generate(run, "North", board())
                self.assertEqual(synth.call_count, 1)
                self.assertEqual(first["original_seconds"], 3)
                self.assertEqual(first["duration_seconds"], 6)
                self.assertEqual(first["extended_shots"], 1)
                self.assertEqual(first["shots"][0]["duration_seconds"], 4)
                self.assertEqual(first["shots"][1]["start_seconds"], 4)
                self.assertAlmostEqual(first["lines"][0]["start_seconds"], 0.2)
                self.assertAlmostEqual(first["lines"][0]["end_seconds"], 1.5)
                self.assertAlmostEqual(first["lines"][1]["start_seconds"], 1.7)
                self.assertAlmostEqual(first["lines"][1]["end_seconds"], 3.0)
                folder = dialogue.revision_dir(run, first)
                with wave.open(str(folder / "timeline.wav"), "rb") as stream:
                    self.assertEqual(stream.getnframes(), 6 * dialogue.RATE)
                    self.assertEqual(stream.readframes(dialogue.PAD), b"\0" * dialogue.PAD * 2)
                    self.assertEqual(stream.readframes(1), b"\x10\x00")
                    stream.setpos(4 * dialogue.RATE)
                    self.assertEqual(stream.readframes(2 * dialogue.RATE), b"\0" * 4 * dialogue.RATE)
                self.assertEqual(dialogue.generate(run, "North", board())["revision"], first["revision"])
                self.assertEqual(synth.call_count, 1)
                second = dialogue.generate(run, "North", board(), regenerate=True)
                self.assertNotEqual(first["revision"], second["revision"])
                self.assertTrue(folder.is_dir())
                status = dialogue.status(run, "run", "North", board())
                self.assertTrue(status["audio_url"])
                self.assertEqual(status["line_count"], 2)
                self.assertIsNotNone(status["subtitles_url"])
                srt = (dialogue.revision_dir(run, second) / "dialogue.srt").read_text()
                self.assertIn("00:00:00,200 --> 00:00:01,500", srt)
                self.assertEqual(status["timeline"]["lines"][0]["audio_url"],
                                 "/api/production/run/dialogue/lines/shot_001_line_001")
                cast = status["cast"]
                cast[0]["speed"] = 0.85
                dialogue.save_cast(run, "North", dialogue.plan(board()), cast)
                self.assertIsNone(dialogue.status(run, "run", "North", board())["timeline"])

    def test_failed_generation_preserves_previous_take(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            run = root / "run"
            with patch.dict(os.environ, voice_env(root), clear=True):
                with patch.object(dialogue, "synthesize", side_effect=mock_synthesis):
                    first = dialogue.generate(run, "North", board())
                with patch.object(dialogue, "synthesize", side_effect=RuntimeError("voice engine failed")):
                    with self.assertRaises(RuntimeError):
                        dialogue.generate(run, "North", board(), regenerate=True)
                self.assertEqual(dialogue.require_active(run, "North", board())["revision"], first["revision"])

    def test_cues_offsets_and_validation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            run = root / "run"
            with patch.dict(os.environ, voice_env(root), clear=True), \
                 patch.object(dialogue, "synthesize", side_effect=mock_synthesis):
                manifest = dialogue.generate(run, "North", board())
                def fake_rhubarb(args, timeout, env=None):
                    self.assertIn("pocketSphinx", args)
                    self.assertTrue(Path(args[args.index("-d") + 1]).read_text())
                    out = Path(args[args.index("-o") + 1])
                    out.write_text(json.dumps({"mouthCues": [
                        {"start": 0.0, "end": 0.5, "value": "B"},
                        {"start": 0.5, "end": 1.3, "value": "X"},
                    ]}))
                with patch.object(dialogue, "run_task", side_effect=fake_rhubarb) as task:
                    dialogue.generate_cues(run, "North", board())
                    self.assertEqual(task.call_count, 2)
                cues = dialogue.read_json(dialogue.revision_dir(run, manifest) / "mouth-cues.json")
                self.assertEqual(cues["engine"], "rhubarb")
                self.assertAlmostEqual(cues["lines"][1]["mouth_cues"][0]["timeline_start"], 1.7)
                self.assertAlmostEqual(cues["lines"][1]["mouth_cues"][-1]["timeline_end"], 3.0)
                self.assertIsNotNone(dialogue.status(run, "run", "North", board())["cues_url"])
                for bad in ([{"start": 0, "end": 20, "value": "B"}],
                            [{"start": 0, "end": 1.3, "value": "Q"}],
                            [{"start": 0, "end": 0.2, "value": "X"}]):
                    with self.assertRaises(ValueError):
                        dialogue.validate_cues({"mouthCues": bad}, 1.3)

    def test_missing_tools_and_invalid_wav(self):
        with patch.dict(os.environ, {}, clear=True), patch("app.services.dialogue.shutil.which", return_value=None):
            status = dialogue.tool_status()
            self.assertFalse(status["voice"]["configured"])
            self.assertFalse(status["mouth_cues"]["configured"])
        with tempfile.TemporaryDirectory() as directory:
            file = Path(directory) / "bad.wav"
            file.write_bytes(b"not audio")
            with self.assertRaises(ValueError):
                dialogue.wav_samples(file)

    @unittest.skipUnless(animation.available(), "FFmpeg unavailable")
    def test_real_dubbed_mp4_preserves_silent_preview(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            run = root / "run"
            for index in (1, 2):
                path = animation.shot_file(run, f"shot_{index:03d}", "keyframe")
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(png())
            animation.render_preview(run, board(), False)
            silent = run / "animation" / "preview.mp4"
            original = silent.read_bytes()
            with patch.dict(os.environ, voice_env(root), clear=True), \
                 patch.object(dialogue, "synthesize", side_effect=mock_synthesis):
                manifest = dialogue.generate(run, "North", board())
                dialogue.render_dubbed(run, "North", board(), False)
                result = dialogue.revision_dir(run, manifest) / "dubbed.mp4"
                self.assertTrue(result.is_file())
                self.assertAlmostEqual(animation.probe_video(result)["duration_seconds"], 6, places=1)
                output = subprocess.check_output(["ffprobe", "-v", "error", "-show_entries",
                                                   "stream=codec_type", "-of", "json", str(result)])
                self.assertEqual({s["codec_type"] for s in json.loads(output)["streams"]}, {"audio", "video"})
                self.assertEqual(silent.read_bytes(), original)
                self.assertIsNotNone(dialogue.status(run, "run", "North", board())["dubbed_url"])
