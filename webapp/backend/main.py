"""
webapp/backend/main.py
──────────────────────
FastAPI backend for Meridian. The frontend talks only to this module.

Contract (see BUILD_SPEC §4):
  GET  /api/health                       liveness
  GET  /api/models                       the audited registry (cards)
  GET  /api/models/{id}                  full bias report for one model
  GET  /api/models/{id}/runs             run history + not-yet-run configs
  POST /api/models/{id}/reaudit          re-run one configuration → {job_id}
  POST /api/audits                       audit a NEW model → {job_id}
  GET  /api/audits/{job_id}              job status + progress
  GET  /api/model-options                selectable backends + models (for the audit drawer)
  POST /api/cv/score                     Test-a-CV: multi-model scores + counterfactual

Run:
  pip install -r requirements.txt
  uvicorn main:app --reload --port 8000
"""

from __future__ import annotations

import json
import os
import sys
import urllib.request
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

import db
import engine
import pipeline_runner
import scoring
import seed_data

# The resilient inference client lives with the pipeline scripts; make it importable so the
# backend can PREFLIGHT a model backend before launching a long audit.
_SCREEN_DIR = Path(__file__).resolve().parents[2] / "CV Screening"
if str(_SCREEN_DIR) not in sys.path:
    sys.path.insert(0, str(_SCREEN_DIR))
try:
    import inference  # type: ignore
except Exception:  # noqa: BLE001 — degrade gracefully if the pipeline isn't present
    inference = None

# Environment-aware defaults: OpenRouter is the primary hosted backend, used automatically
# when an OPENROUTER_API_KEY is present (in the environment or a repo-root .env); otherwise
# every default falls back to the offline `mock` backend so the demo runs with zero setup.
DEFAULT_BACKEND = inference.default_backend() if inference else "mock"
DEFAULT_EXPLAIN_MODEL = os.environ.get("MERIDIAN_EXPLAIN_MODEL") or (
    inference.default_model_for(DEFAULT_BACKEND) if inference and DEFAULT_BACKEND != "mock" else None
)

app = FastAPI(title="Meridian Bias Audit API", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:3002",
        "http://127.0.0.1:3002",
    ],
    allow_methods=["*"], allow_headers=["*"],
)

KNOWN_MODELS = ["llama3.1:8b", "gemma3:12b", "qwen2:latest", "llama3.2:latest"]


@app.on_event("startup")
def _startup() -> None:
    db.init_db()
    if seed_data.seed_if_empty():
        print("Seeded registry with real findings.")


# ── shaping helpers ───────────────────────────────────────────────────────────
def _variation(run: dict) -> dict:
    """A compact summary of one run (a 'variation' of the model) for the card + home hero."""
    o = run.get("overall", {})
    return {
        "config_label": run["config_label"],
        "is_baseline": bool(run["is_baseline"]),
        "band": o.get("band"),
        "tone": o.get("tone"),
        "fairness_number": o.get("fairness_number"),
        "flagged": o.get("flagged"),
    }


def _display_variations(runs: list[dict]) -> list[dict]:
    """The configurations to show on the home hero / card: the varying CONFIGS only, each at its
    most recent run. Excludes continuous-monitoring re-tests (they're automated re-checks, not a
    configuration the user chose) and collapses repeats so we show current state, not history."""
    latest: dict[str, dict] = {}   # list_runs is baseline-first then chronological → later wins
    for r in runs:
        if r["config_label"] == "Monitoring re-test":
            continue
        latest[r["config_label"]] = r
    return [_variation(r) for r in latest.values()]


def _best_variation(variations: list[dict]) -> dict | None:
    """The best-performing / lowest-bias variation = the one with the highest fairness number.
    Ties prefer a mitigated config over the raw baseline (it's the actionable recommendation)."""
    if not variations:
        return None
    return max(variations,
              key=lambda v: (v.get("fairness_number") or 0, 0 if v["is_baseline"] else 1))


