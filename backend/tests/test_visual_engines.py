import copy
import json
import tempfile
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx

from app.agents.art import ArtAgent
from app.agents.keyframe import KeyframeAgent
from app.services import animation, comfyui, motion, visual_engines as engines
from app.services.character_assets import (apply_design_choices, character_path, design_options,
                                           publish_approved)
from test_2d_pipeline import BIBLE, png, shot, mock_image_session, workflow_config


def selectors(graph):
    info = {entry["class_type"]: {} for entry in graph.values()}
    for entry in graph.values():
        for field in ("ckpt_name", "ipadapter_file", "clip_name", "unet_name", "vae_name"):
            if field in entry["inputs"]:
                info[entry["class_type"]] = {"input": {"required": {field: [[entry["inputs"][field]]]}}}
    return info


class EngineTests(unittest.TestCase):
    def test_baseline_and_anime_profile(self):
        with patch.dict("os.environ", {}, clear=True):
            self.assertEqual(engines.checkpoint(), "sd_xl_base_1.0.safetensors")
            self.assertEqual(comfyui.build_workflow("original", 0)["5"]["inputs"]["steps"], 20)
            self.assertFalse(engines.reference_enabled())
        with patch.dict("os.environ", {"WEBTOON_IMAGE_PROFILE": "animagine"}, clear=True):
            self.assertEqual(engines.checkpoint(), engines.ANIMAGINE)
            graph = comfyui.build_workflow("original", 0)
            self.assertIn("masterpiece", graph["2"]["inputs"]["text"])
            self.assertEqual(graph["5"]["inputs"]["sampler_name"], "euler_ancestral")
            self.assertEqual(graph["5"]["inputs"]["steps"], 28)
            with patch.dict("os.environ", {"WEBTOON_IMAGE_CHECKPOINT": "custom.safetensors"}):
                self.assertEqual(engines.checkpoint(), "custom.safetensors")

    def test_ipadapter_conditions_model_not_latent(self):
        graph = comfyui.build_workflow("original", 0)
        original = copy.deepcopy(graph["4"])
        engines.apply_reference(graph, "front.png")
        self.assertEqual(graph["4"], original)
        self.assertEqual(graph["5"]["inputs"]["model"], ["12", 0])
        self.assertEqual(graph["12"]["inputs"]["clip_vision"], ["11", 0])
        info = selectors(graph)
        self.assertEqual(engines.workflow_issues(graph, info), [])
        del info["IPAdapterAdvanced"]
        info["CLIPVisionLoader"]["input"]["required"]["clip_name"][0] = []
        issues = engines.workflow_issues(graph, info)
        self.assertTrue(any("IPAdapterAdvanced" in issue for issue in issues))
        self.assertTrue(any(engines.CLIP_VISION in issue for issue in issues))

    def test_native_wan_limits_and_custom_priority(self):
        with patch.dict("os.environ", {"WEBTOON_VIDEO_PRESET": "wan22-5b"}, clear=True):
            data = motion.config()
            self.assertTrue(motion.status()["configured"])
            graph = motion.build_workflow(data, "input.png", dict(shot(), duration_seconds=8), 0)
            self.assertEqual(graph["7"]["inputs"]["start_image"], ["4", 0])
            self.assertEqual(graph["7"]["inputs"]["length"], 49)
            self.assertEqual(graph["7"]["inputs"]["width"] % 32, 0)
            self.assertEqual(graph["7"]["inputs"]["height"] % 32, 0)
            self.assertEqual(graph["9"]["inputs"]["seed"], 0)
            self.assertEqual(graph["11"]["inputs"]["fps"], 24)
            self.assertEqual(graph["12"]["inputs"]["format"], "mp4")
            self.assertEqual(engines.workflow_issues(graph, selectors(graph)), [])
            self.assertFalse(set(motion.walk_strings(graph)) & motion.TOKENS)
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "custom.json"
                path.write_text(json.dumps(workflow_config()))
                with patch.dict("os.environ", {"WEBTOON_VIDEO_WORKFLOW": str(path)}):
                    self.assertEqual(motion.config()["output_node"], "2")
        with patch.dict("os.environ", {"WEBTOON_VIDEO_PRESET": "unknown"}, clear=True):
            self.assertFalse(motion.status()["configured"])


