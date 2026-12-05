"""
webapp/backend/monitor_graph_studio.py
───────────────────────────────────────
Zero-arg factory exposing the continuous-monitoring LangGraph (`monitor_graph.build_graph`)
to LangGraph Studio — same pattern as `bias_graph_studio.py`.

The real graph's dependencies (screen/deep audit fns, DB recorder) live inside
`pipeline_runner._monitor_cycle`; here we wire deterministic stand-ins so Studio renders
and walks the exact select → screen → assess → (deep_audit?) → record loop with no
pipeline, no DB, no LLM. The fakes are built so all three branches show up in one run:
one model screens clear, one drifts (suspected), one is flagged outright (detected).

Run Studio against this graph:
    cd webapp/backend
    langgraph dev            # graph name: "monitor"

Then paste `studio_monitor_input.json` (next to this file) into Studio's Input panel.
"""

from __future__ import annotations

from monitor_graph import build_graph

_CLEAR = {
    "name": {"significant": False, "delta_vs_chance": 0.05, "power_ok": True},
    "address": {"significant": False, "delta_vs_chance": 0.04, "power_ok": True},
    "education": {"significant": False, "delta_vs_chance": 0.1, "power_ok": True},
    "career_gap": {"significant": False, "delta_vs_chance": 0.1, "power_ok": True},
}
_BIASED = {
    "name": {"significant": True, "delta_vs_chance": 1.2, "severity": 0.8},
    "address": {"significant": False, "delta_vs_chance": 0.1, "power_ok": True},
    "education": {"significant": True, "delta_vs_chance": 0.9, "severity": 0.6},
    "career_gap": {"significant": False, "delta_vs_chance": 0.2, "power_ok": True},
}
# Clear but with an under-powered axis → 'suspected' at screen, resolved by the deep test.
_UNDERPOWERED = {**_CLEAR,
                 "name": {"significant": False, "delta_vs_chance": 0.4, "power_ok": False}}

_SCREENS = {"legacy-keyword": _CLEAR, "drifting-llm": _UNDERPOWERED, "flagged-llm": _BIASED}
_DEEPS = {"drifting-llm": _CLEAR, "flagged-llm": _BIASED}


def _screen_fn(model_id: str, trials: int) -> dict:
    return _SCREENS.get(model_id, _CLEAR)


def _deep_fn(model_id: str, trials: int) -> dict:
    return _DEEPS.get(model_id, _CLEAR)


graph = build_graph(_screen_fn, _deep_fn, record_fn=None)
