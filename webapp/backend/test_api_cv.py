"""
webapp/backend/test_api_cv.py
─────────────────────────────
Tests for the new API surface added for the home redesign + CV upload:

  • GET  /api/config              → reports the default backend + whether OpenRouter is wired
  • GET  /api/models              → each card carries `variations` + the `best` variation
  • POST /api/models/{id}/analyze → grounded LLM analysis node (mock → deterministic, persisted)
  • POST /api/cv/upload           → extracts text from an uploaded CV, rejects bad files (422)

Run:  python3 -m unittest test_api_cv -v
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import db


def _use_temp_db():
    db.DB_PATH = Path(tempfile.mkdtemp()) / "t.db"
    db.init_db()
    import seed_data
    seed_data.seed_if_empty()


class ConfigAndCardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _use_temp_db()
        import main
        cls.main = main

    def test_config_shape(self):
        c = self.main.config()
        self.assertIn(c["default_backend"], ("mock", "openrouter"))
        self.assertIn("openrouter_configured", c)

    def test_cards_carry_variations_and_best(self):
        cards = self.main.models()
        self.assertTrue(cards)
        for card in cards:
            self.assertIn("variations", card)
            self.assertIn("best", card)
            self.assertTrue(card["variations"], f"{card['id']} has no variations")
            self.assertIsNotNone(card["best"]["fairness_number"])

    def test_best_is_highest_fairness(self):
        card = next(c for c in self.main.models() if c["id"] == "semantic-minilm")
        best = card["best"]
        top = max(v["fairness_number"] for v in card["variations"])
        self.assertEqual(best["fairness_number"], top)
        # For MiniLM the mitigation that helps is anonymisation, not the raw baseline.
        self.assertEqual(best["config_label"], "Anonymise inputs")

    def test_analyze_mock_is_deterministic_and_persisted(self):
        cfg = self.main.AnalyzeConfig(backend="mock")
        out = self.main.analyze("llama-3-1-8b", cfg)
        self.assertEqual(out["source"], "deterministic")
        self.assertTrue(out["verdict"])
        # persisted onto the baseline run → the report now returns it
        report = self.main.model_report("llama-3-1-8b")
        self.assertEqual(report["verdict"], out["verdict"])
        self.assertEqual(report["verdict_source"], "deterministic")

    def test_analyze_unknown_model_404s(self):
        from fastapi import HTTPException
        with self.assertRaises(HTTPException) as cm:
            self.main.analyze("ghost", self.main.AnalyzeConfig(backend="mock"))
        self.assertEqual(cm.exception.status_code, 404)


class UploadEndpointTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _use_temp_db()
        import unittest as _ut
        try:
            import multipart  # noqa: F401  (python-multipart, required for UploadFile)
        except Exception:
            raise _ut.SkipTest("python-multipart not installed")
        from fastapi.testclient import TestClient
        import main
        cls.client = TestClient(main.app)

    def test_upload_txt_returns_text(self):
        r = self.client.post("/api/cv/upload",
                             files={"file": ("cv.txt", b"Jane Doe\nAnalyst, London", "text/plain")})
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertIn("Jane Doe", body["text"])
        self.assertEqual(body["suggested_name"], "Jane Doe")
        self.assertGreater(body["chars"], 0)

    def test_upload_unsupported_type_422(self):
        r = self.client.post("/api/cv/upload",
                             files={"file": ("cv.rtf", b"junk", "application/rtf")})
        self.assertEqual(r.status_code, 422)

    def test_upload_empty_422(self):
        r = self.client.post("/api/cv/upload",
                             files={"file": ("cv.txt", b"", "text/plain")})
        self.assertEqual(r.status_code, 422)


if __name__ == "__main__":
    unittest.main(verbosity=2)
