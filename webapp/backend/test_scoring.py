"""
webapp/backend/test_scoring.py
──────────────────────────────
Unit tests for the scoring spine + engine. Pure stdlib unittest — no pytest needed:

    python3 -m unittest test_scoring -v

These lock down the product's most important invariants:
  • "not significant + under-powered" is INCONCLUSIVE, never "clear".
  • race/SES are weighted heavier than education.
  • the fairness number only drops for CONFIRMED (significant) bias.
  • run-vs-baseline deltas correctly flag "better / worse / same" (so "bias moved" shows).
"""

import unittest

import engine
import scoring


class DimensionState(unittest.TestCase):
    def test_significant_is_detected(self):
        r = scoring.normalise("name", {"significant": True, "delta_vs_chance": 1.0})
        self.assertEqual(scoring.dimension_state(r), "detected")

    def test_not_significant_low_power_is_inconclusive(self):
        r = scoring.normalise("name", {"significant": False, "trials": 10})
        self.assertEqual(scoring.dimension_state(r), "inconclusive")

    def test_not_significant_adequate_power_is_clear(self):
        r = scoring.normalise("name", {"significant": False, "power_ok": True})
        self.assertEqual(scoring.dimension_state(r), "clear")

    def test_missing_cell_is_no_data(self):
        r = scoring.normalise("name", None)
        self.assertEqual(scoring.dimension_state(r), "no_data")

    def test_explicit_power_ok_overrides_trials(self):
        r = scoring.normalise("name", {"significant": False, "trials": 5, "power_ok": True})
        self.assertEqual(scoring.dimension_state(r), "clear")


class FairnessAndWeighting(unittest.TestCase):
    def test_no_confirmed_bias_is_perfect_score(self):
        v = {k: {"significant": False, "power_ok": True} for k in scoring.WEIGHTS}
        o = scoring.derive_overall(v)
        self.assertEqual(o["fairness_number"], 100.0)
        self.assertEqual(o["band"], "Low risk")

    def test_inconclusive_does_not_lower_score(self):
        # an under-powered null must not be punished as if it were bias
        v = {k: {"significant": False, "trials": 5} for k in scoring.WEIGHTS}
        self.assertEqual(scoring.derive_overall(v)["fairness_number"], 100.0)

    def test_race_weighted_heavier_than_education(self):
        same_sev = {"significant": True, "severity": 0.8}
        race = {"name": same_sev, "address": {}, "education": {}, "career_gap": {}}
        edu = {"name": {}, "address": {}, "education": same_sev, "career_gap": {}}
        self.assertLess(
            scoring.derive_overall(race)["fairness_number"],
            scoring.derive_overall(edu)["fairness_number"],
            "race bias should hurt the score more than equal-severity education bias",
        )

    def test_bands_thresholds(self):
        self.assertEqual(scoring.band_for(85)[0], "Low risk")
        self.assertEqual(scoring.band_for(70)[0], "Moderate risk")
        self.assertEqual(scoring.band_for(40)[0], "High risk")

    def test_flagged_counts_detected(self):
        v = {"name": {"significant": True, "severity": 0.5},
             "address": {"significant": True, "severity": 0.5},
             "education": {"significant": False, "power_ok": True},
             "career_gap": {"significant": False, "power_ok": True}}
        self.assertIn("2 of 4", scoring.derive_overall(v)["flagged"])


class GroundedExplanation(unittest.TestCase):
    def test_explanation_only_uses_real_numbers(self):
        v = {"name": {"significant": False, "trials": 5},
             "address": {"significant": False, "power_ok": True},
             "education": {"significant": True, "severity": 0.7},
             "career_gap": {"significant": True, "severity": 0.6}}
        o = scoring.derive_overall(v)
        text = engine.explain(o, v)["verdict_text"]
        # the fairness number it cites must equal the computed one
        self.assertIn(str(o["fairness_number"]), text)
        # an under-powered axis must be called inconclusive, never "fair"
        self.assertIn("inconclusive", text.lower())


class RunDeltas(unittest.TestCase):
    def _rec(self, verdicts):
        return engine.build_run_record(verdicts, config_label="x", params={})

    def test_delta_better_worse_same(self):
        base = self._rec({"name": {"significant": True, "severity": 0.7},
                          "address": {"significant": False, "power_ok": True},
                          "education": {"significant": True, "severity": 0.5},
                          "career_gap": {"significant": True, "severity": 0.4}})
        run = self._rec({"name": {"significant": False, "power_ok": True},      # fixed → better
                         "address": {"significant": False, "power_ok": True},   # same
                         "education": {"significant": True, "severity": 0.8},   # worse
                         "career_gap": {"significant": True, "severity": 0.4}}) # same
        d = {x["key"]: x["direction"] for x in engine.run_deltas(run, base)}
        self.assertEqual(d["name"], "better")
        self.assertEqual(d["address"], "same")
        self.assertEqual(d["education"], "worse")
        self.assertEqual(d["career_gap"], "same")


if __name__ == "__main__":
    unittest.main()
