import sqlite3
import unittest
from app.services.series_memory import Memory
class TestMemory(unittest.TestCase):
    def setUp(self):
        self.m = Memory(':memory:')
        self.addCleanup(self.m.db.close)
        self.old = self.m.propose('North', 'Mira', 'coat', 'red', 1, 'ch1 p2')
        self.m.approve(self.old, 'editor')
        self.new = self.m.propose('North', 'Mira', 'coat', 'blue', 5, 'ch8 p4')

    def test_pending(self):
        self.assertEqual(self.m.snapshot('North', 5)[0]['object'], 'red')
        self.assertEqual(self.m.pending('North')[0]['id'], self.new)

    def test_conflict(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.m.approve(self.new, 'editor')
        self.assertEqual(len(self.m.pending('North')), 1)

    def test_change(self):
        self.m.approve(self.new, 'editor', replaces=self.old)
        for ep, color in [(4, 'red'), (5, 'blue')]:
            rows = self.m.snapshot('North', ep)
            self.assertEqual([r['object'] for r in rows], [color])
            self.assertNotIn('end', rows[0])

    def test_isolation(self):
        self.assertEqual(self.m.snapshot('South', 1), [])


class TestAPI(unittest.TestCase):
    def test_review(self):
        import tempfile
        from unittest.mock import patch
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from app.api.memory import router
        app = FastAPI()
        app.include_router(router)
        with tempfile.TemporaryDirectory() as tmp, patch.dict(
            "os.environ", WEBTOON_MEMORY_DB=tmp + "/test.db"
        ), TestClient(app) as client:
            url = "/api/memory/North"
            fact = dict(subject="Mira", predicate="coat", obj="red", start=3, source="p4")
            fid = client.post(url + "/facts", json=fact).json()["id"]
            self.assertEqual(client.get(url + "/episodes/3").json(), [])
            self.assertEqual(client.get(url + "/pending").json()[0]["id"], fid)
            client.post(f"/api/memory/facts/{fid}/approve", json={"reviewer": "editor"}).raise_for_status()
            self.assertEqual(client.get(url + "/episodes/2").json(), [])
            self.assertEqual(client.get(url + "/episodes/3").json()[0]["object"], "red")

    def test_dashboard_discard(self):
        import tempfile
        from unittest.mock import patch
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from app.api.memory import router
        app = FastAPI()
        app.include_router(router)
        with tempfile.TemporaryDirectory() as tmp, patch.dict(
            "os.environ", WEBTOON_MEMORY_DB=tmp + "/test.db"
        ), TestClient(app) as client:
            url = "/api/memory/North"
            fact = dict(subject="Mira", predicate="coat", obj="red", start=3, source="p4")
            fid = client.post(url + "/facts", json=fact).json()["id"]
            self.assertEqual(client.get(url + "/dashboard").json()[0]["id"], fid)
            self.assertEqual(client.get("/api/memory/South/dashboard").json(), [])
            self.assertEqual(client.delete(f"/api/memory/South/pending/{fid}").status_code, 409)
            client.delete(f"{url}/pending/{fid}").raise_for_status()
            self.assertEqual(client.get(url + "/dashboard").json(), [])
            fid = client.post(url + "/facts", json=fact).json()["id"]
            client.post(f"/api/memory/facts/{fid}/approve", json={"reviewer": "editor"}).raise_for_status()
            self.assertEqual(client.delete(f"{url}/pending/{fid}").status_code, 409)