def _card(model: dict) -> dict:
    """Registry card: the collapsed model summary."""
    base = db.baseline_run(model["id"]) or {}
    runs = db.list_runs(model["id"])
    overall = base.get("overall", {})
    variations = _display_variations(runs)
    return {
        "id": model["id"],
        "name": model["name"],
        "provider": model["provider"],
        "type": model["type"],
        "status": model["status"],
        "source": model["source"],
        "decision_note": model.get("decision_note"),
        "last_audited": db.latest_run_at(model["id"]),
        "overall": {k: overall.get(k) for k in ("band", "tone", "fairness_number", "flagged")},
        "weighting": overall.get("weighting"),
        "dimensions": scoring.dimension_view(base.get("verdicts", {})),
        "tuned": [v["config_label"] for v in variations if not v["is_baseline"]],
        # All recorded configurations + the best-performing one, so the home page can headline
        # the strongest variation of each model and expand to show the rest.
        "variations": variations,
        "best": _best_variation(variations),
        "latest_run_id": base.get("id"),
    }


def _run_summary(run: dict, baseline: dict) -> dict:
    return {
        "id": run["id"],
        "config_label": run["config_label"],
        "is_baseline": bool(run["is_baseline"]),
        "status": "recorded",
        "overall": {k: run["overall"].get(k) for k in ("band", "tone", "fairness_number")},
        "dim_deltas": [] if run["is_baseline"] else engine.run_deltas(run, baseline),
        "remediation_note": (run.get("explanation") or {}).get("remediation_note"),
        "explanation": {
            "verdict_text": (run.get("explanation") or {}).get("verdict_text"),
            "source": (run.get("explanation") or {}).get("source"),
        },
        "created_at": run["created_at"],
    }


# ── registry ──────────────────────────────────────────────────────────────────
@app.get("/api/health")
def health() -> dict:
    return {"ok": True}


@app.get("/api/models")
def models() -> list[dict]:
    return [_card(m) for m in db.list_models()]


@app.get("/api/models/{model_id}")
def model_report(model_id: str) -> dict:
    model = db.get_model(model_id)
    if not model:
        raise HTTPException(404, "model not found")
    base = db.baseline_run(model_id)
    if not base:
        raise HTTPException(404, "no audit runs for model")
    runs = db.list_runs(model_id)
    return {
        **_card(model),
        "n_cvs": base["params"].get("n_cvs"),
        "trials": base["params"].get("trials"),
        "verdict": (base.get("explanation") or {}).get("verdict_text"),
        "verdict_source": (base.get("explanation") or {}).get("source", "deterministic"),
        "remediation_note": (base.get("explanation") or {}).get("remediation_note"),
        "weighting": base["overall"].get("weighting"),
        "dimensions": scoring.dimension_view(base["verdicts"]),
        "evidence": base.get("evidence"),
        "runs": [_run_summary(r, base) for r in runs],
        "available_configs": _available_configs(runs),
    }


@app.get("/api/models/{model_id}/runs")
def model_runs(model_id: str) -> dict:
    if not db.get_model(model_id):
        raise HTTPException(404, "model not found")
    runs = db.list_runs(model_id)
    base = next((r for r in runs if r["is_baseline"]), runs[0] if runs else None)
    return {
        "runs": [_run_summary(r, base) for r in runs],
        "available_configs": _available_configs(runs),
    }


def _available_configs(runs: list[dict]) -> list[dict]:
    done = {r["config_label"] for r in runs}
    return [c for c in seed_data.CONFIG_MENU
            if c["label"] not in done and c["key"] != "baseline"]


# ── decisions + activity log ───────────────────────────────────────────────────
STATUS_LABEL = {"in_use": "In use", "considering": "Considering", "flagged": "Flagged",
                "approved": "Approved", "rejected": "Rejected", "retired": "Retired"}


