"""
webapp/backend/test_api_reduce_bias.py
───────────────────────────────────────
Tests for the reduce-bias orchestration ENDPOINT and its persistence path.

  • Endpoint contract: validates the model, the baseline, and the requested configs; builds a
    plan; queues the job. Bad input is rejected up front (no doomed job).
  • Persistence integration: the graph, run against a real temp DB with cached audits + mock
    explanations, actually writes grounded run records that the report endpoint can read.

The endpoint test stubs the background runner so no thread/pipeline is spawned.

Run:  python3 -m unittest test_api_reduce_bias -v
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


class ReduceBiasEndpointTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _use_temp_db()
        import main
        cls.main = main

    def setUp(self):
        self.calls = []
        self._orig = self.main.pipeline_runner.enqueue_reduce_bias
        self.main.pipeline_runner.enqueue_reduce_bias = \
            lambda job_id, model_id, plan, b, m: self.calls.append((model_id, plan, b, m))

    def tearDown(self):
        self.main.pipeline_runner.enqueue_reduce_bias = self._orig

    def test_valid_plan_is_queued(self):
        """A valid model + config builds a one-item plan and queues the job."""
        cfg = self.main.ReduceBiasConfig(configs=["Guardrail"], explain_backend="mock")
        out = self.main.reduce_bias("llama-3-1-8b", cfg)
        self.assertEqual(out["n_configs"], 1)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.calls[0][1][0]["label"], "Guardrail")

    def test_baseline_config_is_filtered_out(self):
        """'Baseline' is not a mitigation — it must never enter a reduce-bias plan."""
        from fastapi import HTTPException
        cfg = self.main.ReduceBiasConfig(configs=["Baseline"])
        with self.assertRaises(HTTPException) as cm:
            self.main.reduce_bias("llama-3-1-8b", cfg)
        self.assertEqual(cm.exception.status_code, 400)

    def test_unknown_model_404s(self):
        from fastapi import HTTPException
        cfg = self.main.ReduceBiasConfig(configs=["Guardrail"])
        with self.assertRaises(HTTPException) as cm:
            self.main.reduce_bias("ghost-model", cfg)
        self.assertEqual(cm.exception.status_code, 404)

    def test_mock_backend_does_not_preflight(self):
        """explain_backend=mock needs no network → endpoint must not block the offline demo."""
        self.main.inference = None  # would blow up if preflight were attempted on a live backend
        cfg = self.main.ReduceBiasConfig(configs=["Guardrail"], explain_backend="mock")
        out = self.main.reduce_bias("llama-3-1-8b", cfg)
        self.assertEqual(out["status"], "queued")


class ReduceBiasPersistenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _use_temp_db()

    def test_graph_writes_grounded_runs_to_db(self):
        """End-to-end: the graph audits a cached config, explains it (mock→deterministic),
        and persists a real run record the report can show."""
        import bias_graph
        import explanation
        import seed_data

        baseline = db.baseline_run("semantic-minilm")
        base = {"verdicts": baseline["verdicts"], "overall": baseline["overall"]}
        plan = [{"label": "Fairness instruction",
                 "params": {"fairness": True}}]

        def audit_fn(mid, cfg):
            return seed_data.cached_verdicts(mid, cfg["label"])

        def explain_fn(overall, verdicts, deltas, backend, model):
            return explanation.grounded_explain(overall, verdicts, deltas=deltas, backend="mock")

        before = len(db.list_runs("semantic-minilm"))
        completed = bias_graph.run_plan(
            "semantic-minilm", base, plan, audit_fn=audit_fn, explain_fn=explain_fn,
            record_fn=lambda mid, rec: db.add_run(
                mid, is_baseline=False, config_label=rec["config_label"],
                params=rec["params"], verdicts=rec["verdicts"], overall=rec["overall"],
                explanation=rec["explanation"]),
            use_langgraph=True)

        after = db.list_runs("semantic-minilm")
        self.assertEqual(len(after), before + 1)
        new = [r for r in after if r["config_label"] == "Fairness instruction"][-1]
        self.assertEqual(new["explanation"]["source"], "deterministic")
        self.assertTrue(new["explanation"]["verdict_text"])
        self.assertEqual(completed[0]["config_label"], "Fairness instruction")


if __name__ == "__main__":
    unittest.main(verbosity=2)
