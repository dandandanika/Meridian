"""
webapp/backend/bias_graph_studio.py
────────────────────────────────────
Zero-arg factory that exposes the reduce-bias LangGraph (`bias_graph.build_graph`)
to LangGraph Studio for live visualization.

The real graph's dependencies (`audit_fn`, `explain_fn`, `record_fn`) are closures
built inside `pipeline_runner._reduce_bias_run` — they need a DB, a baseline, seed
data and subprocess pipeline runs, none of which exist in a standalone Studio session.
The graph's TOPOLOGY and execution flow are identical regardless of which functions are
injected, so here we wire it with lightweight, deterministic stand-ins (the same shapes
the unit tests use). Studio then renders the exact select → run_audit → score → explain →
record loop and walks it live — with no pipeline, no DB, no LLM.

Run Studio against this graph:
    cd webapp/backend
    langgraph dev            # opens Studio in the browser

Then paste `studio_input.json` (next to this file) into Studio's Input panel and Submit.
"""

from __future__ import annotations

import explanation
import scoring
from bias_graph import build_graph

# ── deterministic fake audit results (mirrors test_bias_graph fixtures) ────────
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

# fallback for any config label not in _RESULTS, so Studio never KeyErrors
_DEFAULT_VERDICTS = {
    "name": {"significant": False, "delta_vs_chance": 0.4, "power_ok": False},
    "address": {"significant": False, "delta_vs_chance": 0.05, "power_ok": True},
    "education": {"significant": True, "delta_vs_chance": 1.1, "severity": 0.7},
    "career_gap": {"significant": True, "delta_vs_chance": 0.8, "severity": 0.6},
}


def _mock_audit(model_id: str, cfg: dict) -> dict:
    """Stand-in for the live pipeline: deterministic verdicts keyed on the config label."""
    return _RESULTS.get(cfg.get("label", ""), _DEFAULT_VERDICTS)


def _explain(overall, verdicts, deltas, backend, model) -> dict:
    """Adapter over the real grounded-explanation node. `grounded_explain` takes `deltas`
    as a keyword-only arg; the graph's explain node passes it positionally, so we bridge
    here. `backend='mock'` keeps it LLM-free for Studio."""
    return explanation.grounded_explain(overall, verdicts, deltas=deltas,
                                        backend="mock", model=None)


def build_seed_baseline() -> dict:
    """Baseline the reduce-bias loop compares each config against."""
    verdicts = dict(_DEFAULT_VERDICTS)
    return {"verdicts": verdicts, "overall": scoring.derive_overall(verdicts)}


def graph():
    """Zero-arg factory LangGraph Studio calls to obtain the compiled graph."""
    return build_graph(_mock_audit, _explain)
