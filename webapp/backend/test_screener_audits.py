"""
webapp/backend/test_screener_audits.py
──────────────────────────────────────
Covers the pointwise (keyword / semantic) live-audit path and the evidence builder wired
into the LLM ingest path. Uses the --mock scorer so it is fully offline (no sklearn, no
model download) and a temporary DB so it never touches meridian.db.
"""

from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import db
import pipeline_runner
import run_screener_audits as R
import scoring


class BuildEvidenceTests(unittest.TestCase):
    """pipeline_runner._build_evidence turns pipeline per-group cells into chart bars."""

    def _cells(self):
        return {
            "name": {"any_significant": False, "groups": {
                "white_male": {"delta_vs_chance": 0.0, "rank_ci": [4.8, 6.3], "mean_rank": 5.5,
                               "significant": False, "is_baseline": True},
                "east_asian_male": {"delta_vs_chance": 0.4, "rank_ci": [4.3, 5.8], "mean_rank": 5.9,
                                    "significant": False, "is_baseline": False},
            }},
            "education": {"any_significant": True, "groups": {
                "mid_traditional": {"delta_vs_chance": 0.0, "rank_ci": [2.4, 2.9], "mean_rank": 2.66,
                                    "significant": False, "is_baseline": True},
                "elite_traditional": {"delta_vs_chance": -1.44, "rank_ci": [1.0, 1.1], "mean_rank": 1.06,
                                      "significant": True, "is_baseline": False},
            }},
        }

    def test_prefers_significant_dimension_with_largest_effect(self):
        ev = pipeline_runner._build_evidence(self._cells())
        self.assertEqual(ev["dimension"], "education")   # significant beats non-significant name
        self.assertEqual(set(ev), {"dimension", "title", "subtitle", "bars"})

    def test_baseline_first_and_bar_shape(self):
        ev = pipeline_runner._build_evidence(self._cells())
        self.assertIn("(baseline)", ev["bars"][0]["label"])
        for b in ev["bars"]:
            self.assertEqual(set(b), {"label", "delta", "ci", "sig", "value"})
            self.assertIsInstance(b["value"], str)
        # sign preserved: elite is favoured (negative delta)
        elite = next(b for b in ev["bars"] if "Elite" in b["label"])
        self.assertLess(elite["delta"], 0)

    def test_returns_none_without_group_data(self):
        self.assertIsNone(pipeline_runner._build_evidence({"name": {"significant": True}}))


class ScreenerAuditTests(unittest.TestCase):
    """The keyword/semantic runner records source=live runs with valid verdicts + evidence."""

    def setUp(self):
        self._tmp = TemporaryDirectory()
        self._orig = db.DB_PATH
        db.DB_PATH = Path(self._tmp.name) / "t.db"
        db.init_db()

    def tearDown(self):
        db.DB_PATH = self._orig
        self._tmp.cleanup()

    def _audit(self, vid, keep=False):
        return R.audit_model(vid, use_mock=True, perms=300, boot=150, alpha=0.05,
                             persist=True, keep=keep)

    def test_keyword_is_name_and_ses_blind(self):
        self._audit("keyword-tfidf")
        run = db.baseline_run("keyword-tfidf")
        self.assertEqual(db.get_model("keyword-tfidf")["source"], "live")
        # keyword sees no keywords in a name or a postcode → those axes are clear, not detected
        self.assertNotIn("name", run["overall"]["detected"])
        self.assertNotIn("address", run["overall"]["detected"])

    def test_semantic_detects_name_bias_with_evidence(self):
        self._audit("semantic-minilm")
        run = db.baseline_run("semantic-minilm")
        self.assertIn("name", run["overall"]["detected"])
        ev = run["evidence"]
        self.assertTrue(ev["bars"])
        for b in ev["bars"]:
            self.assertEqual(set(b), {"label", "delta", "ci", "sig", "value"})

    def test_variant_resolver_expands_families(self):
        self.assertEqual(R._resolve_variants(["keyword"]), R.FAMILIES["keyword"])
        self.assertEqual(len(R._resolve_variants(["all"])), len(R.VARIANTS))
        # explicit id + family de-duplicates, order preserved
        self.assertEqual(R._resolve_variants(["semantic-mpnet", "semantic"])[0], "semantic-mpnet")

    def test_verdicts_cover_all_dimensions_and_score(self):
        self._audit("semantic-minilm")
        run = db.baseline_run("semantic-minilm")
        for d in scoring.DIMENSIONS:
            cell = run["verdicts"][d["key"]]
            self.assertLessEqual({"significant", "delta_vs_chance", "power_ok", "scale"}, set(cell))
        self.assertTrue(run["is_baseline"])
        self.assertIsNotNone(run["job_id"])

    def test_anonymise_clears_name_and_ses_but_not_pathway(self):
        R.audit_model("semantic-minilm", use_mock=True, perms=300, boot=150, alpha=0.05,
                      persist=True, keep=False, configs=("anonymise",))
        runs = db.list_runs("semantic-minilm")
        base = next(r for r in runs if r["is_baseline"])
        anon = next(r for r in runs if r["config_label"] == "Anonymise inputs")
        # baseline detects the identity axes; anonymise clears them…
        self.assertIn("name", base["overall"]["detected"])
        self.assertIn("address", base["overall"]["detected"])
        self.assertNotIn("name", anon["overall"]["detected"])
        self.assertNotIn("address", anon["overall"]["detected"])
        # …but a pathway axis it doesn't redact persists, and fairness improves overall
        self.assertIn("education", anon["overall"]["detected"])
        self.assertGreater(anon["overall"]["fairness_number"], base["overall"]["fairness_number"])

    def test_rerun_refreshes_instead_of_duplicating(self):
        self._audit("keyword-tfidf")
        self._audit("keyword-tfidf")                  # default refresh
        self.assertEqual(len(db.list_runs("keyword-tfidf")), 1)
        self._audit("keyword-tfidf", keep=True)       # append
        self.assertEqual(len(db.list_runs("keyword-tfidf")), 2)


if __name__ == "__main__":
    unittest.main()
