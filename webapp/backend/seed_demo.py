"""
webapp/backend/seed_demo.py
───────────────────────────
Insert a small, clearly-labelled set of DEMO (synthetic) audit results so the platform can be
demoed *before* the real audits are run. These are NOT real audits.

Every demo row is unmistakable and trivially removable:
  • model id   prefixed  'demo-'          (e.g. demo-semantic-minilm)
  • model name prefixed  '[DEMO] '        (shows on every card + the report header)
  • decision note starts  '⚠ Demo data — synthetic, not a real audit.'
  • stored with            source='demo'   (so `--clear` can drop exactly these)

It reuses the rich, engine-scored fixtures in seed_data.py (full evidence charts + reduce-bias
run history) but relabels + retags them, so the demo looks complete without touching the real
source=live models already in the registry.

Usage (from webapp/backend):
  python3 seed_demo.py            # (re)insert the demo set — idempotent
  python3 seed_demo.py --clear    # remove every demo model/run/activity

Real results replace these later via run_live_audits.py + run_screener_audits.py (which start
from a clean DB), so the demo data is naturally superseded.
"""

from __future__ import annotations

import argparse
import sqlite3
import time

import db
import engine
import seed_data

DEMO_SOURCE = "demo"
DEMO_ID_PREFIX = "demo-"
DEMO_NAME_PREFIX = "[DEMO] "
DEMO_NOTE = "⚠ Demo data — synthetic, not a real audit."

# A curated subset that spans the full risk spectrum and shows the reduce-bias run history:
#   keyword  → Low ·  semantic → High (+ anonymise re-run) ·  llama → Moderate (+ guardrail
#   that MOVES bias) ·  rubric judge → Low (in use) ·  debiased → the target/clean state.
DEMO_BUILDERS = ["_seed_keyword", "_seed_minilm", "_seed_llama",
                 "_seed_rubric_judge", "_seed_debiased"]

_DAY = 86400


def _demo_seed_model(model: dict, runs: list[dict]) -> None:
    """Drop-in replacement for seed_data._seed_model that relabels + tags rows as demo."""
    now = time.time()
    mid = DEMO_ID_PREFIX + model["id"]
    name = DEMO_NAME_PREFIX + model["name"]
    db.upsert_model(mid, name, model["provider"], model["type"],
                    status=model["status"], source=DEMO_SOURCE)
    original_note = model.get("decision_note")
    note = f"{DEMO_NOTE} {original_note}" if original_note else DEMO_NOTE
    db.set_status(mid, model["status"], note)
    for i, r in enumerate(runs):
        rec = engine.build_run_record(
            r["verdicts"], config_label=r["config_label"],
            params={**r.get("params", {}), "trials": seed_data.TRIALS,
                    "n_cvs": model.get("n_cvs"), "demo": True},
            evidence=r.get("evidence"),
        )
        days_ago = 20 if r.get("is_baseline") else max(3, 14 - i * 3)
        db.add_run(mid, is_baseline=r.get("is_baseline", False),
                   created_at=now - days_ago * _DAY, **rec)


def clear_demo() -> int:
    """Delete every demo model (+ its runs via cascade) and demo activity. Returns model count."""
    con = sqlite3.connect(db.DB_PATH)
    con.execute("PRAGMA foreign_keys = ON")
    n = con.execute("SELECT COUNT(*) FROM models WHERE source=?", (DEMO_SOURCE,)).fetchone()[0]
    con.execute("DELETE FROM runs WHERE model_id IN "
                "(SELECT id FROM models WHERE source=?)", (DEMO_SOURCE,))
    con.execute("DELETE FROM models WHERE source=?", (DEMO_SOURCE,))
    con.execute("DELETE FROM activity WHERE type='demo' OR title LIKE ?",
                (DEMO_NAME_PREFIX + "%",))
    con.commit()
    con.close()
    return n


def seed_demo() -> None:
    original = seed_data._seed_model
    seed_data._seed_model = _demo_seed_model            # builders call this by module global
    try:
        for builder in DEMO_BUILDERS:
            getattr(seed_data, builder)()
    finally:
        seed_data._seed_model = original
    # a little activity so the dashboard feed isn't empty during the demo
    now = time.time()
    for title, mid, ago in [
        ("[DEMO] Semantic Matcher (MiniLM) audited", "demo-semantic-minilm", 5),
        ("[DEMO] Llama 3.1 8B — guardrail re-run", "demo-llama-3-1-8b", 3),
        ("[DEMO] Debiased Screener marked In use", "demo-debiased-finetuned", 2),
    ]:
        db.add_activity("demo", title, mid, "synthetic demo event", ts=now - ago * _DAY)


def main() -> None:
    ap = argparse.ArgumentParser(description="Seed / clear clearly-labelled demo audit results.")
    ap.add_argument("--clear", action="store_true", help="remove all demo rows and exit")
    args = ap.parse_args()

    db.init_db()
    removed = clear_demo()                              # idempotent: always start clean
    if args.clear:
        print(f"Removed {removed} demo model(s).")
        return

    seed_demo()
    demo = [m for m in db.list_models() if m["source"] == DEMO_SOURCE]
    print(f"Seeded {len(demo)} DEMO model(s) — source='demo', names prefixed '{DEMO_NAME_PREFIX}':")
    for m in demo:
        print(f"  {m['id']:26} {m['name']}")
    live = [m for m in db.list_models() if m["source"] == "live"]
    print(f"\nRegistry now: {len(demo)} demo + {len(live)} real (source=live).")
    print("Remove the demo set any time with:  python3 seed_demo.py --clear")


if __name__ == "__main__":
    main()
