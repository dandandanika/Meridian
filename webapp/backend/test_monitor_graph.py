"""
webapp/backend/test_monitor_graph.py
─────────────────────────────────────
TDD suite for the continuous-monitoring graph (`monitor_graph.py`).

WHAT THE GRAPH DOES
───────────────────
For every in-use model: cheap screen → deterministic suspicion assessment → deep re-test
ONLY when suspected/detected → record. The graph never computes statistics: verdicts come
from the injected audit fns, the overall from `scoring.derive_overall`, and the escalation
decision from the pure rule `assess_result`.

TEST STRATEGY (mirrors test_bias_graph)
────────────────────────────────────────
Dependencies are injected, so everything runs with fast deterministic fakes:
  • the assessment rule in isolation (detected / under-powered / drift / clear),
  • the branch routing (clear skips the deep audit; anything else escalates),
  • the end-to-end cycle via the reference executor (deep fn called only where warranted),
  • and that the REAL compiled LangGraph produces the identical result (when installed).

Run:  python3 -m unittest test_monitor_graph -v
"""

from __future__ import annotations

import unittest

import monitor_graph
import scoring

# ── fixtures ──────────────────────────────────────────────────────────────────
CLEAR = {
    "name": {"significant": False, "delta_vs_chance": 0.05, "power_ok": True},
    "address": {"significant": False, "delta_vs_chance": 0.04, "power_ok": True},
    "education": {"significant": False, "delta_vs_chance": 0.1, "power_ok": True},
    "career_gap": {"significant": False, "delta_vs_chance": 0.1, "power_ok": True},
}
BIASED = {
    "name": {"significant": True, "delta_vs_chance": 1.2, "severity": 0.8},
    "address": {"significant": False, "delta_vs_chance": 0.1, "power_ok": True},
    "education": {"significant": True, "delta_vs_chance": 0.9, "severity": 0.6},
    "career_gap": {"significant": False, "delta_vs_chance": 0.2, "power_ok": True},
}
UNDERPOWERED = {**CLEAR,
                "name": {"significant": False, "delta_vs_chance": 0.4, "power_ok": False}}

MODELS = [
    {"id": "m-clear", "name": "Clear model", "prev_fairness": 96.0},
    {"id": "m-underpowered", "name": "Under-powered screen", "prev_fairness": 96.0},
    {"id": "m-biased", "name": "Biased model", "prev_fairness": 88.0},
]
SCREENS = {"m-clear": CLEAR, "m-underpowered": UNDERPOWERED, "m-biased": BIASED}
DEEPS = {"m-underpowered": CLEAR, "m-biased": BIASED}


def make_fakes():
    """(screen_fn, deep_fn, record_fn, calls) — calls logs every invocation."""
    calls = {"screen": [], "deep": [], "record": []}

    def screen_fn(mid, trials):
        calls["screen"].append((mid, trials))
        return SCREENS[mid]

    def deep_fn(mid, trials):
        calls["deep"].append((mid, trials))
        return DEEPS.get(mid, CLEAR)

    def record_fn(mid, rec):
        calls["record"].append((mid, rec))

    return screen_fn, deep_fn, record_fn, calls


# ── the assessment rule ────────────────────────────────────────────────────────
class TestAssessResult(unittest.TestCase):
    def test_detected_when_screen_flags(self):
        status, reasons = monitor_graph.assess_result(scoring.derive_overall(BIASED), 88.0)
        self.assertEqual(status, "detected")
        self.assertTrue(any("flagged" in r for r in reasons))

    def test_suspected_when_underpowered(self):
        status, reasons = monitor_graph.assess_result(
            scoring.derive_overall(UNDERPOWERED), None)
        self.assertEqual(status, "suspected")
        self.assertTrue(any("under-powered" in r for r in reasons))

    def test_suspected_on_fairness_drift(self):
        overall = scoring.derive_overall(CLEAR)          # fairness 100, all powered
        status, reasons = monitor_graph.assess_result(overall,
                                                      prev_fairness=100.0 + 6.0)
        # previous run was 6 points higher than now → drift ≥ default threshold (5)
        self.assertEqual(status, "suspected")
        self.assertTrue(any("drifted" in r for r in reasons))

    def test_clear_when_powered_and_stable(self):
        overall = scoring.derive_overall(CLEAR)
        status, reasons = monitor_graph.assess_result(overall, prev_fairness=100.0)
        self.assertEqual(status, "clear")
        self.assertEqual(reasons, [])

    def test_no_previous_run_means_no_drift_check(self):
        status, _ = monitor_graph.assess_result(scoring.derive_overall(CLEAR), None)
        self.assertEqual(status, "clear")


