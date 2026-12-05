"""
webapp/backend/bias_graph.py
─────────────────────────────
The reduce-bias ORCHESTRATION graph — Meridian's LangGraph engine.

For each configuration in a plan (baseline · fairness instruction · guardrail · anonymise …)
the graph runs the loop:

      select → run_audit → score → explain → record ──▶ (loop while configs remain) ──▶ END

This is the stateful, branching, re-runnable part of the audit — what LangGraph is good at.
Crucially, the graph ONLY moves data and decides whether to branch:

  • `run_audit` calls an INJECTED audit fn (the real pipeline, or seeded verdicts) — the graph
    never screens CVs itself.
  • `score`    calls the deterministic `scoring.derive_overall` + `engine.run_deltas` — the
    graph never invents statistics or the risk number.
  • `explain`  calls the INJECTED grounded-explanation node (`explanation.grounded_explain`) —
    prose is validated elsewhere; the graph just wires it in.

Because every dependency is injected, the whole loop is unit-tested with fast fakes (see
`test_bias_graph.py`). `run_plan(..., use_langgraph=True)` executes the REAL compiled LangGraph
graph; `use_langgraph=False` runs an identical reference executor (same node functions), so the
orchestration logic is covered even where LangGraph isn't installed.
"""

from __future__ import annotations

from typing import Any, Callable, Optional, TypedDict

import engine
import scoring

try:
    from langgraph.graph import END as _END
except Exception:  # noqa: BLE001 — graph is optional; reference executor still works
    _END = "__end__"

_NODE_ORDER = ("select", "run_audit", "score", "explain", "record")


class BiasState(TypedDict, total=False):
    model_id: str
    baseline: dict           # {verdicts, overall} — for delta computation
    plan: list               # queue of remaining config dicts {label, params}
    completed: list          # accumulated run records
    explain_backend: str
    explain_model: Optional[str]
    # per-iteration scratch
    current: Optional[dict]
    current_verdicts: Optional[dict]
    current_overall: Optional[dict]
    current_deltas: Optional[list]
    current_explanation: Optional[dict]


# ── nodes (closures over the injected dependencies) ───────────────────────────
def make_nodes(audit_fn: Callable[[str, dict], dict],
               explain_fn: Callable[..., dict],
               record_fn: Optional[Callable[[str, dict], None]] = None) -> dict:
    """Return the five node functions, each `(state) -> partial state update`."""

    def select(state: BiasState) -> dict:
        plan = state.get("plan")
        if not plan:  # guard: wrong-graph input in Studio ('queue' belongs to monitor_graph)
            raise ValueError(
                "bias graph needs a non-empty 'plan' in its input — paste "
                "studio_input.json. (Got a 'queue'? That input is for the "
                "'monitor' graph — switch graphs in the Studio dropdown.)")
        return {"current": plan[0], "plan": plan[1:]}

    def run_audit(state: BiasState) -> dict:
        verdicts = audit_fn(state["model_id"], state["current"])
        return {"current_verdicts": verdicts}

    def score(state: BiasState) -> dict:
        verdicts = state["current_verdicts"]
        overall = scoring.derive_overall(verdicts)
        deltas = engine.run_deltas({"verdicts": verdicts}, state["baseline"])
        return {"current_overall": overall, "current_deltas": deltas}

    def explain(state: BiasState) -> dict:
        expl = explain_fn(state["current_overall"], state["current_verdicts"],
                          state["current_deltas"], state.get("explain_backend", "mock"),
                          state.get("explain_model"))
        return {"current_explanation": expl}

    def record(state: BiasState) -> dict:
        cfg = state["current"]
        rec = {
            "config_label": cfg["label"],
            "params": cfg.get("params", {}),
            "verdicts": state["current_verdicts"],
            "overall": state["current_overall"],
            "explanation": state["current_explanation"],
            "dim_deltas": state["current_deltas"],
        }
        if record_fn:
            record_fn(state["model_id"], rec)
        return {"completed": state["completed"] + [rec],
                "current": None, "current_verdicts": None,
                "current_overall": None, "current_deltas": None,
                "current_explanation": None}

    return {"select": select, "run_audit": run_audit, "score": score,
            "explain": explain, "record": record}


def route(state: BiasState):
    """Branch back to `select` while configs remain in the plan; otherwise end."""
    return "select" if state.get("plan") else _END


# ── the real compiled LangGraph graph ─────────────────────────────────────────
def build_graph(audit_fn, explain_fn, record_fn=None):
    """Wire the same nodes into a real LangGraph StateGraph and compile it."""
    from langgraph.graph import StateGraph, END

    nodes = make_nodes(audit_fn, explain_fn, record_fn)
    g = StateGraph(BiasState)
    for name, fn in nodes.items():
        g.add_node(name, fn)
    g.set_entry_point("select")
    g.add_edge("select", "run_audit")
    g.add_edge("run_audit", "score")
    g.add_edge("score", "explain")
    g.add_edge("explain", "record")
    g.add_conditional_edges("record", route, {"select": "select", END: END})
    return g.compile()


# ── public entry point ────────────────────────────────────────────────────────
def run_plan(model_id: str, baseline: dict, plan: list, *,
             audit_fn: Callable[[str, dict], dict],
             explain_fn: Callable[..., dict],
             record_fn: Optional[Callable[[str, dict], None]] = None,
             explain_backend: str = "mock", explain_model: Optional[str] = None,
             use_langgraph: bool = True) -> list:
    """
    Run the reduce-bias loop over `plan` (a list of config dicts) and return the recorded
    run records in order. Drives the real LangGraph graph by default; the reference executor
    (identical nodes) is used when `use_langgraph=False` or LangGraph isn't installed.
    """
    initial: BiasState = {
        "model_id": model_id, "baseline": baseline, "plan": list(plan),
        "completed": [], "explain_backend": explain_backend, "explain_model": explain_model,
        "current": None, "current_verdicts": None, "current_overall": None,
        "current_deltas": None, "current_explanation": None,
    }

    if use_langgraph:
        try:
            app = build_graph(audit_fn, explain_fn, record_fn)
            final = app.invoke(initial, config={"recursion_limit": 100})
            return final["completed"]
        except ImportError:
            pass  # fall through to the reference executor

    nodes = make_nodes(audit_fn, explain_fn, record_fn)
    state: dict[str, Any] = dict(initial)
    while state["plan"]:
        for name in _NODE_ORDER:
            state.update(nodes[name](state))
    return state["completed"]
