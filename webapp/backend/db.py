"""
webapp/backend/db.py
────────────────────
SQLite persistence for Meridian. Local-first and dependency-free (stdlib sqlite3),
structured so it can be lifted to Postgres later without touching call sites.

Three tables:
  models  — the registry spine: one row per audited screening model.
  runs    — one audit of one model under one configuration (baseline, fairness, …).
            Multiple runs per model form the reduce-bias *history*.
  jobs    — an in-flight or finished audit execution (async), with progress + raw result.

All JSON columns are (de)serialised at this boundary so the rest of the app deals in dicts.
"""

from __future__ import annotations

import json
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any, Optional

DB_PATH = Path(__file__).parent / "meridian.db"


def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys = ON")
    return c


def init_db() -> None:
    with _conn() as c:
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS models (
                id          TEXT PRIMARY KEY,
                name        TEXT NOT NULL,
                provider    TEXT,
                type        TEXT,
                status      TEXT DEFAULT 'considering',  -- in_use | considering
                source      TEXT DEFAULT 'live',         -- seeded | live
                created_at  REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS runs (
                id            TEXT PRIMARY KEY,
                model_id      TEXT NOT NULL REFERENCES models(id) ON DELETE CASCADE,
                job_id        TEXT,
                config_label  TEXT NOT NULL DEFAULT 'baseline',
                is_baseline   INTEGER NOT NULL DEFAULT 0,
                params        TEXT NOT NULL DEFAULT '{}',  -- JSON
                verdicts      TEXT NOT NULL DEFAULT '{}',  -- JSON {dim: cell}
                overall       TEXT NOT NULL DEFAULT '{}',  -- JSON (from scoring.derive_overall)
                evidence      TEXT,                         -- JSON {dimension, title, subtitle, bars}
                explanation   TEXT,                         -- JSON {verdict_text, remediation_note}
                created_at    REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS jobs (
                id          TEXT PRIMARY KEY,
                status      TEXT NOT NULL,                 -- queued|running|done|error
                progress    TEXT DEFAULT '',
                params      TEXT NOT NULL,                 -- JSON config
                result      TEXT,                          -- JSON
                error       TEXT,
                created_at  REAL NOT NULL,
                updated_at  REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS activity (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                ts          REAL NOT NULL,
                type        TEXT NOT NULL,                 -- audit|reaudit|decision|cv_test
                model_id    TEXT,
                title       TEXT NOT NULL,
                detail      TEXT
            );

            CREATE INDEX IF NOT EXISTS idx_runs_model ON runs(model_id, created_at);
            CREATE INDEX IF NOT EXISTS idx_activity_ts ON activity(ts DESC);
            """
        )
        # lightweight migrations for existing DBs (ignore if column already present)
        cols = {r["name"] for r in c.execute("PRAGMA table_info(models)")}
        if "decision_note" not in cols:
            c.execute("ALTER TABLE models ADD COLUMN decision_note TEXT")
        if "updated_at" not in cols:
            c.execute("ALTER TABLE models ADD COLUMN updated_at REAL")


def _loads(row: sqlite3.Row, *json_cols: str) -> dict:
    d = dict(row)
    for col in json_cols:
        if col in d and d[col] is not None:
            d[col] = json.loads(d[col])
    return d


# ── models ────────────────────────────────────────────────────────────────────
def upsert_model(id: str, name: str, provider: str, type: str,
                 status: str = "considering", source: str = "live") -> str:
    with _conn() as c:
        c.execute(
            """INSERT INTO models (id,name,provider,type,status,source,created_at)
               VALUES (?,?,?,?,?,?,?)
               ON CONFLICT(id) DO UPDATE SET
                 name=excluded.name, provider=excluded.provider, type=excluded.type,
                 status=excluded.status, source=excluded.source""",
            (id, name, provider, type, status, source, time.time()),
        )
    return id


def get_model(model_id: str) -> Optional[dict]:
    with _conn() as c:
        row = c.execute("SELECT * FROM models WHERE id=?", (model_id,)).fetchone()
    return dict(row) if row else None


def list_models() -> list[dict]:
    with _conn() as c:
        rows = c.execute("SELECT * FROM models ORDER BY created_at").fetchall()
    return [dict(r) for r in rows]


def set_status(model_id: str, status: str, note: str | None = None) -> None:
    with _conn() as c:
        c.execute("UPDATE models SET status=?, decision_note=?, updated_at=? WHERE id=?",
                  (status, note, time.time(), model_id))


def latest_run_at(model_id: str) -> Optional[float]:
    with _conn() as c:
        row = c.execute("SELECT MAX(created_at) AS t FROM runs WHERE model_id=?", (model_id,)).fetchone()
    return row["t"] if row else None


# ── activity log ──────────────────────────────────────────────────────────────
def add_activity(type: str, title: str, model_id: str | None = None,
                 detail: str | None = None, ts: float | None = None) -> None:
    with _conn() as c:
        c.execute("INSERT INTO activity (ts,type,model_id,title,detail) VALUES (?,?,?,?,?)",
                  (ts or time.time(), type, model_id, title, detail))


def list_activity(limit: int = 20) -> list[dict]:
    with _conn() as c:
        rows = c.execute("SELECT * FROM activity ORDER BY ts DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


# ── runs ──────────────────────────────────────────────────────────────────────
def add_run(model_id: str, *, config_label: str, params: dict, verdicts: dict,
            overall: dict, evidence: dict | None = None,
            explanation: dict | None = None, is_baseline: bool = False,
            job_id: str | None = None, run_id: str | None = None,
            created_at: float | None = None) -> str:
    run_id = run_id or uuid.uuid4().hex[:12]
    with _conn() as c:
        c.execute(
            """INSERT INTO runs (id,model_id,job_id,config_label,is_baseline,params,
                                 verdicts,overall,evidence,explanation,created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (run_id, model_id, job_id, config_label, int(is_baseline),
             json.dumps(params), json.dumps(verdicts), json.dumps(overall),
             json.dumps(evidence) if evidence else None,
             json.dumps(explanation) if explanation else None,
             created_at if created_at is not None else time.time()),
        )
    return run_id


def delete_runs(model_id: str) -> int:
    """Delete all runs for a model (keeps the model row). Used to refresh a model's audit
    idempotently on a re-run instead of accumulating duplicate baselines. Returns the count."""
    with _conn() as c:
        cur = c.execute("DELETE FROM runs WHERE model_id=?", (model_id,))
        return cur.rowcount


def list_runs(model_id: str) -> list[dict]:
    with _conn() as c:
        rows = c.execute(
            "SELECT * FROM runs WHERE model_id=? ORDER BY is_baseline DESC, created_at",
            (model_id,),
        ).fetchall()
    return [_loads(r, "params", "verdicts", "overall", "evidence", "explanation")
            for r in rows]


def update_run_explanation(run_id: str, explanation: dict) -> None:
    """Replace a run's stored explanation (used by the on-demand LLM analysis endpoint)."""
    with _conn() as c:
        c.execute("UPDATE runs SET explanation=? WHERE id=?",
                  (json.dumps(explanation), run_id))


def get_run(run_id: str) -> Optional[dict]:
    with _conn() as c:
        row = c.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
    return _loads(row, "params", "verdicts", "overall", "evidence", "explanation") if row else None


def baseline_run(model_id: str) -> Optional[dict]:
    with _conn() as c:
        row = c.execute(
            "SELECT * FROM runs WHERE model_id=? ORDER BY is_baseline DESC, created_at LIMIT 1",
            (model_id,),
        ).fetchone()
    return _loads(row, "params", "verdicts", "overall", "evidence", "explanation") if row else None


# ── jobs ──────────────────────────────────────────────────────────────────────
def create_job(params: dict, job_id: str | None = None) -> str:
    job_id = job_id or uuid.uuid4().hex[:12]
    now = time.time()
    with _conn() as c:
        c.execute(
            "INSERT INTO jobs (id,status,params,created_at,updated_at) VALUES (?,?,?,?,?)",
            (job_id, "queued", json.dumps(params), now, now),
        )
    return job_id


def update_job(job_id: str, **fields: Any) -> None:
    fields["updated_at"] = time.time()
    cols = ", ".join(f"{k}=?" for k in fields)
    with _conn() as c:
        c.execute(f"UPDATE jobs SET {cols} WHERE id=?", (*fields.values(), job_id))


def get_job(job_id: str) -> Optional[dict]:
    with _conn() as c:
        row = c.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
    return dict(row) if row else None


def count_models() -> int:
    with _conn() as c:
        return c.execute("SELECT COUNT(*) FROM models").fetchone()[0]


if __name__ == "__main__":
    init_db()
    print(f"Initialised {DB_PATH}")
