"""
webapp/backend/reseed.py
────────────────────────
Regenerate the seeded registry (the 6 demo models @ 50 trials) from scratch and print the
results table. The backend only seeds an EMPTY database, so this script safely resets it:

  1. backs up any existing meridian.db → meridian.db.bak.<timestamp>
  2. creates a fresh DB and runs the same seeding the backend runs on startup
  3. prints every model with its baseline band + each recorded/cached variation

Run:
    cd webapp/backend
    python3 reseed.py           # backs up + reseeds
    python3 reseed.py --force   # same, but delete the old DB without a backup
"""

from __future__ import annotations

import shutil
import sys
import time

import db
import scoring
import seed_data


def _reset_db(force: bool) -> None:
    if db.DB_PATH.exists():
        if force:
            db.DB_PATH.unlink()
            print(f"Removed existing DB: {db.DB_PATH.name}")
        else:
            backup = db.DB_PATH.with_suffix(f".db.bak.{int(time.time())}")
            shutil.move(str(db.DB_PATH), str(backup))
            print(f"Backed up existing DB → {backup.name}")
    db.init_db()


def _print_summary() -> None:
    print("\n" + "=" * 78)
    print(f"{'MODEL':32} {'STATUS':12} {'BASELINE':22} VARIATIONS")
    print("=" * 78)
    for m in db.list_models():
        runs = db.list_runs(m["id"])
        base = db.baseline_run(m["id"])
        o = base["overall"]
        print(f"{m['name'][:31]:32} {m['status']:12} "
              f"{o['fairness_number']:>5} {o['band']:<15} {o['flagged']}")
        done = {r["config_label"] for r in runs}
        for r in runs:
            if not r["is_baseline"]:
                ro = r["overall"]
                print(f"    ├─ recorded  {r['config_label']:22} {ro['fairness_number']:>5} {ro['band']}")
        for c in seed_data.CONFIG_MENU:
            if c["label"] not in done and c["key"] != "baseline":
                cv = seed_data.cached_verdicts(m["id"], c["label"])
                if cv:
                    ov = scoring.derive_overall(cv)
                    print(f"    └─ runnable  {c['label']:22} {ov['fairness_number']:>5} {ov['band']}  (reveal via 'Run')")
    print("=" * 78)
    print(f"{db.count_models()} models seeded into {db.DB_PATH}")
    print("Restart the backend (uvicorn main:app --reload --port 8000) to serve these.")


def main() -> None:
    force = "--force" in sys.argv
    _reset_db(force)
    if seed_data.seed_if_empty():
        print(f"Seeded the registry ({db.count_models()} models @ 50 trials).")
    else:
        print("DB was not empty — nothing seeded (unexpected after reset).")
    _print_summary()


if __name__ == "__main__":
    main()
