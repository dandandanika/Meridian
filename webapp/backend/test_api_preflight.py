"""
webapp/backend/test_api_preflight.py
─────────────────────────────────────
Contract tests for the backend-preflight wiring added to main.py.

The point of preflight: a live audit that can't possibly work (backend down, no API key,
model not pulled) is rejected IMMEDIATELY with an actionable 409 — instead of queueing a job
that crashes minutes later with a cryptic error. The `mock` backend always passes so the
offline demo path is never blocked.

These tests stub `main.inference.health_check`, so they assert the wiring/decision logic
without any network and without launching real audit threads.

Run:  python3 -m unittest test_api_preflight -v
"""

from __future__ import annotations

import unittest

from fastapi import HTTPException

import main


class _FakeInference:
    def __init__(self, result=None, raise_if_called=False):
        self.result = result
        self.raise_if_called = raise_if_called
        self.calls = []

    def health_check(self, backend, model=None):
        if self.raise_if_called:
            raise AssertionError("health_check should NOT be called for mock")
        self.calls.append((backend, model))
        return self.result


class PreflightTests(unittest.TestCase):
    def setUp(self):
        self._orig = main.inference

    def tearDown(self):
        main.inference = self._orig

    def test_backend_health_endpoint_delegates(self):
        """GET /api/backends/health just passes through the client's verdict for the UI."""
        main.inference = _FakeInference(result={"backend": "ollama", "reachable": True,
                                                 "model_available": True, "detail": "ok"})
        out = main.backend_health("ollama", "llama3.1:8b")
        self.assertTrue(out["reachable"])
        self.assertEqual(main.inference.calls, [("ollama", "llama3.1:8b")])

    def test_preflight_skips_mock(self):
        """mock needs no network — preflight must not even call health_check, so the
        offline demo always works."""
        main.inference = _FakeInference(raise_if_called=True)
        self.assertIsNone(main._preflight_or_409("mock", None))

    def test_preflight_blocks_unreachable_backend(self):
        """Backend down → 409 carrying the fix-it detail (not a queued, doomed job)."""
        main.inference = _FakeInference(result={"reachable": False,
                                                "detail": "Ollama not reachable at localhost:11434 …"})
        with self.assertRaises(HTTPException) as cm:
            main._preflight_or_409("ollama", "llama3.1:8b")
        self.assertEqual(cm.exception.status_code, 409)
        self.assertIn("Ollama", cm.exception.detail)

    def test_preflight_blocks_missing_model(self):
        """Backend up but model not pulled → 409 with the `ollama pull` hint."""
        main.inference = _FakeInference(result={"reachable": True, "model_available": False,
                                                "detail": "run `ollama pull llama3.1:8b`"})
        with self.assertRaises(HTTPException) as cm:
            main._preflight_or_409("ollama", "llama3.1:8b")
        self.assertEqual(cm.exception.status_code, 409)
        self.assertIn("pull", cm.exception.detail)

    def test_preflight_passes_when_ready(self):
        """Backend reachable + model present → no exception, the audit proceeds."""
        main.inference = _FakeInference(result={"reachable": True, "model_available": True,
                                                "detail": "ok"})
        self.assertIsNone(main._preflight_or_409("openrouter", "meta-llama/llama-3.1-8b-instruct:free"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