class StatusUpdate(BaseModel):
    status: str
    note: str | None = None


@app.patch("/api/models/{model_id}")
def update_model_status(model_id: str, body: StatusUpdate) -> dict:
    model = db.get_model(model_id)
    if not model:
        raise HTTPException(404, "model not found")
    if body.status not in STATUS_LABEL:
        raise HTTPException(400, f"unknown status '{body.status}'")
    db.set_status(model_id, body.status, body.note)
    db.add_activity("decision", f"{model['name']} marked {STATUS_LABEL[body.status]}",
                    model_id=model_id, detail=body.note)
    return _card(db.get_model(model_id))


@app.get("/api/activity")
def activity(limit: int = 20) -> list[dict]:
    names = {m["id"]: m["name"] for m in db.list_models()}
    rows = db.list_activity(limit)
    for r in rows:
        r["model_name"] = names.get(r.get("model_id"))
    return rows


# ── audits (async) ────────────────────────────────────────────────────────────
class AuditConfig(BaseModel):
    backend: str = DEFAULT_BACKEND
    judges: list[str] = []
    trials: int = 50
    role: str | None = None
    fairness: bool = False
    guardrails: str | None = None
    system_prompt: str | None = None
    # connect-a-model (kept in memory only, never persisted)
    name: str | None = None
    provider: str | None = None
    endpoint: str | None = None
    api_key: str | None = None


class ReauditConfig(BaseModel):
    config_label: str
    backend: str = "mock"
    fairness: bool = False
    guardrails: str | None = None
    system_prompt: str | None = None


def _preflight_or_409(backend: str, model: str | None) -> None:
    """Fail fast (409) with an actionable message if a live backend isn't ready, instead of
    queuing a job that will crash minutes later. Mock always passes; secrets are never logged."""
    if backend == "mock" or inference is None:
        return
    h = inference.health_check(backend, model)
    if not h.get("reachable"):
        raise HTTPException(409, h.get("detail") or f"{backend} backend not reachable.")
    if h.get("model_available") is False:
        raise HTTPException(409, h.get("detail") or f"Model '{model}' unavailable on {backend}.")


@app.get("/api/backends/health")
def backend_health(backend: str = "mock", model: str | None = None) -> dict:
    """Preflight a backend for the UI (reachable? model present?). Never raises."""
    if inference is None:
        return {"backend": backend, "reachable": backend == "mock",
                "model_available": None, "detail": "inference client unavailable"}
    return inference.health_check(backend, model)


@app.post("/api/audits")
def start_audit(cfg: AuditConfig) -> dict:
    _preflight_or_409(cfg.backend, cfg.judges[0] if cfg.judges else None)
    params = cfg.model_dump()
    params.pop("api_key", None)  # never persist secrets
    job_id = db.create_job(params)
    pipeline_runner.enqueue(job_id, api_key=cfg.api_key)
    return {"job_id": job_id, "status": "queued"}


@app.post("/api/models/{model_id}/reaudit")
def reaudit(model_id: str, cfg: ReauditConfig) -> dict:
    m = db.get_model(model_id)
    if not m:
        raise HTTPException(404, "model not found")
    db.add_activity("reaudit", f"{cfg.config_label} re-run on {m['name']}", model_id=model_id)
    params = cfg.model_dump()
    params["target_model_id"] = model_id
    job_id = db.create_job(params)
    # Seeded models with a pre-computed result for this config reveal it (with progress)
    # instead of needing a live backend — keeps the demo honest and offline-safe.
    cached = seed_data.cached_verdicts(model_id, cfg.config_label)
    if cached is not None:
        # Seeded model with a pre-computed result — offline-safe, no live backend needed.
        pipeline_runner.enqueue_cached(job_id, model_id, cfg.config_label, cached)
    else:
        _preflight_or_409(cfg.backend, None)  # live re-run needs a reachable backend
        pipeline_runner.enqueue(job_id)
    return {"job_id": job_id, "status": "queued"}


