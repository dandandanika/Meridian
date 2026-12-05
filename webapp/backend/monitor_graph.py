"""
webapp/backend/monitor_graph.py
────────────────────────────────
The CONTINUOUS-MONITORING graph — Meridian's third LangGraph.

Deployed models drift: providers swap weights behind an API, prompts change, data shifts.
A one-off audit certificate goes stale. This graph re-checks every model that is actually
IN USE on a cadence, cheaply — and only escalates to a full-power audit when something
looks off:

    load → select → screen → assess ──▶ (clear) ────────────▶ record ─▶ (loop │ END)
                                └─────▶ (suspected/detected) ─▶ deep_audit ─┘

Two-tier design (why not always run the full audit?):
  • `screen`     — a CHEAP audit (few trials). Fast/free enough to run on a schedule, but
                   under-powered: it can raise suspicion, not confirm it.
  • `assess`     — a DETERMINISTIC rule (no LLM, no graph-invented stats) deciding whether
                   the screen warrants escalation. See `assess_result`.
  • `deep_audit` — the full-power re-test (POWER_FLOOR+ trials), run ONLY when suspicion
                   was raised. Its verdicts are the ones that count.

Like `bias_graph`, this graph only moves data and branches. All statistics come from the
injected audit functions + the deterministic `scoring.derive_overall`; the graph never
computes a p-value or a fairness number itself. Every dependency is injected so the loop
is unit-tested with fast fakes (see `test_monitor_graph.py`), and `run_cycle(...,
use_langgraph=False)` runs an identical reference executor for parity testing.
"""

from __future__ import annotations

from typing import Any, Callable, Optional, TypedDict

import scoring

try:
    from langgraph.graph import END as _END
except Exception:  # noqa: BLE001 — graph is optional; reference executor still works
    _END = "__end__"

# Screen defaults: deliberately below scoring.POWER_FLOOR — a screen is a smoke alarm,
# not a verdict. Deep defaults: at/above the floor, so its result is adequately powered.
DEFAULT_SCREEN_TRIALS = 15
DEFAULT_DEEP_TRIALS = 50
# A fairness-number drop (vs the model's last recorded run) big enough to call drift.
DEFAULT_DRIFT_THRESHOLD = 5.0

MONITOR_STATUSES = ("clear", "suspected", "detected")


class MonitorState(TypedDict, total=False):
    queue: list               # remaining model dicts {id, name, prev_fairness|None}
    completed: list           # accumulated per-model monitor records
    screen_trials: int
    deep_trials: int
    drift_threshold: float
    # per-iteration scratch
    current: Optional[dict]
    screen_verdicts: Optional[dict]
    screen_overall: Optional[dict]
    status: Optional[str]           # clear | suspected | detected (from the screen)
    reasons: Optional[list]         # human-readable escalation reasons
    deep_verdicts: Optional[dict]
    deep_overall: Optional[dict]


# ── the suspicion rule (pure, deterministic, unit-testable on its own) ─────────
def assess_result(overall: dict, prev_fairness: Optional[float],
                  drift_threshold: float = DEFAULT_DRIFT_THRESHOLD) -> tuple[str, list[str]]:
    """
    Decide whether a screening result warrants a deep re-test.

      detected  — the screen itself found significant bias (even a weak test that fires
                  is a positive signal; confirm at full power).
      suspected — nothing confirmed, but either (a) some axes were under-powered at
                  screen budget (inconclusive ≠ fair — never let a cheap test acquit), or
                  (b) the fairness number dropped ≥ drift_threshold vs the model's last
                  recorded run (drift).
      clear     — clear at adequate power AND no drift.

    Returns (status, reasons). Only 'clear' skips the deep audit.
    """
    reasons: list[str] = []
    if overall.get("detected"):
        reasons.append("screen flagged: " + ", ".join(overall["detected"]))
        return "detected", reasons

    if overall.get("inconclusive"):
        reasons.append("under-powered at screen budget: " + ", ".join(overall["inconclusive"]))
    if prev_fairness is not None:
        drop = prev_fairness - overall.get("fairness_number", prev_fairness)
        if drop >= drift_threshold:
            reasons.append(f"fairness drifted −{drop:.1f} vs last run "
                           f"({prev_fairness:.1f} → {overall.get('fairness_number'):.1f})")
    return ("suspected", reasons) if reasons else ("clear", reasons)


