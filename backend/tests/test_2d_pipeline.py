import copy
import json
import tempfile
import unittest
from contextlib import asynccontextmanager
from io import BytesIO
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
from PIL import Image

from app.agents.art import ArtAgent
from app.agents.keyframe import KeyframeAgent
from app.services import animation, motion
from app.services.character_assets import (VIEWS, character_path, design_id, publish_approved,
                                           apply_design_choices, design_options)
from app.services.comfyui import build_workflow


def png(color="red"):
    buffer = BytesIO()
    Image.new("RGB", (128, 128), color).save(buffer, format="PNG")
    return buffer.getvalue()


@asynccontextmanager
async def mock_image_session(generator):
    yield generator


BIBLE = {"characters": [{"character_id": "char_001", "name": "Mira", "aliases": [],
    "hair": "black", "eyes": "green", "body_type": "slender", "clothing": "red jacket",
    "distinguishing_features": ["round glasses"], "visual_description": "Black bob haircut and red jacket",
    "source_panels": [1], "uncertainties": []}]}


def shot(number=1, panel=1, camera="pan right"):
    return {"shot_id": f"shot_{number:03d}", "shot_type": "wide", "character_ids": ["char_001"],
            "duration_seconds": 1, "source_panels": [panel], "keyframe_prompt": "Mira walks through a hall",
            "action": "Walk", "motion_prompt": "A slow walk", "camera_movement": camera, "reference_images": []}


def workflow_config():
    # Mock API-format graph. This is NOT an installable ComfyUI workflow.
    return {"workflow": {"1": {"class_type": "FakeLoad", "inputs": {"image": "__WEBTOON_IMAGE__"}},
        "2": {"class_type": "FakeVideo", "inputs": {"image": ["1", 0], "prompt": "__WEBTOON_MOTION__",
            "seed": "__WEBTOON_SEED__", "frames": "__WEBTOON_FRAMES__", "fps": "__WEBTOON_FPS__"}}},
        "output_node": "2", "output_key": "gifs", "fps": 16, "frame_stride": 4, "max_frames": 81,
        "timeout_seconds": 60}


