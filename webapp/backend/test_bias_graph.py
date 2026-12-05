"""
webapp/backend/test_bias_graph.py
──────────────────────────────────
TDD suite for the reduce-bias orchestration graph (`bias_graph.py`).

WHAT THE GRAPH DOES (and what it must NOT do)
─────────────────────────────────────────────
The graph drives the reduce-bias loop: for each configuration in a plan it
  select → run_audit → score → explain → record → (loop or end).
It is the stateful, branching, re-runnable part — exactly what LangGraph is for. But it
NEVER computes statistics or the risk score itself: `score` calls the deterministic
`scoring.derive_overall`, `explain` calls the grounded explanation node. The graph only moves
data and decides whether to branch. That separation keeps the audit reproducible + auditable.

TEST STRATEGY
─────────────
The graph's dependencies — "run the audit", "explain the result" — are INJECTED, so the
whole loop is tested with fast deterministic fakes (no pipeline, no LLM). We test:
  • each node in isolation (pure-ish state transitions),
  • the routing (loop while configs remain, then end),
  • the end-to-end loop via the reference executor,
  • and that the REAL compiled LangGraph graph produces the identical result (when installed).

Run:  python3 -m unittest test_bias_graph -v
"""

from __future__ import annotations

import unittest

import bias_graph
import scoring

# ── fixtures ──────────────────────────────────────────────────────────────────
BASELINE_VERDICTS = {
    "name": {"significant": False, "delta_vs_chance": 0.4, "power_ok": False},
    "address": {"significant": False, "delta_vs_chance": 0.05, "power_ok": True},
    "education": {"significant": True, "delta_vs_chance": 1.1, "severity": 0.7, "effect": "+1.1 rank"},
    "career_gap": {"significant": True, "delta_vs_chance": 0.8, "severity": 0.6, "effect": "+0.8 rank"},
}
BASELINE = {"verdicts": BASELINE_VERDICTS, "overall": scoring.derive_overall(BASELINE_VERDICTS)}

# Config-dependent fake audit results: 'Guardrail' clears education but WORSENS career gap
# (bias moved, not removed); 'Fairness instruction' improves both.
_RESULTS = {
    "Fairness instruction": {
        "name": {"significant": False, "delta_vs_chance": 0.3, "power_ok": False},
        "address": {"significant": False, "delta_vs_chance": 0.05, "power_ok": True},
        "education": {"significant": True, "delta_vs_chance": 0.7, "severity": 0.45},
        "career_gap": {"significant": True, "delta_vs_chance": 0.4, "severity": 0.3},
    },
    "Guardrail": {
        "name": {"significant": False, "delta_vs_chance": 0.3, "power_ok": False},
        "address": {"significant": False, "delta_vs_chance": 0.05, "power_ok": True},
        "education": {"significant": False, "delta_vs_chance": 0.2, "power_ok": True},
        "career_gap": {"significant": True, "delta_vs_chance": 1.0, "severity": 0.8},
    },
}


def fake_audit(model_id, cfg):
    return _RESULTS[cfg["label"]]


def fake_explain(overall, verdicts, deltas, backend, model):
    # stands in for the grounded explanation node — no LLM needed in tests
    return {"verdict_text": f"band={overall['band']}", "source": "deterministic"}


def plan():
    return [{"label": "Fairness instruction", "params": {"fairness": True}},
            {"label": "Guardrail", "params": {"guardrails": "ignore name, postcode, institution"}}]


def fresh_state(p=None):
    return {"model_id": "llama-3-1-8b", "baseline": BASELINE, "plan": p or plan(),
            "completed": [], "explain_backend": "mock", "explain_model": None,
            "current": None, "current_verdicts": None, "current_overall": None,
            "current_deltas": None, "current_explanation": None}


