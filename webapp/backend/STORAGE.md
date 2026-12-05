# Meridian — data storage

## Choice: SQLite now, Postgres-ready

Meridian stores everything in a single SQLite file (`webapp/backend/meridian.db`) via `db.py`.
For this product that is the right call, not a compromise:

- **Zero-config & local-first** — no server to run; ideal for the demo and single-team use.
- **Transactional & durable** — ACID writes; the registry, every trial-run's analysed result,
  the activity log, and decisions are consistent.
- **Right scale** — tens of models × tens of runs × a few hundred activity rows is trivial for
  SQLite (it handles millions of rows). The read-heavy access pattern (dashboards, reports)
  suits it perfectly.
- **One clean seam** — every query lives in `db.py`; call sites pass/receive dicts. Moving to
  Postgres later means reimplementing `db.py` only (swap `sqlite3` for `psycopg`, keep signatures).

Move to **Postgres** when any of these become true: multiple concurrent writers / hosted
multi-tenant use, audits running in parallel across machines, or row-level access control per org.
At that point also lift the audit job queue off the in-process thread (RQ/Celery) and give each
audit its own output directory (the pipeline currently shares output filenames under a lock).

## What is stored where

| Table | Holds | Notes |
|-------|-------|-------|
| `models` | registry spine: id, name, provider, type, **status** (in_use/considering/flagged/approved/rejected/retired), **decision_note**, source (seeded/live), timestamps | the decision tracker lives here |
| `runs` | one audit of one model under one configuration: per-dimension **analysed** verdicts (delta, p_holm, significant, power), overall band + fairness number, evidence, grounded explanation, `created_at` | run history = multiple runs per model; "last audited" = max(created_at) |
| `jobs` | async audit executions: status, streamed progress, params, result | ephemeral execution state |
| `activity` | the audit trail: ts, type (audit/reaudit/decision/cv_test), model_id, title, detail | powers the dashboard activity log |

**Raw per-trial data** (every shuffled ranking trial) is intentionally *not* in the DB — it lives
in the pipeline's `outputs/*.csv`. The DB stores the **analysed** result per run, which is what the
UI needs; keeping raw trials in CSV keeps the DB lean and the statistics reproducible from source.

## Why not a document store / spreadsheet
- The data is relational (models → runs → trials; models → activity) with integrity constraints
  (a run must belong to a model). A relational store enforces that for free.
- Filtering/sorting the registry (by provider, type, risk, status) is a simple indexed query —
  no need to push it to the client for large registries later.