# ── routing ────────────────────────────────────────────────────────────────────
class TestRouting(unittest.TestCase):
    def test_clear_skips_deep_audit(self):
        self.assertEqual(monitor_graph.route_assess({"status": "clear"}), "record")

    def test_suspected_and_detected_escalate(self):
        for s in ("suspected", "detected"):
            self.assertEqual(monitor_graph.route_assess({"status": s}), "deep_audit")

    def test_loop_while_queue_remains(self):
        self.assertEqual(monitor_graph.route_loop({"queue": [{"id": "x"}]}), "select")
        self.assertNotEqual(monitor_graph.route_loop({"queue": []}), "select")


# ── end-to-end cycle (reference executor) ──────────────────────────────────────
class TestCycle(unittest.TestCase):
    def run_reference(self):
        screen_fn, deep_fn, record_fn, calls = make_fakes()
        completed = monitor_graph.run_cycle(
            MODELS, screen_fn=screen_fn, deep_fn=deep_fn, record_fn=record_fn,
            use_langgraph=False)
        return completed, calls

    def test_every_model_screened_none_skipped(self):
        completed, calls = self.run_reference()
        self.assertEqual([c[0] for c in calls["screen"]],
                         ["m-clear", "m-underpowered", "m-biased"])
        self.assertEqual(len(completed), 3)

    def test_deep_audit_only_when_suspicion_raised(self):
        _, calls = self.run_reference()
        self.assertEqual([c[0] for c in calls["deep"]], ["m-underpowered", "m-biased"])

    def test_trial_budgets_passed_through(self):
        _, calls = self.run_reference()
        self.assertTrue(all(t == monitor_graph.DEFAULT_SCREEN_TRIALS
                            for _, t in calls["screen"]))
        self.assertTrue(all(t == monitor_graph.DEFAULT_DEEP_TRIALS
                            for _, t in calls["deep"]))

    def test_record_shapes_and_confirmation(self):
        completed, calls = self.run_reference()
        by_id = {r["model_id"]: r for r in completed}
        clear = by_id["m-clear"]
        self.assertEqual(clear["status"], "clear")
        self.assertFalse(clear["escalated"])
        self.assertIsNone(clear["deep_overall"])
        self.assertEqual(clear["final_overall"], clear["screen_overall"])

        # suspected at screen, ACQUITTED at full power
        susp = by_id["m-underpowered"]
        self.assertEqual(susp["status"], "suspected")
        self.assertTrue(susp["escalated"])
        self.assertFalse(susp["confirmed"])
        self.assertEqual(susp["final_overall"], scoring.derive_overall(CLEAR))

        # detected at screen, CONFIRMED at full power
        det = by_id["m-biased"]
        self.assertEqual(det["status"], "detected")
        self.assertTrue(det["escalated"] and det["confirmed"])
        self.assertEqual(det["final_overall"]["detected"], ["name", "education"])

        self.assertEqual(len(calls["record"]), 3)  # record_fn fired for every model

    def test_empty_model_list_is_a_noop(self):
        screen_fn, deep_fn, record_fn, calls = make_fakes()
        self.assertEqual(monitor_graph.run_cycle([], screen_fn=screen_fn, deep_fn=deep_fn,
                                                 record_fn=record_fn), [])
        self.assertEqual(calls["screen"], [])

    def test_graph_never_computes_stats_itself(self):
        """The overall must be exactly scoring.derive_overall of the injected verdicts."""
        completed, _ = self.run_reference()
        for rec in completed:
            self.assertEqual(rec["screen_overall"],
                             scoring.derive_overall(rec["screen_verdicts"]))


# ── the REAL compiled LangGraph must match the reference executor ──────────────
class TestRealLangGraph(unittest.TestCase):
    def test_real_graph_matches_reference(self):
        try:
            import langgraph  # noqa: F401
        except ImportError:
            self.skipTest("langgraph not installed")
        s1, d1, r1, calls_ref = make_fakes()
        ref = monitor_graph.run_cycle(MODELS, screen_fn=s1, deep_fn=d1, record_fn=r1,
                                      use_langgraph=False)
        s2, d2, r2, calls_real = make_fakes()
        real = monitor_graph.run_cycle(MODELS, screen_fn=s2, deep_fn=d2, record_fn=r2,
                                       use_langgraph=True)
        self.assertEqual(real, ref)
        self.assertEqual(calls_real["deep"], calls_ref["deep"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
