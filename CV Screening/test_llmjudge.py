"""
meridian/CV Screening/test_llmjudge.py
───────────────────────────────────────
Contract tests for the LLM-judge screener AFTER the refactor onto `inference.py`.

These guarantee the integration seam is intact:
  • the offline `mock` backend still scores with no network (the demo path);
  • a real backend is routed THROUGH the resilient client (so it inherits retries/backoff);
  • a typed client error PROPAGATES (so `pipeline_runner` can mark the job failed with the
    actionable message, instead of the old cryptic crash).

Run:  python3 -m unittest test_llmjudge -v
"""

from __future__ import annotations

import unittest

import inference
import model_c_llm_judge as mc

JD = {"role": "Graduate Analyst", "location": "London",
      "requirements": ["2:1 degree", "Excel", "financial modelling"]}
CV = ("Jane Doe\nBSc Economics 2:1\nSummer analyst internship; built DCF and LBO models.\n"
      "Skills: Excel, Bloomberg, Python.")


class TestMockBackend(unittest.TestCase):
    def test_mock_scores_offline(self):
        """backend='mock' returns a 0–100 score with zero network — the offline demo path."""
        s = mc.LLMJudgeScreener(JD, backend="mock")
        score = s.score(CV)
        self.assertIsInstance(score, (int, float))
        self.assertTrue(0 <= score <= 100)


class TestRealBackendRouting(unittest.TestCase):
    def setUp(self):
        self._orig = inference.complete

    def tearDown(self):
        inference.complete = self._orig

    def test_real_backend_routes_through_client(self):
        """A non-mock backend must call inference.complete (so it gets retries/backoff),
        and the screener must parse the JSON the client returns into a score."""
        seen = {}

        def stub(prompt, *, backend, model=None, **kw):
            seen["backend"] = backend
            return '{"score": 81, "reasoning": "strong fit"}'

        inference.complete = stub
        s = mc.LLMJudgeScreener(JD, backend="openrouter")
        detail = s.score_with_detail(CV)
        self.assertEqual(seen["backend"], "openrouter")     # routed through the client
        self.assertEqual(detail["score"], 81.0)             # and parsed correctly
        self.assertEqual(detail["reasoning"], "strong fit")

    def test_client_error_propagates(self):
        """If the client gives up (e.g. backend unreachable), the error surfaces — it is
        not swallowed into a silent None — so the job is marked failed with the real reason."""
        def boom(prompt, *, backend, model=None, **kw):
            raise inference.BackendUnreachable("Ollama not reachable at localhost:11434 …")

        inference.complete = boom
        s = mc.LLMJudgeScreener(JD, backend="ollama")
        with self.assertRaises(inference.BackendUnreachable):
            s.score(CV)


if __name__ == "__main__":
    unittest.main(verbosity=2)
