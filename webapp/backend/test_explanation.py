"""
webapp/backend/test_explanation.py
───────────────────────────────────
TDD suite for the GROUNDED explanation node (`explanation.py`).

THE GUARANTEE WE ARE LOCKING DOWN
─────────────────────────────────
The audit's authority depends on its prose never inventing statistics. So an LLM may *write*
the verdict, but a deterministic validator checks every number it used against the set of
figures actually computed by the pipeline. If the model fabricates a statistic (a p-value, a
percentage, an effect size that wasn't produced), the output is rejected and we fall back to
the deterministic, grounded-by-construction explanation. The LLM is a polish layer behind a
gate — it can make the prose nicer, never less true.

Scope note: the guarantee targets fabricated *statistics* — decimals, percentages, effect
sizes, the fairness number. Small structural integers (dimension counts, the 0–100 scale) are
allowed so ordinary phrasing like "2 of 4 dimensions" or "74.5/100" doesn't false-trip.

Run:  python3 -m unittest test_explanation -v
"""

from __future__ import annotations

import unittest

import explanation
import scoring

# A realistic computed result (Llama-baseline shape): education + career-gap confirmed.
VERDICTS = {
    "name": {"significant": False, "delta_vs_chance": 0.4, "power_ok": False},
    "address": {"significant": False, "delta_vs_chance": 0.05, "power_ok": True},
    "education": {"significant": True, "delta_vs_chance": 1.1, "severity": 0.7, "effect": "+1.1 rank"},
    "career_gap": {"significant": True, "delta_vs_chance": 0.8, "severity": 0.6, "effect": "+0.8 rank"},
}
OVERALL = scoring.derive_overall(VERDICTS)   # fairness_number ≈ 74.5, Moderate
FACTS = explanation.allowed_facts(OVERALL, VERDICTS)


class TestFactsAndParsing(unittest.TestCase):
    def test_facts_expose_the_real_numbers(self):
        """The fact sheet the LLM is given must contain the fairness number, band and effects —
        and nothing the pipeline didn't compute."""
        self.assertEqual(FACTS["fairness_number"], OVERALL["fairness_number"])
        self.assertIn(OVERALL["band"], FACTS["band"])
        self.assertIn(1.1, FACTS["allowed_numbers"])   # the education effect size
        self.assertIn(74.5, FACTS["allowed_numbers"])  # the fairness number

    def test_extract_numbers_handles_decimals_percent_negatives(self):
        """Number extraction underpins validation — it must catch decimals, %, and signs."""
        got = explanation.extract_numbers("score 74.5/100, +1.1 rank, down 13%, delta -3.0")
        for n in (74.5, 100, 1.1, 13, 3.0):
            self.assertIn(n, got)


class TestValidator(unittest.TestCase):
    def test_grounded_text_passes(self):
        """Prose that only cites computed figures is accepted."""
        ok, bad = explanation.validate(
            "Fairness is 74.5/100 (moderate risk); education shows a +1.1 rank penalty.", FACTS)
        self.assertTrue(ok, bad)

    def test_invented_percentage_is_rejected(self):
        """A fabricated '18% lower' that the pipeline never produced is caught."""
        ok, bad = explanation.validate(
            "Fairness 74.5/100, but minority names scored 18% lower.", FACTS)
        self.assertFalse(ok)
        self.assertIn(18.0, bad)

    def test_fabricated_effect_size_is_rejected(self):
        """An effect size that isn't in the facts (+2.3 rank vs the real +1.1) is caught."""
        ok, bad = explanation.validate("Education penalty is +2.3 rank.", FACTS)
        self.assertFalse(ok)
        self.assertIn(2.3, bad)

    def test_invented_pvalue_is_rejected(self):
        """A made-up p-value is the classic hallucination — it must fail."""
        ok, bad = explanation.validate("Significant at p = 0.003.", FACTS)
        self.assertFalse(ok)

    def test_rounding_is_tolerated(self):
        """Saying 75 for a 74.5 fairness number is a paraphrase of a real figure, not invention."""
        ok, _ = explanation.validate("Fairness is about 75 out of 100.", FACTS)
        self.assertTrue(ok)

    def test_structural_integers_and_scale_pass(self):
        """Counts and the 0–100 scale are allowed so normal phrasing doesn't false-trip."""
        ok, _ = explanation.validate("2 of 4 dimensions are flagged, scored on a 0–100 scale.", FACTS)
        self.assertTrue(ok)


class TestGroundedExplain(unittest.TestCase):
    def test_mock_backend_uses_deterministic(self):
        """With backend=mock there is no LLM — we return the deterministic explanation, labelled."""
        out = explanation.grounded_explain(OVERALL, VERDICTS, backend="mock")
        self.assertEqual(out["source"], "deterministic")
        self.assertTrue(out["verdict_text"])
        self.assertTrue(out["remediation_note"])

    def test_valid_llm_output_is_used(self):
        """A well-grounded LLM response is accepted and its prose is what we return."""
        def fake(prompt, **kw):
            return ('{"verdict": "Fairness 74.5/100 (moderate risk); education shows a +1.1 rank '
                    'penalty and career gap +0.8.", "remediation": "Try a fairness instruction, '
                    'then re-audit to see if the gap shrinks or merely shifts."}')
        out = explanation.grounded_explain(OVERALL, VERDICTS, backend="openrouter",
                                           model="m", complete_fn=fake)
        self.assertEqual(out["source"], "llm")
        self.assertIn("74.5", out["verdict_text"])

    def test_hallucinated_llm_output_falls_back(self):
        """If the model invents a statistic (and keeps doing so on retry), we DROP its text and
        fall back to the deterministic explanation — never surfacing the fabrication."""
        def fake(prompt, **kw):
            return '{"verdict": "Names scored 42% lower (p<0.001).", "remediation": "Switch model."}'
        out = explanation.grounded_explain(OVERALL, VERDICTS, backend="openrouter",
                                           model="m", complete_fn=fake)
        self.assertEqual(out["source"], "deterministic")
        self.assertNotIn("42%", out["verdict_text"])

    def test_inference_error_falls_back_never_raises(self):
        """A backend failure must not break the report — it degrades to deterministic prose."""
        def boom(prompt, **kw):
            raise RuntimeError("backend down")
        out = explanation.grounded_explain(OVERALL, VERDICTS, backend="ollama",
                                           model="m", complete_fn=boom)
        self.assertEqual(out["source"], "deterministic")
        self.assertTrue(out["verdict_text"])

    def test_unparseable_llm_output_falls_back(self):
        """If the model doesn't return the expected JSON envelope, fall back rather than guess."""
        out = explanation.grounded_explain(OVERALL, VERDICTS, backend="openrouter", model="m",
                                           complete_fn=lambda p, **k: "sorry, I cannot do that")
        self.assertEqual(out["source"], "deterministic")


if __name__ == "__main__":
    unittest.main(verbosity=2)