class ReferencesTests(unittest.IsolatedAsyncioTestCase):
    async def test_approved_reference_reuse_and_design_change(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            library = root / "library"
            generate = AsyncMock(return_value=png())
            with patch("app.agents.art.image_generation_session", side_effect=lambda: mock_image_session(generate)) as session:
                result = await ArtAgent().run(BIBLE, "run1", root / "run1", "North", library)
                character = result["characters"][0]
                self.assertEqual(generate.await_count, 3)
                self.assertEqual(session.call_count, 1)
                self.assertIsNone(generate.await_args_list[0].kwargs["reference_image"])
                self.assertTrue(generate.await_args_list[1].kwargs["reference_image"])
                self.assertEqual(len({c.kwargs["seed"] for c in generate.await_args_list}), 3)
                self.assertEqual([ref["view"] for ref in character["references"]], list(VIEWS))
                self.assertFalse(library.exists(), "Unapproved art was published to the library")
                # Same run can resume without more image generation.
                await ArtAgent().run(BIBLE, "run1", root / "run1", "North", library)
                self.assertEqual(generate.await_count, 3)
                publish_approved(library, "North", "run1", root / "run1", result)
                rerun = copy.deepcopy(BIBLE)
                rerun["characters"][0]["character_id"] = "char_004"
                result2 = await ArtAgent().run(rerun, "run2", root / "run2", "North", library)
                self.assertTrue(result2["characters"][0]["art_reused"])
                self.assertEqual(session.call_count, 1)
                self.assertEqual(generate.await_count, 3)
                self.assertTrue(character_path(root / "run2" / "characters", "char_004", "expressions").is_file())
                rerun["characters"][0]["clothing"] = "blue jacket"
                await ArtAgent().run(rerun, "run3", root / "run3", "North", library)
                self.assertEqual(generate.await_count, 6)
                await ArtAgent().run(BIBLE, "run4", root / "run4", "South", library)
                self.assertEqual(generate.await_count, 9)
                self.assertNotEqual(design_id("North", BIBLE["characters"][0]), design_id("South", BIBLE["characters"][0]))
                # A reviewer can intentionally override a newly paraphrased profile.
                options = design_options(library, "North", "Mira")
                self.assertEqual(len(options), 1)
                chosen = apply_design_choices(library, "North", rerun, {"char_004": options[0]["design_id"]})
                self.assertEqual(chosen["characters"][0]["clothing"], "red jacket")
                result3 = await ArtAgent().run(chosen, "run5", root / "run5", "North", library)
                self.assertTrue(result3["characters"][0]["art_reused"])
                self.assertEqual(generate.await_count, 9)
                with self.assertRaises(ValueError):
                    apply_design_choices(library, "South", BIBLE, {"char_001": options[0]["design_id"]})
                # An approved manual correction becomes a new library revision.
                original_revision = options[0]["revision"]
                character_path(root / "run5" / "characters", "char_004", "front").write_bytes(png("green"))
                publish_approved(library, "North", "run5", root / "run5", result3)
                latest = design_options(library, "North", "Mira")[0]
                self.assertNotEqual(latest["revision"], original_revision)
                self.assertTrue((library / latest["design_id"] / original_revision / "front.png").is_file())
                await ArtAgent().run(BIBLE, "run6", root / "run6", "North", library)
                self.assertEqual(character_path(root / "run6" / "characters", "char_001", "front").read_bytes(), png("green"))
                self.assertEqual(generate.await_count, 9)
                with self.assertRaises(ValueError):
                    character_path(root, "../../escape", "front")

    async def test_keyframes_use_panel_then_character_anchor(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "panel_1.img").write_bytes(png())
            (root / "characters").mkdir()
            character_path(root / "characters", "char_001", "front").write_bytes(png())
            generate = AsyncMock(return_value=png())
            with patch("app.agents.keyframe.image_generation_session", side_effect=lambda: mock_image_session(generate)):
                result = await KeyframeAgent().run({"shots": [shot(), shot(2, panel=2)]}, BIBLE, "run", root)
                self.assertEqual([s["reference_kind"] for s in result["shots"]], ["panel", "character"])
                self.assertEqual(result["shots"][0]["reference_panel"], 1)
                self.assertEqual(result["shots"][1]["reference_character"], "char_001")
                self.assertIn("red jacket", generate.await_args.kwargs["prompt"])
                self.assertIsNotNone(generate.await_args.kwargs["reference_image"])
                self.assertEqual(generate.await_count, 2)

    def test_explicit_seed_in_comfy_workflow(self):
        self.assertEqual(build_workflow("hello", seed=0)["5"]["inputs"]["seed"], 0)


@unittest.skipUnless(animation.available(), "FFmpeg is not installed")
class AnimationTests(unittest.TestCase):
    def test_preview_with_real_ffmpeg(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "keyframes").mkdir()
            for i, color in enumerate(("red", "blue"), start=1):
                animation.shot_file(root, f"shot_{i:03d}", "keyframe").write_bytes(png(color))
            board = {"shots": [shot(), shot(2, camera="locked off")]}
            metadata = animation.render_preview(root, board)
            self.assertAlmostEqual(metadata["duration_seconds"], 2, places=1)
            self.assertEqual(metadata["width"], 1024)
            info = animation.status(root, "example", board)
            self.assertEqual(info["preview"]["generated_shots"], 0)
            self.assertEqual([s["mode"] for s in info["preview"]["shots"]], ["pan_right", "hold"])
            target = animation.shot_file(root, "shot_001", "motion")
            target.parent.mkdir()
            target.write_bytes((root / "animation" / "preview.mp4").read_bytes())
            animation.render_preview(root, board)
            info = animation.status(root, "example", board)
            self.assertEqual(info["preview"]["generated_shots"], 1)
            self.assertIn("shot_001", info["motion_urls"])
            self.assertAlmostEqual(animation.probe_video(root / "animation" / "preview.mp4")["duration_seconds"], 2, places=1)
            with self.assertRaises(ValueError):
                animation.validate_shots({"shots": [shot(), shot()]})


class MotionTests(unittest.IsolatedAsyncioTestCase):
    def test_config_and_tokens(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "workflow.json"
            path.write_text(json.dumps(workflow_config()))
            with patch.dict("os.environ", WEBTOON_VIDEO_WORKFLOW=str(path)):
                config = motion.config()
                graph = motion.build_workflow(config, "webtoon_studio/keyframe.png", dict(shot(), duration_seconds=5), 42)
                self.assertEqual(graph["1"]["inputs"]["image"], "webtoon_studio/keyframe.png")
                self.assertEqual(graph["2"]["inputs"]["frames"], 81)
                self.assertEqual(graph["2"]["inputs"]["seed"], 42)
                self.assertIn("A slow walk", graph["2"]["inputs"]["prompt"])
                self.assertTrue(motion.status()["configured"])
                path.write_text(json.dumps({"workflow": []}))
                self.assertFalse(motion.status()["configured"])

    @unittest.skipUnless(animation.available(), "FFmpeg is not installed")
    async def test_motion_download_with_mock_comfyui(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            config_path = root / "workflow.json"
            config_path.write_text(json.dumps(workflow_config()))
            source = animation.shot_file(root, "shot_001", "keyframe")
            source.parent.mkdir()
            source.write_bytes(png())
            animation.render_preview(root, {"shots": [shot()]})
            mp4 = (root / "animation" / "preview.mp4").read_bytes()
            requests = []
            def handler(request):
                requests.append(request.url.path)
                if request.url.path == "/upload/image":
                    return httpx.Response(200, json={"name": "test.png", "subfolder": "webtoon_studio"})
                if request.url.path == "/prompt":
                    payload = json.loads(request.content)["prompt"]
                    self.assertEqual(payload["1"]["inputs"]["image"], "webtoon_studio/test.png")
                    return httpx.Response(200, json={"prompt_id": "fake"})
                if request.url.path == "/history/fake":
                    return httpx.Response(200, json={"fake": {"status": {"completed": True},
                        "outputs": {"2": {"gifs": [{"filename": "test.mp4", "type": "output"}]}}}})
                if request.url.path == "/view":
                    return httpx.Response(200, content=mp4)
                raise AssertionError(str(request.url))
            @asynccontextmanager
            async def reserve(engine):
                self.assertEqual(engine, "comfyui")
                yield
            actual_client = httpx.AsyncClient
            with patch.dict("os.environ", WEBTOON_VIDEO_WORKFLOW=str(config_path)), \
                 patch("app.services.motion.httpx.AsyncClient", side_effect=lambda **kw: actual_client(transport=httpx.MockTransport(handler), **kw)), \
                 patch.object(motion.gpu_scheduler, "reserve", side_effect=reserve):
                metadata = await motion.generate(root, "run1", shot())
                self.assertAlmostEqual(metadata["duration_seconds"], 1, places=1)
                self.assertEqual(requests, ["/upload/image", "/prompt", "/history/fake", "/view"])
                self.assertTrue(animation.shot_file(root, "shot_001", "motion").is_file())
                await motion.generate(root, "run1", shot())
                self.assertEqual(len(requests), 4)