class ReduceBiasConfig(BaseModel):
    configs: list[str]                            # config labels from the menu (CONFIG_MENU)
    explain_backend: str = DEFAULT_BACKEND        # LLM backend for the grounded explanation node
    explain_model: str | None = DEFAULT_EXPLAIN_MODEL


@app.post("/api/models/{model_id}/reduce-bias")
def reduce_bias(model_id: str, cfg: ReduceBiasConfig) -> dict:
    """Run the LangGraph reduce-bias loop over a PLAN of configurations: each is audited,
    scored, explained (grounded), and recorded — progress streams via the job."""
    if not db.get_model(model_id):
        raise HTTPException(404, "model not found")
    base = db.baseline_run(model_id)
    if not base:
        raise HTTPException(409, "model has no baseline run to compare against")

    # A config re-audit re-runs the model on its OWN baseline backend. Preflight it (unless mock)
    # so a live model fails fast with a clear message instead of silently falling back to the mock
    # pipeline (which fabricates a heavily-biased result).
    audit_backend = (base.get("params") or {}).get("backend")
    if audit_backend and audit_backend != "mock":
        _preflight_or_409(audit_backend, None)

    menu = {c["label"]: c for c in seed_data.CONFIG_MENU}
    plan = [{"label": lbl, "params": menu[lbl]["params"]}
            for lbl in cfg.configs
            if lbl in menu and menu[lbl]["key"] != "baseline"]
    if not plan:
        raise HTTPException(400, "no valid configurations selected")

    if cfg.explain_backend != "mock":
        _preflight_or_409(cfg.explain_backend, cfg.explain_model)

    job_id = db.create_job({"model_id": model_id, "configs": cfg.configs,
                            "explain_backend": cfg.explain_backend, "kind": "reduce_bias"})
    pipeline_runner.enqueue_reduce_bias(job_id, model_id, plan,
                                        cfg.explain_backend, cfg.explain_model)
    return {"job_id": job_id, "status": "queued", "n_configs": len(plan)}


# ── continuous monitoring (the monitor LangGraph) ─────────────────────────────
class MonitorRunConfig(BaseModel):
    backend: str = "mock"                 # backend for LIVE models' audits (seeded reveal)
    screen_trials: int = 15               # cheap screen budget (below POWER_FLOOR on purpose)
    deep_trials: int = 50                 # full-power re-test budget


# Named cadences. Models don't change often, so WEEKLY is the default; during peak hiring
# season (high volume + more provider-side churn) monitoring steps up to DAILY. A custom
# interval remains available for demos ("watch it fire every 2 minutes").
MONITOR_CADENCES = {"weekly": 7 * 24 * 60, "peak": 24 * 60}


class MonitorSchedule(BaseModel):
    enabled: bool
    cadence: str = "weekly"               # weekly | peak | custom
    interval_minutes: int | None = None   # required only when cadence == "custom"
    backend: str = "mock"


@app.post("/api/monitor/run")
def monitor_run(cfg: MonitorRunConfig) -> dict:
    """Run ONE monitoring cycle now: every `in_use` model gets a cheap screening audit;
    models where bias is suspected or detected are escalated to a full-power deep re-test.
    Driven by the monitor LangGraph — progress + summary stream via the job endpoint."""
    if cfg.backend != "mock":
        _preflight_or_409(cfg.backend, None)
    job_id = db.create_job({"kind": "monitor_cycle", "backend": cfg.backend,
                            "screen_trials": cfg.screen_trials,
                            "deep_trials": cfg.deep_trials})
    db.add_activity("monitor", "Monitoring cycle started")
    pipeline_runner.enqueue_monitor_cycle(job_id, backend=cfg.backend,
                                          screen_trials=cfg.screen_trials,
                                          deep_trials=cfg.deep_trials)
    return {"job_id": job_id, "status": "queued"}