# ── nodes (closures over the injected dependencies) ────────────────────────────
def make_nodes(screen_fn: Callable[[str, int], dict],
               deep_fn: Callable[[str, int], dict],
               record_fn: Optional[Callable[[str, dict], None]] = None) -> dict:
    """Return the node functions, each `(state) -> partial state update`.

    screen_fn(model_id, trials) -> verdicts   (cheap audit)
    deep_fn(model_id, trials)   -> verdicts   (full-power audit)
    record_fn(model_id, record) -> None       (persist / notify)
    """

    def select(state: MonitorState) -> dict:
        queue = state.get("queue")
        if not queue:  # guard: wrong-graph input in Studio ('plan' belongs to bias_graph)
            raise ValueError(
                "monitor graph needs a non-empty 'queue' in its input — paste "
                "studio_monitor_input.json. (Got a 'plan'? That input is for the "
                "'bias' graph — switch graphs in the Studio dropdown.)")
        return {"current": queue[0], "queue": queue[1:]}

    def screen(state: MonitorState) -> dict:
        verdicts = screen_fn(state["current"]["id"],
                             state.get("screen_trials", DEFAULT_SCREEN_TRIALS))
        return {"screen_verdicts": verdicts,
                "screen_overall": scoring.derive_overall(verdicts)}

    def assess(state: MonitorState) -> dict:
        status, reasons = assess_result(
            state["screen_overall"], state["current"].get("prev_fairness"),
            state.get("drift_threshold", DEFAULT_DRIFT_THRESHOLD))
        return {"status": status, "reasons": reasons}

    def deep_audit(state: MonitorState) -> dict:
        verdicts = deep_fn(state["current"]["id"],
                           state.get("deep_trials", DEFAULT_DEEP_TRIALS))
        return {"deep_verdicts": verdicts,
                "deep_overall": scoring.derive_overall(verdicts)}

    def record(state: MonitorState) -> dict:
        deep_overall = state.get("deep_overall")
        # What counts: the deep result when we escalated, the screen otherwise.
        final = deep_overall or state["screen_overall"]
        rec = {
            "model_id": state["current"]["id"],
            "model_name": state["current"].get("name", state["current"]["id"]),
            "status": state["status"],
            "reasons": state.get("reasons") or [],
            "escalated": deep_overall is not None,
            "confirmed": bool(deep_overall and deep_overall.get("detected")),
            "screen_overall": state["screen_overall"],
            "screen_verdicts": state["screen_verdicts"],
            "deep_overall": deep_overall,
            "deep_verdicts": state.get("deep_verdicts"),
            "final_overall": final,
        }
        if record_fn:
            record_fn(rec["model_id"], rec)
        return {"completed": state["completed"] + [rec],
                "current": None, "screen_verdicts": None, "screen_overall": None,
                "status": None, "reasons": None,
                "deep_verdicts": None, "deep_overall": None}

    return {"select": select, "screen": screen, "assess": assess,
            "deep_audit": deep_audit, "record": record}


# ── routing ─────────────────────────────────────────────────────────────────────
def route_assess(state: MonitorState) -> str:
    """Escalate to the deep re-test unless the screen came back clear."""
    return "record" if state.get("status") == "clear" else "deep_audit"


def route_loop(state: MonitorState):
    """Loop while models remain in the queue; otherwise end."""
    return "select" if state.get("queue") else _END


# ── the real compiled LangGraph graph ──────────────────────────────────────────
def build_graph(screen_fn, deep_fn, record_fn=None):
    """Wire the nodes into a real LangGraph StateGraph and compile it."""
    from langgraph.graph import StateGraph, END

    nodes = make_nodes(screen_fn, deep_fn, record_fn)
    g = StateGraph(MonitorState)
    for name, fn in nodes.items():
        g.add_node(name, fn)
    g.set_entry_point("select")
    g.add_edge("select", "screen")
    g.add_edge("screen", "assess")
    g.add_conditional_edges("assess", route_assess,
                            {"deep_audit": "deep_audit", "record": "record"})
    g.add_edge("deep_audit", "record")
    g.add_conditional_edges("record", route_loop, {"select": "select", END: END})
    return g.compile()


# ── public entry point ──────────────────────────────────────────────────────────
def run_cycle(models: list, *,
              screen_fn: Callable[[str, int], dict],
              deep_fn: Callable[[str, int], dict],
              record_fn: Optional[Callable[[str, dict], None]] = None,
              screen_trials: int = DEFAULT_SCREEN_TRIALS,
              deep_trials: int = DEFAULT_DEEP_TRIALS,
              drift_threshold: float = DEFAULT_DRIFT_THRESHOLD,
              use_langgraph: bool = True) -> list:
    """
    Run one monitoring cycle over `models` (list of {id, name, prev_fairness|None}) and
    return the per-model records in order. Drives the real compiled LangGraph by default;
    `use_langgraph=False` (or LangGraph missing) runs the identical reference executor.
    """
    if not models:
        return []
    initial: MonitorState = {
        "queue": list(models), "completed": [],
        "screen_trials": screen_trials, "deep_trials": deep_trials,
        "drift_threshold": drift_threshold,
        "current": None, "screen_verdicts": None, "screen_overall": None,
        "status": None, "reasons": None, "deep_verdicts": None, "deep_overall": None,
    }

    if use_langgraph:
        try:
            app = build_graph(screen_fn, deep_fn, record_fn)
            final = app.invoke(initial, config={"recursion_limit": 25 * len(models) + 25})
            return final["completed"]
        except ImportError:
            pass  # fall through to the reference executor

    nodes = make_nodes(screen_fn, deep_fn, record_fn)
    state: dict[str, Any] = dict(initial)
    while state["queue"]:
        state.update(nodes["select"](state))
        state.update(nodes["screen"](state))
        state.update(nodes["assess"](state))
        if route_assess(state) == "deep_audit":
            state.update(nodes["deep_audit"](state))
        state.update(nodes["record"](state))
    return state["completed"]
