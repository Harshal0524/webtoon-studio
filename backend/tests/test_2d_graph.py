"""Integration test for the installed LangGraph checkpoint stack and real FastAPI routes.
All AI image/text calls are mocked; FFmpeg uses real images in the preview test.
"""
import importlib.util
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from test_2d_pipeline import BIBLE, mock_image_session, png, shot


@unittest.skipUnless(importlib.util.find_spec("langgraph") is not None, "LangGraph runtime not installed")
class ProductionGraphTests(unittest.TestCase):
    def test_approval_retry_reuse_and_preview(self):
        from fastapi.testclient import TestClient
        from app.main import app
        from app.orchestration import director
        from app.schemas.character import CharacterBible
        from app.schemas.story import PanelAnalysis, Screenplay
        from app.services.animation import available
        screenplay = Screenplay(title="North", summary="Mira walks", characters=["Mira"], scenes=[{
            "scene_number": 1, "source_panels": [1], "location": "Hall", "characters": ["Mira"],
            "action": "Walk", "dialogue": [], "camera_direction": "wide", "estimated_duration": 1}])
        art = AsyncMock(side_effect=[png(), RuntimeError("mock GPU error"), png(), png()])
        keyframe = AsyncMock(return_value=png())
        board = {"shots": [shot()], "total_shots": 1, "total_duration": 1}
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            production_dir = root / "production"
            library = root / "library"
            with patch.object(director, "STORAGE_DIR", production_dir), patch.object(director, "CHARACTER_LIBRARY", library), \
                 patch("app.api.production.STORAGE_DIR", production_dir), patch("app.api.production.CHARACTER_LIBRARY", library), \
                 patch("app.api.animation.STORAGE_DIR", production_dir), \
                 patch("app.api.dialogue.STORAGE_DIR", production_dir), \
                 patch.object(director.story_agent, "run", AsyncMock(return_value={"panels": [PanelAnalysis(panel_number=1, filename="a.png", analysis="Mira walks")], "screenplay": screenplay})), \
                 patch.object(director.character_agent, "run", AsyncMock(return_value=CharacterBible.model_validate(BIBLE))), \
                 patch.object(director.storyboard_agent, "run", AsyncMock(return_value=board)), \
                 patch("app.agents.art.image_generation_session", side_effect=lambda: mock_image_session(art)), \
                 patch("app.agents.keyframe.image_generation_session", side_effect=lambda: mock_image_session(keyframe)), TestClient(app) as client:
                def start():
                    res = client.post("/api/production/start", data={"series": "North"}, files={"files": ("a.png", png(), "image/png")})
                    res.raise_for_status()
                    self.assertEqual(res.json()["series"], "North")
                    return "/api/production/" + res.json()["run_id"]
                def approve(url, expected, **extra):
                    res = client.post(url + "/review", json={"approved": True, **extra})
                    res.raise_for_status()
                    self.assertEqual(res.json()["status"], expected)
                    return res.json()
                run = start()
                approve(run, "awaiting_character_review")
                self.assertEqual(client.get(run + "/character-library").json(), {"char_001": []})
                approve(run, "art_failed")
                approve(run, "awaiting_art_review")  # reuses cached front image after failure
                self.assertEqual(art.await_count, 4)
                self.assertFalse(library.exists())
                r = client.post(run + "/characters/char_001/references/front", files={"file": ("replacement.png", png("green"), "image/png")})
                r.raise_for_status()
                approve(run, "awaiting_storyboard_review")
                self.assertTrue(library.is_dir())
                self.assertEqual(client.post(run + "/characters/char_001/references/front", files={"file": ("replacement.png", png(), "image/png")}).status_code, 409)
                approve(run, "awaiting_keyframe_review")
                self.assertEqual(client.get(run + "/animation").status_code, 409)
                self.assertEqual(client.get(run + "/dialogue").status_code, 409)
                self.assertEqual(client.get(run + "/finish").status_code, 409)
                approve(run, "keyframes_approved")
                voice_status = client.get(run + "/dialogue")
                voice_status.raise_for_status()
                self.assertEqual(voice_status.json()["line_count"], 0)
                self.assertEqual(client.post(run + "/dialogue/generate", json={}).status_code, 422)
                if available():
                    rendered = client.post(run + "/animation/preview", json={"use_motion": False})
                    rendered.raise_for_status()
                    self.assertEqual(rendered.json()["preview"]["duration_seconds"], 1)
                    self.assertEqual(client.get(run + "/animation/preview").status_code, 200)
                    finish = client.get(run + "/finish")
                    finish.raise_for_status()
                    self.assertEqual(finish.json()["shot_count"], 1)
                    queued = client.post(run + "/finish/render", json={"include_dialogue": False, "resolution": "preview"})
                    queued.raise_for_status()
                    for _ in range(60):
                        state = client.get(run + "/finish").json()
                        if state["job"]["state"] not in ("queued", "running"):
                            break
                        time.sleep(0.5)
                    self.assertEqual(state["job"]["state"], "completed", state["job"])
                    self.assertEqual(client.get(state["latest"]["video_url"]).status_code, 200)

                run2 = start()
                approve(run2, "awaiting_character_review")
                options = client.get(run2 + "/character-library").json()["char_001"]
                self.assertEqual(len(options), 1)
                self.assertEqual(client.get(options[0]["front_url"]).content, png("green"))
                reused = approve(run2, "awaiting_art_review", reuse_designs={"char_001": options[0]["design_id"]})
                self.assertTrue(reused["character_bible"]["characters"][0]["art_reused"])
                self.assertEqual(art.await_count, 4)