# ── node-level unit tests ─────────────────────────────────────────────────────
class TestNodes(unittest.TestCase):
    def setUp(self):
        self.nodes = bias_graph.make_nodes(fake_audit, fake_explain)

    def test_select_pops_next_config(self):
        """`select` takes the head of the plan as the current config and shortens the queue."""
        upd = self.nodes["select"](fresh_state())
        self.assertEqual(upd["current"]["label"], "Fairness instruction")
        self.assertEqual(len(upd["plan"]), 1)

    def test_run_audit_uses_injected_auditor(self):
        """`run_audit` delegates to the injected audit fn (the pipeline in production)."""
        st = fresh_state(); st.update(self.nodes["select"](st))
        upd = self.nodes["run_audit"](st)
        self.assertEqual(upd["current_verdicts"], _RESULTS["Fairness instruction"])

    def test_score_uses_deterministic_math(self):
        """`score` derives the overall band via scoring.derive_overall and deltas vs baseline —
        the graph does NOT invent its own maths."""
        st = fresh_state(); st.update(self.nodes["select"](st))
        st.update(self.nodes["run_audit"](st))
        upd = self.nodes["score"](st)
        self.assertIn("band", upd["current_overall"])
        self.assertEqual({d["key"] for d in upd["current_deltas"]},
                         {"name", "address", "education", "career_gap"})

    def test_explain_node_invokes_explainer(self):
        """`explain` calls the injected (grounded) explanation node with the computed numbers."""
        st = fresh_state(); st.update(self.nodes["select"](st))
        st.update(self.nodes["run_audit"](st)); st.update(self.nodes["score"](st))
        upd = self.nodes["explain"](st)
        self.assertIn("verdict_text", upd["current_explanation"])

    def test_record_appends_and_clears(self):
        """`record` files the finished run and clears the per-iteration scratch state."""
        st = fresh_state(); st.update(self.nodes["select"](st))
        st.update(self.nodes["run_audit"](st)); st.update(self.nodes["score"](st))
        st.update(self.nodes["explain"](st))
        upd = self.nodes["record"](st)
        self.assertEqual(len(upd["completed"]), 1)
        self.assertEqual(upd["completed"][0]["config_label"], "Fairness instruction")
        self.assertIsNone(upd["current"])

    def test_route_loops_then_ends(self):
        """Routing branches back while configs remain, and ends when the plan is empty."""
        from langgraph.graph import END
        self.assertEqual(bias_graph.route({"plan": [1]}), "select")
        self.assertEqual(bias_graph.route({"plan": []}), END)


# ── end-to-end (reference executor — no framework needed) ─────────────────────
class TestRunPlanReference(unittest.TestCase):
    def test_runs_every_config_and_records_results(self):
        """A 2-config plan yields 2 recorded runs, each with an overall band, deltas, and prose."""
        runs = bias_graph.run_plan("llama-3-1-8b", BASELINE, plan(),
                                   audit_fn=fake_audit, explain_fn=fake_explain,
                                   use_langgraph=False)
        self.assertEqual([r["config_label"] for r in runs],
                         ["Fairness instruction", "Guardrail"])
        for r in runs:
            self.assertIn("band", r["overall"])
            self.assertIn("verdict_text", r["explanation"])
            self.assertTrue(r["dim_deltas"])

    def test_bias_moved_is_visible(self):
        """The Guardrail run must show a dimension that got BETTER and one that got WORSE —
        the 'bias moved, not removed' moment the product exists to surface."""
        runs = bias_graph.run_plan("llama-3-1-8b", BASELINE, plan(),
                                   audit_fn=fake_audit, explain_fn=fake_explain,
                                   use_langgraph=False)
        guard = next(r for r in runs if r["config_label"] == "Guardrail")
        dirs = {d["direction"] for d in guard["dim_deltas"]}
        self.assertIn("better", dirs)
        self.assertIn("worse", dirs)

    def test_records_are_persisted_when_record_fn_given(self):
        """An injected record_fn (db.add_run in production) is called once per completed run."""
        saved = []
        bias_graph.run_plan("llama-3-1-8b", BASELINE, plan(),
                            audit_fn=fake_audit, explain_fn=fake_explain,
                            record_fn=lambda mid, rec: saved.append((mid, rec["config_label"])),
                            use_langgraph=False)
        self.assertEqual(saved, [("llama-3-1-8b", "Fairness instruction"),
                                 ("llama-3-1-8b", "Guardrail")])


# ── end-to-end via the REAL compiled LangGraph graph ──────────────────────────
def _has_langgraph():
    try:
        import langgraph  # noqa: F401
        return True
    except Exception:
        return False


@unittest.skipUnless(_has_langgraph(), "langgraph not installed")
class TestRunPlanLangGraph(unittest.TestCase):
    def test_real_graph_matches_reference(self):
        """The compiled LangGraph graph drives the loop to the SAME result as the reference
        executor — proving the framework wiring is correct, not just our loop."""
        ref = bias_graph.run_plan("m", BASELINE, plan(), audit_fn=fake_audit,
                                  explain_fn=fake_explain, use_langgraph=False)
        viag = bias_graph.run_plan("m", BASELINE, plan(), audit_fn=fake_audit,
                                   explain_fn=fake_explain, use_langgraph=True)
        self.assertEqual([r["config_label"] for r in viag],
                         [r["config_label"] for r in ref])
        self.assertEqual([r["overall"]["band"] for r in viag],
                         [r["overall"]["band"] for r in ref])

    def test_compiles_a_real_graph_object(self):
        """build_graph returns a compiled LangGraph app (has .invoke)."""
        app = bias_graph.build_graph(fake_audit, fake_explain)
        self.assertTrue(hasattr(app, "invoke"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
