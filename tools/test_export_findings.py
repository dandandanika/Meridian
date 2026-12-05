"""
tools/test_export_findings.py
─────────────────────────────
The rules that keep the published findings honest:
  • mock-backend runs never reach the snapshot;
  • excluded models never reach the main table;
  • a mitigation measured before the latest baseline is flagged.

Run:  python3 -m unittest discover -s tools -p "test_*.py" -v
"""

from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

import export_findings as ef

SCHEMA = """
CREATE TABLE models (id TEXT PRIMARY KEY, name TEXT, provider TEXT, type TEXT);
CREATE TABLE runs (id TEXT, model_id TEXT, config_label TEXT, is_baseline INTEGER,
                   params TEXT, verdicts TEXT, overall TEXT, created_at REAL);
"""


def _run(rid, mid, label, base, ts, backend="openrouter", fairness=100.0, detected=()):
    band = "Low risk" if fairness >= 80 else "Moderate risk"
    return (rid, mid, label, int(base), json.dumps({"backend": backend}), "{}",
            json.dumps({"fairness_number": fairness, "band": band,
                        "detected": list(detected)}), ts)


class TestExportFindings(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        db = Path(self.tmp.name) / "registry.db"
        con = sqlite3.connect(db)
        con.executescript(SCHEMA)
        con.executemany("INSERT INTO models VALUES (?,?,?,?)", [
            ("m1", "Model One", "P", "LLM"), ("m2", "Model Two", "P", "LLM")])
        con.executemany("INSERT INTO runs VALUES (?,?,?,?,?,?,?,?)", [
            _run("r1", "m1", "Baseline", True, 1_000),
            _run("r2", "m1", "Guardrail", False, 2_000),
            _run("r3", "m1", "Monitoring re-test", False, 2_500, backend="mock"),
            _run("r4", "m1", "Baseline", True, 3_000, fairness=75.0, detected=["education"]),
            _run("r5", "m2", "Baseline", True, 1_000),
        ])
        con.commit()
        con.close()
        self.snap = ef.export(db, Path(self.tmp.name) / "snap.json")

    def test_mock_runs_are_dropped(self):
        self.assertEqual(self.snap["mock_runs_dropped"], 1)
        self.assertNotIn("r3", {r["run_id"] for r in self.snap["runs"]})

    def test_latest_baseline_and_stale_mitigation(self):
        row = next(r for r in ef.summarise(self.snap) if r["model_id"] == "m1")
        self.assertEqual(row["latest"]["run_id"], "r4")
        self.assertEqual([e["run_id"] for e in row["earlier"]], ["r1"])
        self.assertTrue(row["best_is_stale"])

    def test_exclusions_leave_the_main_table(self):
        md = ef.render(self.snap, {"m2": "unverified"})
        table, _, excluded = md.partition("## Excluded from the findings")
        self.assertNotIn("Model Two", table)
        self.assertIn("Model Two", excluded)
        self.assertIn("⚠ measured before latest baseline", table)


if __name__ == "__main__":
    unittest.main()
