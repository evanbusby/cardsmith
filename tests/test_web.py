import http.client
import json
import threading
import unittest

from recall.llm import LLMClient
from recall.providers.replay import ReplayProvider
from recall.webserver import ApiError, App, create_server
from tests.helpers import sample_engine


class WebApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = sample_engine(session_minutes=999)
        client = LLMClient(ReplayProvider(cls.engine.settings))
        cls.app = App(cls.engine.store, cls.engine, cls.engine.settings, lambda: client)
        cls.server = create_server(cls.app, 0)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def call(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        hdrs = {"Content-Type": "application/json"} if method == "POST" else {}
        hdrs.update(headers or {})
        conn.request(method, path, json.dumps(body) if body is not None else None, hdrs)
        res = conn.getresponse()
        raw = res.read()
        conn.close()
        try:
            return res.status, json.loads(raw)
        except ValueError:
            return res.status, raw

    def test_binds_to_loopback_only(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")

    def test_static_files_are_local_only(self):
        status, body = self.call("GET", "/")
        self.assertEqual(status, 200)
        text = body.decode()
        for line in text.splitlines():
            if "src=" in line or "href=" in line:
                self.assertNotIn("http", line.replace("http-equiv", ""))
        status, js = self.call("GET", "/app.js")
        self.assertEqual(status, 200)
        self.assertNotIn("https://", js.decode())

    def test_deck_endpoint(self):
        status, deck = self.call("GET", "/api/deck")
        self.assertEqual(status, 200)
        self.assertTrue(deck["grounded"])
        self.assertEqual(deck["pending_intro"], 1)
        self.assertEqual([u["unlocked"] for u in deck["units"]], [True, False, False])

    def test_rejects_foreign_host_and_non_json_posts(self):
        status, _ = self.call("GET", "/api/deck", headers={"Host": "evil.example:80"})
        self.assertEqual(status, 403)
        status, _ = self.call("POST", "/api/session/start", {}, headers={"Content-Type": "text/plain"})
        self.assertEqual(status, 415)
        status, _ = self.call("GET", "/nope")
        self.assertEqual(status, 404)

    def test_intro_pretest_and_full_card_flow(self):
        status, intro = self.call("GET", "/api/intro?unit=1")
        self.assertEqual(status, 200)
        pre = intro["pretests"][0]
        self.assertNotIn("back", pre)
        status, revealed = self.call("POST", "/api/pretest", {"card_id": pre["id"], "answer": "?", "confidence": 1})
        self.assertIn("answer", revealed)
        self.call("POST", "/api/intro/done", {"unit": 1})
        status, started = self.call("POST", "/api/session/start", {"mode": "study"})
        self.assertGreater(started["total"], 0)

        status, nxt = self.call("GET", "/api/session/next")
        card = nxt["card"]
        self.assertEqual(set(card) & {"back", "answer", "explanation", "excerpt"}, set())
        raw = json.dumps(nxt)
        self.assertNotIn(self.engine.cards[card["id"]].back, raw)

        status, err = self.call("POST", "/api/session/answer", {"card_id": card["id"], "grade": 3})
        self.assertEqual(status, 400)
        status, err = self.call("POST", "/api/session/reveal", {"card_id": card["id"], "answer": "", "confidence": 2})
        self.assertEqual(status, 400)
        status, err = self.call("POST", "/api/session/reveal", {"card_id": card["id"], "answer": "guess", "confidence": 9})
        self.assertEqual(status, 400)

        status, rev = self.call("POST", "/api/session/reveal", {"card_id": card["id"], "answer": "guess", "confidence": 3})
        self.assertEqual(status, 200)
        self.assertEqual([g["name"] for g in rev["grades"]], ["Again", "Hard", "Good", "Easy"])
        self.assertTrue(rev["explanation"] or rev["answer"])
        status, out = self.call("POST", "/api/session/answer", {"card_id": card["id"], "grade": 1, "duration_ms": 900})
        self.assertEqual(status, 200)
        self.assertTrue(out["high_confidence_error"])
        status, stats = self.call("GET", "/api/stats")
        self.assertEqual(stats["reviews"], 1)
        self.assertEqual(stats["high_confidence_errors"], 1)

    def test_leech_repair_endpoint(self):
        card = next(c for c in self.engine.cards.values() if c.type == "qa")
        status, out = self.call("POST", "/api/leech", {"card_id": card.id, "mode": "split"})
        self.assertEqual((status, out["replacements"]), (200, 2))
        status, out = self.call("POST", "/api/leech", {"card_id": 99999, "mode": "split"})
        self.assertEqual(status, 404)

    def test_quiz_needs_studied_cards(self):
        fresh = App(*(lambda e: (e.store, e, e.settings))(sample_engine()))
        with self.assertRaisesRegex(ApiError, "study some cards first"):
            fresh.start({"mode": "quiz", "cumulative": True, "count": 3})


if __name__ == "__main__":
    unittest.main()
