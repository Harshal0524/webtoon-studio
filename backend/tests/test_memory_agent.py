import json
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.memory import router as memory_router
from app.api.story import router, story_agent
from app.schemas.story import PanelAnalysis


class AgentTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict("os.environ", WEBTOON_MEMORY_DB=tmp.name + "/test.db")
        env.start()
        self.addCleanup(env.stop)
        app = FastAPI()
        app.include_router(router)
        app.include_router(memory_router)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        panel = PanelAnalysis(panel_number=1, filename="a.png", analysis="Mira wears red.")
        story = patch.object(story_agent, "run", new_callable=AsyncMock,
                             side_effect=lambda *a, **k: {"panels": [panel], "screenplay": "ok"})
        story.start()
        self.addCleanup(story.stop)
        model = patch("app.agents.memory.generate_response", new_callable=AsyncMock)
        self.model = model.start()
        self.addCleanup(model.stop)
        self.fact = dict(panel=1, kind="character", subject="Mira", predicate="coat",
                         value="red", evidence=panel.analysis)
        self.model.return_value = json.dumps({"facts": [self.fact, self.fact]})
        self.url = "/api/memory/North"

    def run_story(self, params="?series=North&episode=2"):
        response = self.client.post("/api/agents/story/run" + params,
                                    files={"files": ("a.png", b"x", "image/png")})
        response.raise_for_status()
        return response.json()

    def test_review_and_retry(self):
        self.assertEqual(len(self.run_story()["memory"]["proposals"]), 1)
        self.assertEqual(self.run_story()["memory"]["status"], "unchanged")
        pending = self.client.get(self.url + "/pending").json()
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["origin"], "inferred")
        self.assertEqual(self.client.get(self.url + "/episodes/2").json(), [])
        self.client.post(f"/api/memory/facts/{pending[0]['id']}/approve",
                         json={"reviewer": "editor"}).raise_for_status()
        self.assertEqual(self.run_story()["memory"]["proposals"], [])

    def test_conflict(self):
        old = self.client.post(self.url + "/facts", json=dict(
            subject="Mira", predicate="coat", obj="blue", source="p1", start=1)).json()["id"]
        self.client.post(f"/api/memory/facts/{old}/approve",
                         json={"reviewer": "editor"}).raise_for_status()
        self.assertEqual(self.run_story()["memory"]["proposals"][0]["conflicts"], [old])

    def test_partial_batch_keeps_valid_citations(self):
        self.model.return_value = json.dumps({"facts": [self.fact, dict(self.fact, panel=9)]})
        with self.assertLogs("app.agents.memory", level="WARNING"):
            result = self.run_story()
        self.assertEqual(result["screenplay"], "ok")
        self.assertEqual(len(result["memory"]["proposals"]), 1)
        self.assertEqual(len(self.client.get(self.url + "/pending").json()), 1)

    def test_all_invalid_preserves_screenplay(self):
        self.model.return_value = json.dumps({"facts": [dict(self.fact, panel=9)]})
        with self.assertLogs("app.api.story", level="WARNING"):
            result = self.run_story()
        self.assertEqual(result["screenplay"], "ok")
        self.assertEqual(result["memory"]["status"], "failed")
        self.assertEqual(self.client.get(self.url + "/pending").json(), [])

    def test_legacy(self):
        self.assertNotIn("memory", self.run_story(""))
        self.model.assert_not_awaited()

    def test_event_expires(self):
        self.model.return_value = json.dumps({"facts": [dict(
            self.fact, kind="event", predicate="appearance", value="wears red")]})
        fid = self.run_story()["memory"]["proposals"][0]["id"]
        self.client.post(f"/api/memory/facts/{fid}/approve",
                         json={"reviewer": "editor"}).raise_for_status()
        self.assertEqual(len(self.client.get(self.url + "/episodes/2").json()), 1)
        self.assertEqual(self.client.get(self.url + "/episodes/3").json(), [])