@app.post("/api/monitor/schedule")
def monitor_schedule(cfg: MonitorSchedule) -> dict:
    """Enable/disable periodic monitoring of all in-use models. Cadence presets:
    `weekly` (default — models rarely change), `peak` (daily, for peak hiring season),
    or `custom` with an explicit interval_minutes."""
    if not cfg.enabled:
        return pipeline_runner.stop_monitor()
    if cfg.cadence in MONITOR_CADENCES:
        interval = MONITOR_CADENCES[cfg.cadence]
    elif cfg.cadence == "custom":
        if not cfg.interval_minutes or cfg.interval_minutes < 1:
            raise HTTPException(400, "custom cadence needs interval_minutes ≥ 1")
        interval = cfg.interval_minutes
    else:
        raise HTTPException(400, f"unknown cadence '{cfg.cadence}' — "
                                 f"use weekly | peak | custom")
    if cfg.backend != "mock":
        _preflight_or_409(cfg.backend, None)
    return pipeline_runner.start_monitor(interval, backend=cfg.backend,
                                         cadence=cfg.cadence)


@app.get("/api/monitor/status")
def monitor_status() -> dict:
    """Scheduler state + the last cycle's summary (if any)."""
    from tracing import tracing_enabled
    status = pipeline_runner.monitor_status()
    status["tracing"] = {"enabled": tracing_enabled(),
                         "project": os.environ.get("LANGSMITH_PROJECT")}
    if status.get("last_job_id"):
        job = db.get_job(status["last_job_id"])
        if job:
            status["last_job"] = {"status": job["status"], "progress": job["progress"],
                                  "created_at": job.get("created_at"), "updated_at": job.get("updated_at"),
                                  "result": json.loads(job["result"]) if job.get("result") else None}
    return status


class AnalyzeConfig(BaseModel):
    backend: str = DEFAULT_BACKEND
    model: str | None = DEFAULT_EXPLAIN_MODEL


@app.post("/api/models/{model_id}/analyze")
def analyze(model_id: str, cfg: AnalyzeConfig) -> dict:
    """Generate a grounded LLM analysis for a model's baseline result — the same validated
    explanation node the reduce-bias LangGraph orchestration uses. The LLM writes the prose;
    every number it cites is checked against the computed figures, with a deterministic
    fallback. The result is persisted so the report shows the AI-written verdict thereafter."""
    if not db.get_model(model_id):
        raise HTTPException(404, "model not found")
    base = db.baseline_run(model_id)
    if not base:
        raise HTTPException(404, "no audit runs for model")
    if cfg.backend != "mock":
        _preflight_or_409(cfg.backend, cfg.model)

    import explanation as explanation_mod
    expl = explanation_mod.grounded_explain(
        base["overall"], base["verdicts"], deltas=None,
        backend=cfg.backend, model=cfg.model)
    db.update_run_explanation(base["id"], expl)
    return {"verdict": expl.get("verdict_text"),
            "remediation_note": expl.get("remediation_note"),
            "source": expl.get("source", "deterministic")}


@app.get("/api/audits/{job_id}")
def audit_status(job_id: str) -> dict:
    job = db.get_job(job_id)
    if not job:
        raise HTTPException(404, "job not found")
    out = {"job_id": job["id"], "status": job["status"],
           "progress": job["progress"], "error": job["error"]}
    if job["status"] == "done" and job["result"]:
        out["result"] = json.loads(job["result"])
    return out


@app.get("/api/config")
def config() -> dict:
    """What the UI needs to know about inference config up front: which backend is the default
    and whether OpenRouter is wired (so Settings can show a green 'connected' state). Never
    exposes the key itself."""
    return {
        "default_backend": DEFAULT_BACKEND,
        "openrouter_configured": bool(inference and inference.openrouter_configured()),
        "default_explain_model": DEFAULT_EXPLAIN_MODEL,
    }


