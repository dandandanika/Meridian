"""
orchestrator/test_graph.py
──────────────────────────
Offline tests for the agent's LLM selection and its no-LLM fallbacks.
No network: chat clients are only constructed, never invoked.

Run:  cd orchestrator && python -m unittest test_graph -v
"""

from __future__ import annotations

import os
import unittest
from unittest import mock

import graph


def _env(**kv):
    """Patch the agent-related env vars, clearing any not given."""
    keys = ("MERIDIAN_AGENT_BACKEND", "MERIDIAN_AGENT_MODEL", "OPENROUTER_API_KEY")
    clean = {k: v for k, v in kv.items() if v is not None}
    patcher = mock.patch.dict(os.environ, clean)
    patcher.start()
    for k in keys:
        if k not in clean:
            os.environ.pop(k, None)
    return patcher


class TestAgentBackend(unittest.TestCase):
    def tearDown(self):
        mock.patch.stopall()

    def test_defaults_to_ollama_without_openrouter_key(self):
        _env()
        self.assertEqual(graph._agent_backend(), "ollama")

    def test_prefers_openrouter_when_key_present(self):
        _env(OPENROUTER_API_KEY="test-key")
        self.assertEqual(graph._agent_backend(), "openrouter")

    def test_explicit_backend_wins(self):
        _env(OPENROUTER_API_KEY="test-key", MERIDIAN_AGENT_BACKEND="groq")
        self.assertEqual(graph._agent_backend(), "groq")

    def test_openrouter_client_uses_openrouter_base_url(self):
        _env(OPENROUTER_API_KEY="test-key", MERIDIAN_AGENT_MODEL="deepseek/deepseek-chat")
        llm = graph._chat_model()
        self.assertEqual(type(llm).__name__, "ChatOpenAI")
        self.assertEqual(str(llm.openai_api_base).rstrip("/"), graph.OPENROUTER_BASE_URL)
        self.assertEqual(llm.model_name, "deepseek/deepseek-chat")


class TestPlanFallback(unittest.TestCase):
    def test_explicit_specs_skip_the_llm(self):
        spec = {"method": "pairwise", "mode": "name", "backend": "mock", "trials": 10}
        out = graph.plan_node({"queue": [spec]})
        self.assertNotIn("queue", out)            # queue left as supplied
        self.assertEqual(out["budget"], graph.DEFAULT_BUDGET)

    def test_empty_request_gets_a_default_audit(self):
        out = graph.plan_node({})
        self.assertEqual(len(out["queue"]), 1)
        self.assertEqual(out["queue"][0]["method"], "pairwise")


if __name__ == "__main__":
    unittest.main()