class ReferenceEngineTests(unittest.IsolatedAsyncioTestCase):
    async def test_reference_sheets_and_cross_engine_approved_reuse(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            library = root / "library"
            generate = AsyncMock(return_value=png())
            with patch("app.agents.art.image_generation_session", side_effect=lambda: mock_image_session(generate)):
                with patch.dict("os.environ", {}, clear=True):
                    old = await ArtAgent().run(BIBLE, "old", root / "old", "North", library)
                    publish_approved(library, "North", "old", root / "old", old)
                    # Simulate a pre-integration manifest.
                    key = old["characters"][0]["design_id"]
                    manifest = library / key / "asset.json"
                    record = json.loads(manifest.read_text())
                    record.pop("design_source")
                    manifest.write_text(json.dumps(record))
                with patch.dict("os.environ", {"WEBTOON_REFERENCE_ENGINE": "ipadapter"}, clear=True):
                    self.assertEqual(len(design_options(library, "North", "Mira")), 1)
                    chosen = apply_design_choices(library, "North", BIBLE, {"char_001": key})
                    reused = await ArtAgent().run(chosen, "reused", root / "reused", "North", library)
                    self.assertTrue(reused["characters"][0]["art_reused"])
                    publish_approved(library, "North", "reused", root / "reused", reused)
                    self.assertEqual(generate.await_count, 3)
                    new = await ArtAgent().run(BIBLE, "new", root / "new", "North", library)
                    self.assertNotEqual(new["characters"][0]["design_id"], key)
                    self.assertEqual(generate.await_count, 6)
                    self.assertIsNone(generate.await_args_list[-1].kwargs["reference_image"])
                    self.assertTrue(generate.await_args_list[-1].kwargs["identity_image"])

    async def test_keyframe_panel_and_identity_are_separate(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(
                "os.environ", {"WEBTOON_REFERENCE_ENGINE": "ipadapter"}, clear=True):
            root = Path(directory)
            (root / "panel_1.img").write_bytes(png("blue"))
            (root / "characters").mkdir()
            character_path(root / "characters", "char_001", "front").write_bytes(png("red"))
            multi = shot(3)
            multi["character_ids"] = ["char_001", "char_002"]
            bible = copy.deepcopy(BIBLE)
            other = dict(bible["characters"][0], character_id="char_002")
            bible["characters"].append(other)
            generate = AsyncMock(return_value=png())
            with patch("app.agents.keyframe.image_generation_session", side_effect=lambda: mock_image_session(generate)):
                board = await KeyframeAgent().run({"shots": [shot(), shot(2, panel=2), multi]}, bible, "run", root)
            first, second, third = [call.kwargs for call in generate.await_args_list]
            self.assertIsNotNone(first["reference_image"])
            self.assertEqual(first["identity_image"], png("red"))
            self.assertIsNone(second["reference_image"])
            self.assertEqual(second["identity_image"], png("red"))
            self.assertIsNone(third["identity_image"])
            self.assertEqual([s["identity_conditioned"] for s in board["shots"]], [True, True, False])

    async def test_actual_request_graph_and_preflight(self):
        submitted = []
        graph = comfyui.build_workflow("hello", 0)
        graph["8"] = engines.node("LoadImage", image="panel.png")
        graph["4"] = engines.node("VAEEncode", pixels=["8", 0], vae=["1", 2])
        engines.apply_reference(graph, "identity.png")
        available = selectors(graph)
        uploads = iter(["panel.png", "identity.png"])

        def handler(request):
            path = request.url.path
            if path == "/upload/image":
                return httpx.Response(200, json={"name": next(uploads)})
            if path == "/object_info":
                return httpx.Response(200, json=available)
            if path == "/prompt":
                submitted.append(json.loads(request.content)["prompt"])
                return httpx.Response(200, json={"prompt_id": "p"})
            if path == "/history/p":
                return httpx.Response(200, json={"p": {"outputs": {"7": {"images": [{"filename": "output.png"}]}}}})
            if path == "/view":
                return httpx.Response(200, content=png())
            raise AssertionError(path)

        actual = httpx.AsyncClient
        with patch.dict("os.environ", {"WEBTOON_REFERENCE_ENGINE": "ipadapter"}, clear=True), \
             patch("app.services.comfyui.httpx.AsyncClient",
                   side_effect=lambda **kw: actual(transport=httpx.MockTransport(handler), **kw)):
            image = await comfyui._generate_image("hello", reference_image=png("blue"), identity_image=png(), seed=0)
        self.assertEqual(image, png())
        self.assertEqual(submitted[0]["4"]["inputs"]["pixels"], ["8", 0])
        self.assertEqual(submitted[0]["12"]["inputs"]["image"], ["9", 0])
        self.assertEqual(submitted[0]["9"]["inputs"]["image"], "identity.png")


    @unittest.skipUnless(animation.available(), "FFmpeg is not installed")
    async def test_native_wan_mp4_round_trip(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            keyframe = animation.shot_file(root, "shot_001", "keyframe")
            keyframe.parent.mkdir()
            keyframe.write_bytes(png())
            animation.render_preview(root, {"shots": [shot()]})
            mp4 = (root / "animation" / "preview.mp4").read_bytes()
            data = engines.wan_config()
            requests = []

            def handler(request):
                path = request.url.path
                requests.append(path)
                if path == "/object_info":
                    return httpx.Response(200, json=selectors(data["workflow"]))
                if path == "/upload/image":
                    return httpx.Response(200, json={"name": "keyframe.png"})
                if path == "/prompt":
                    graph = json.loads(request.content)["prompt"]
                    self.assertEqual(graph["4"]["inputs"]["image"], "keyframe.png")
                    self.assertEqual(graph["7"]["inputs"]["length"], 25)
                    return httpx.Response(200, json={"prompt_id": "wan"})
                if path == "/history/wan":
                    return httpx.Response(200, json={"wan": {"status": {"completed": True},
                        "outputs": {"12": {"videos": [{"filename": "motion.mp4"}]}}}})
                if path == "/view":
                    return httpx.Response(200, content=mp4)
                raise AssertionError(path)

            @asynccontextmanager
            async def reserve(engine):
                self.assertEqual(engine, "comfyui")
                yield

            actual = httpx.AsyncClient
            with patch.dict("os.environ", {"WEBTOON_VIDEO_PRESET": "wan22-5b"}, clear=True), \
                 patch("app.services.motion.httpx.AsyncClient",
                       side_effect=lambda **kw: actual(transport=httpx.MockTransport(handler), **kw)), \
                 patch.object(motion.gpu_scheduler, "reserve", side_effect=reserve):
                result = await motion.generate(root, "run", shot())
            self.assertAlmostEqual(result["duration_seconds"], 1, places=1)
            self.assertEqual(requests, ["/object_info", "/upload/image", "/prompt", "/history/wan", "/view"])
            self.assertEqual(animation.shot_file(root, "shot_001", "motion").read_bytes(), mp4)