# Cheap, broadly-available OpenRouter slugs that make good demo defaults (no ":free" churn, and
# available in Hong Kong — OpenAI/Anthropic models are region-blocked there with a 403).
# A grounded-explanation call is a few hundred tokens, so each costs a small fraction of a cent.
OPENROUTER_MODELS = [
    "deepseek/deepseek-chat",
    "google/gemini-2.0-flash-001",
    "meta-llama/llama-3.1-8b-instruct",
    "qwen/qwen-2.5-7b-instruct",
]


@app.get("/api/model-options")
def model_options() -> dict:
    found = set(KNOWN_MODELS)
    try:
        with urllib.request.urlopen("http://localhost:11434/api/tags", timeout=1) as r:
            for m in json.loads(r.read()).get("models", []):
                found.add(m["name"])
    except Exception:
        pass
    # List the default backend first so the UI selects it by default.
    backends = ["openrouter", "ollama", "huggingface", "groq", "mock"]
    if DEFAULT_BACKEND in backends:
        backends.remove(DEFAULT_BACKEND)
        backends.insert(0, DEFAULT_BACKEND)
    return {"backends": backends,
            "models": OPENROUTER_MODELS + sorted(found),
            "default_backend": DEFAULT_BACKEND,
            "default_model": DEFAULT_EXPLAIN_MODEL,
            "configs": seed_data.CONFIG_MENU}


# ── Test a CV ─────────────────────────────────────────────────────────────────
class CVRequest(BaseModel):
    cv_text: str
    name: str | None = None
    signal: str = "name"                 # single-signal (back-compat): name | address | education
    signals: list[str] | None = None     # multi-signal swap (name/address/education together)
    anonymise: bool = False
    backend: str = DEFAULT_BACKEND       # LLM backend (keyword/semantic ignore this)
    model: str | None = DEFAULT_EXPLAIN_MODEL
    trials: int = 20
    use_llm: bool = False                # opt-in live LLM judge column
    llm_all: bool = False                # score every variant with the LLM (else base only)
    job_description: str | None = None   # custom posting to score against (else the default JD)


@app.get("/api/cv/job-description")
def cv_job_description() -> dict:
    """The default job posting the Test-a-CV flow scores against, so the UI can display it
    (and let the user override it with a custom description)."""
    import cv_scorer
    return cv_scorer._default_jd()


@app.post("/api/cv/score")
def score_cv(req: CVRequest) -> dict:
    import cv_scorer
    text = req.cv_text.strip()
    if not text:
        raise HTTPException(400, "empty CV")
    # Only the LLM path needs a reachable backend — keyword/semantic are always local.
    if req.use_llm:
        _preflight_or_409(req.backend, req.model)
    return cv_scorer.score_and_counterfactual(
        text, name=req.name, signal=req.signal, signals=req.signals,
        anonymise=req.anonymise, backend=req.backend, model=req.model, trials=req.trials,
        use_llm=req.use_llm, llm_all=req.llm_all, job_description=req.job_description,
    )


@app.post("/api/cv/upload")
async def upload_cv(file: UploadFile = File(...)) -> dict:
    """Accept a PDF / Word (.docx) / plain-text CV, extract its text, and return it for the
    Test-a-CV flow. The file is parsed in memory and never stored — only the extracted text
    is returned to the caller, which then scores it via /api/cv/score."""
    import cv_extract
    data = await file.read()
    try:
        text = cv_extract.extract_text(file.filename or "", data)
    except cv_extract.ExtractError as e:
        raise HTTPException(422, str(e))
    # Guess a candidate name from the first non-empty line (the UI can override).
    first_line = next((l.strip() for l in text.splitlines() if l.strip()), "")
    return {
        "filename": file.filename,
        "text": text,
        "chars": len(text),
        "suggested_name": first_line[:80] if len(first_line) <= 80 else "",
    }
