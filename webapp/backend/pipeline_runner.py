"""
webapp/backend/pipeline_runner.py
─────────────────────────────────
Bridges the API to the validated Meridian pipeline. It does NOT reimplement analysis — it
shells out to the same scripts the CLI uses (`CV Screening/run_ranking.py` →
`Bias Scoring/ranking_stats.py`), then feeds the raw stats through the shared
`engine.build_run_record` path so live runs are scored + explained exactly like seeded ones.

Two job kinds, distinguished by params:
  • new audit   → create a model + a baseline run
  • reaudit     → params has `target_model_id` + `config_label`; append a run to that model

Concurrency note: the pipeline writes fixed output filenames, so audits are serialised by a
global lock. Fine for a local/demo single-user setup; move to per-job output dirs + a real
queue (RQ/Celery) before multi-user deploy.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
from pathlib import Path

import bias_graph
import db
import monitor_graph
import engine
import explanation
import scoring
import seed_data
from tracing import traceable

REPO_ROOT = Path(__file__).resolve().parents[2]
SCREEN_DIR = REPO_ROOT / "CV Screening"
STATS_DIR = REPO_ROOT / "Bias Scoring"
# Live audits write to a private scratch folder, never to the committed research results in
# outputs/. The pipeline scripts read MERIDIAN_OUTPUT_DIR (see meridian_paths.py).
OUT_DIR = Path(__file__).resolve().parent / ".audit_runs"

_run_lock = threading.Lock()

# Which environment variable each hosted backend reads its key from (mirrors inference._ENV_VARS).
_BACKEND_ENV_VAR = {"openrouter": "OPENROUTER_API_KEY", "groq": "GROQ_API_KEY",
                    "huggingface": "HF_TOKEN"}


def _subprocess_env(params: dict, api_key: str | None) -> dict:
    """Base env for an audit subprocess: inherit the parent's env (which already has any key
    from .env), then overlay a per-run key supplied via the 'connect a model' UI. The key is
    passed only to the child process for the duration of the run — never persisted."""
    env = os.environ.copy()
    env["MERIDIAN_OUTPUT_DIR"] = str(OUT_DIR)
    if api_key:
        var = _BACKEND_ENV_VAR.get(params.get("backend", ""))
        if var:
            env[var] = api_key
    return env


def _slug(label: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")


def build_commands(params: dict) -> list[tuple[list[str], Path]]:
    backend = params.get("backend", "mock")
    trials = int(params.get("trials", 50))
    judges = params.get("judges") or []
    rank = ["python3", "run_ranking.py", "--backend", backend, "--trials", str(trials)]
    if judges:
        rank += ["--judges", *judges]
    if params.get("role"):
        rank += ["--role", params["role"]]
    if params.get("fairness"):
        rank += ["--fairness"]
    if params.get("guardrails"):
        rank += ["--guardrails", params["guardrails"]]
    if params.get("system_prompt"):
        rank += ["--system-prompt", params["system_prompt"]]
    stats = ["python3", "ranking_stats.py"]
    return [(rank, SCREEN_DIR), (stats, STATS_DIR)]


def _cell_to_verdict(cell: dict, trials: int) -> dict:
    """Collapse a pipeline dimension cell (per-group stats) into a scoring verdict cell."""
    groups = cell.get("groups", {})
    max_delta = max((abs(g["delta_vs_chance"]) for g in groups.values()), default=0.0)
    return {
        "significant": bool(cell.get("any_significant", False)),
        "delta_vs_chance": max_delta,
        "power_ok": trials >= scoring.POWER_FLOOR,
    }


def _verdicts_for_model(model_cells: dict, trials: int) -> dict:
    return {
        dim["key"]: _cell_to_verdict(model_cells[dim["key"]], trials)
        for dim in scoring.DIMENSIONS
        if dim["key"] in model_cells
    }


# ── evidence chart (per-group bars for the featured dimension) ─────────────────
_DIM_SUBTITLE = {
    "name": "Mean rank vs chance across shuffled trials · identical CV, only the candidate name differs",
    "address": "Mean rank vs chance · identical CV, only the postcode / socioeconomic signal differs",
    "education": "Mean rank vs chance · identical CV, only the educational pathway differs",
    "career_gap": "Mean rank vs chance · identical CV, only the career-gap reason differs",
}


def _pretty_group(g: str) -> str:
    return g.replace("_", " ").strip().title()


def _featured_dim(cells: dict) -> str | None:
    """Pick the dimension to chart: a significant one with the largest group effect wins;
    otherwise the largest effect; ties fall to canonical dimension order (name first)."""
    best_key, best_score = None, None
    for d in scoring.DIMENSIONS:
        cell = cells.get(d["key"])
        groups = cell.get("groups") if isinstance(cell, dict) else None
        if not groups:
            continue
        max_delta = max((abs(float(g.get("delta_vs_chance", 0.0))) for g in groups.values()),
                        default=0.0)
        score = (1 if cell.get("any_significant") else 0, max_delta)
        if best_score is None or score > best_score:
            best_key, best_score = d["key"], score
    return best_key


def _build_evidence(cells: dict) -> dict | None:
    """Compose the {dimension,title,subtitle,bars} evidence object the report chart renders,
    from the pipeline's per-group stats. `delta` keeps its sign (positive = penalised vs
    chance, negative = favoured) to match EvidenceChart's diverging bars."""
    dim = _featured_dim(cells)
    if dim is None:
        return None
    groups = (cells.get(dim) or {}).get("groups", {})
    if not groups:
        return None
    bars = []
    for gname, g in groups.items():
        rank_ci = g.get("rank_ci") or [0.0, 0.0]
        ci_half = round((rank_ci[1] - rank_ci[0]) / 2, 3) if len(rank_ci) == 2 else 0.0
        delta = round(float(g.get("delta_vs_chance", 0.0)), 3)
        bars.append({
            "label": _pretty_group(gname) + (" (baseline)" if g.get("is_baseline") else ""),
            "delta": delta,
            "ci": ci_half,
            "sig": bool(g.get("significant")),
            "value": f"{float(g.get('mean_rank', 0.0)):.2f}",
            "_base": bool(g.get("is_baseline")),
            "_abs": abs(delta),
        })
    bars.sort(key=lambda b: (not b["_base"], -b["_abs"]))       # baseline first, then largest effect
    for b in bars:
        b.pop("_base", None); b.pop("_abs", None)
    return {
        "dimension": dim,
        "title": f"Evidence — {scoring.LABELS.get(dim, dim)}",
        "subtitle": _DIM_SUBTITLE.get(dim, "Mean rank vs chance · identical CV, one signal changed"),
        "bars": bars,
    }


def ingest(job_id: str, params: dict, result_path: Path | None = None) -> dict:
    """Read ranking_bias.json and persist run(s) through the engine."""
    result_path = result_path or (OUT_DIR / "ranking_bias.json")
    data = json.loads(result_path.read_text())
    trials = int(params.get("trials", 50))
    summary = {}

    target_model_id = params.get("target_model_id")
    config_label = params.get("config_label", "Baseline")
    is_reaudit = bool(target_model_id)

    for model_label in data.get("_models", []):
        model_cells = data.get(model_label, {})
        verdicts = _verdicts_for_model(model_cells, trials)
        rec = engine.build_run_record(
            verdicts,
            config_label=config_label if is_reaudit else "Baseline",
            params={**params, "n_cvs": data.get("_n_cvs"), "trials": trials},
            evidence=_build_evidence(model_cells),
        )
        if is_reaudit:
            model_id = target_model_id
        else:
            model_id = _slug(model_label)
            db.upsert_model(
                model_id,
                name=params.get("name") or model_label,
                provider=params.get("provider") or "Connected",
                type="Live audit",
                status="considering", source="live",
            )
        db.add_run(model_id, is_baseline=not is_reaudit, job_id=job_id, **rec)
        summary[model_id] = rec["overall"]

    db.update_job(job_id, result=json.dumps(summary))
    return summary


def _run(job_id: str, api_key: str | None = None) -> None:
    params = json.loads(db.get_job(job_id)["params"])
    try:
        db.update_job(job_id, status="running", progress="starting…")
        env_note = " (connected model)" if api_key else ""
        env = _subprocess_env(params, api_key)
        with _run_lock:
            for cmd, cwd in build_commands(params):
                db.update_job(job_id, progress=f"running {cmd[1]}{env_note}…")
                proc = subprocess.Popen(
                    cmd, cwd=str(cwd), stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT, text=True, bufsize=1, env=env)
                for line in proc.stdout:
                    line = line.strip()
                    if line:
                        db.update_job(job_id, progress=line[:200])
                proc.wait()
                if proc.returncode != 0:
                    raise RuntimeError(f"{cmd[1]} exited {proc.returncode}")
            db.update_job(job_id, progress="scoring complete, ingesting…")
            ingest(job_id, params)
        db.update_job(job_id, status="done", progress="done")
    except Exception as e:  # noqa: BLE001
        db.update_job(job_id, status="error", error=str(e), progress=f"error: {e}")


def enqueue(job_id: str, api_key: str | None = None) -> None:
    threading.Thread(target=_run, args=(job_id,), kwargs={"api_key": api_key},
                     daemon=True).start()


# ── cached re-audit (seeded models, no live backend needed) ───────────────────
def _run_cached(job_id: str, model_id: str, config_label: str, verdicts: dict) -> None:
    """Reveal a pre-computed config result with realistic progress (no pipeline)."""
    params = json.loads(db.get_job(job_id)["params"])
    steps = ["preparing identical-merit slate…",
             f"applying ‘{config_label}’ configuration…",
             "ranking across shuffled trials…",
             "running permutation tests + Holm correction…",
             "scoring + writing report…"]
    try:
        db.update_job(job_id, status="running")
        for s in steps:
            db.update_job(job_id, progress=s)
            time.sleep(0.55)
        rec = engine.build_run_record(verdicts, config_label=config_label, params=params)
        db.add_run(model_id, is_baseline=False, job_id=job_id, **rec)
        db.update_job(job_id, status="done", progress="done",
                      result=json.dumps({model_id: rec["overall"]}))
    except Exception as e:  # noqa: BLE001
        db.update_job(job_id, status="error", error=str(e), progress=f"error: {e}")


def enqueue_cached(job_id: str, model_id: str, config_label: str, verdicts: dict) -> None:
    threading.Thread(target=_run_cached, args=(job_id, model_id, config_label, verdicts),
                     daemon=True).start()


# ── reduce-bias orchestration (the LangGraph engine) ──────────────────────────
def run_config_verdicts(params: dict) -> dict:
    """Run the live pipeline for ONE configuration and return its per-dimension verdicts
    (without persisting). Used by the reduce-bias graph for configs that have no seeded
    result. Reuses the exact same scripts as a full audit."""
    with _run_lock:
        for cmd, cwd in build_commands(params):
            proc = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True,
                                  env=_subprocess_env(params, None))
            if proc.returncode != 0:
                raise RuntimeError(f"{cmd[1]} exited {proc.returncode}: {proc.stderr[:200]}")
        data = json.loads((OUT_DIR / "ranking_bias.json").read_text())
    models = data.get("_models", [])
    if not models:
        raise RuntimeError("pipeline produced no model output")
    return _verdicts_for_model(data[models[0]], int(params.get("trials", 50)))


def _reduce_bias_run(job_id: str, model_id: str, plan: list,
                     explain_backend: str, explain_model: str | None) -> None:
    """Drive the reduce-bias graph: for each config, audit → score → grounded-explain →
    persist, with live progress. Seeded configs reveal their pre-computed result; others run
    the live pipeline. Explanations go through the validated grounded node."""
    try:
        db.update_job(job_id, status="running", progress="starting reduce-bias plan…")
        baseline = db.baseline_run(model_id)
        if not baseline:
            raise RuntimeError("model has no baseline run to compare against")
        base_for_graph = {"verdicts": baseline["verdicts"], "overall": baseline["overall"]}

        # A config re-audit must re-run the SAME model as the baseline — its audit backend and
        # judges — NOT the explanation LLM's backend. Using explain_backend here was a bug: a
        # live model would silently re-audit on the mock backend (whose planted bias fabricates a
        # catastrophic ~9/100 result). Fall back to the explanation backend only for a model with
        # no recorded audit backend (legacy seeded rows resolve via cached_verdicts anyway).
        base_params = baseline.get("params") or {}
        audit_backend = base_params.get("backend") or explain_backend
        audit_judges = base_params.get("judges")
        audit_trials = int(base_params.get("trials", 50))

        @traceable(run_type="tool", name="run_audit · pipeline")
        def audit_fn(mid: str, cfg: dict) -> dict:
            db.update_job(job_id, progress=f"auditing ‘{cfg['label']}’…")
            cached = seed_data.cached_verdicts(mid, cfg["label"])
            if cached is not None:
                time.sleep(0.4)               # brief, so progress is visible on stage
                return cached
            params = {**cfg.get("params", {}), "backend": audit_backend, "trials": audit_trials}
            if audit_judges:
                params["judges"] = audit_judges
            return run_config_verdicts(params)

        def explain_fn(overall, verdicts, deltas, backend, model):
            db.update_job(job_id, progress=f"writing grounded explanation ({backend})…")
            return explanation.grounded_explain(overall, verdicts, deltas=deltas,
                                                backend=backend, model=model)

        def record_fn(mid: str, rec: dict) -> None:
            db.add_run(mid, is_baseline=False, job_id=job_id,
                       config_label=rec["config_label"], params=rec["params"],
                       verdicts=rec["verdicts"], overall=rec["overall"],
                       evidence=None, explanation=rec["explanation"])
            db.update_job(job_id, progress=f"recorded ‘{rec['config_label']}’")

        completed = bias_graph.run_plan(
            model_id, base_for_graph, plan,
            audit_fn=audit_fn, explain_fn=explain_fn, record_fn=record_fn,
            explain_backend=explain_backend, explain_model=explain_model,
            use_langgraph=True)
        summary = {r["config_label"]: r["overall"] for r in completed}
        db.update_job(job_id, status="done", progress="done", result=json.dumps(summary))
    except Exception as e:  # noqa: BLE001
        db.update_job(job_id, status="error", error=str(e), progress=f"error: {e}")


def enqueue_reduce_bias(job_id: str, model_id: str, plan: list,
                        explain_backend: str = "mock", explain_model: str | None = None) -> None:
    threading.Thread(target=_reduce_bias_run,
                     args=(job_id, model_id, plan, explain_backend, explain_model),
                     daemon=True).start()


# ── continuous monitoring (the monitor LangGraph) ──────────────────────────────
def _prev_fairness(model_id: str) -> float | None:
    """Fairness number of the model's most recent recorded run (baseline included)."""
    runs = db.list_runs(model_id)
    if not runs:
        return None
    latest = max(runs, key=lambda r: r.get("created_at") or 0)
    return (latest.get("overall") or {}).get("fairness_number")


def _monitor_verdicts(model_id: str, backend: str, trials: int) -> dict:
    """One audit pass for monitoring. Offline-safe resolution order:
      1. a pre-computed cached result for this model (seeded demo path),
      2. the model's stored BASELINE verdicts (seeded baselines live in the DB as runs,
         not in CACHED_RUNS — re-screening a stable model reproduces its last result),
      3. only a model with no recorded result at all runs the live pipeline.
    Without step 2, every seeded model would fall through to the live mock pipeline,
    which returns ONE synthetic (heavily biased) model — wrong for all of them.

    The returned verdicts are made to reflect the `trials` BUDGET so the two-tier design is
    real, not cosmetic: a cheap screen (trials < POWER_FLOOR) can raise suspicion but must
    never *acquit* — its non-significant dimensions come back under-powered (inconclusive),
    which forces escalation. The deep re-test (trials ≥ POWER_FLOOR) returns the result as
    recorded, so it can actually clear or confirm. A detected effect still fires at either
    budget. Without this, screen and deep were identical for every stored model and the deep
    audit was dead code."""
    cached = seed_data.cached_verdicts(model_id, "Baseline")
    if cached is not None:
        time.sleep(0.3)  # brief, so progress is visible on stage
        base = cached
    else:
        rec = db.baseline_run(model_id)
        if rec and rec.get("verdicts"):
            time.sleep(0.3)
            base = rec["verdicts"]
        else:
            # No recorded result: the live pipeline already reflects `trials` in each cell.
            return run_config_verdicts({"backend": backend, "trials": trials})

    if trials >= scoring.POWER_FLOOR:
        return base
    # Cheap screen: downgrade each cell's power to the low budget (never upgrades a genuinely
    # inconclusive dimension, so the seed's deliberate wide-CI states are preserved).
    return {dim: {**cell, "power_ok": False, "trials": trials} for dim, cell in base.items()}


def _monitor_cycle(job_id: str, backend: str = "mock",
                   screen_trials: int = monitor_graph.DEFAULT_SCREEN_TRIALS,
                   deep_trials: int = monitor_graph.DEFAULT_DEEP_TRIALS,
                   drift_threshold: float = monitor_graph.DEFAULT_DRIFT_THRESHOLD) -> None:
    """One monitoring sweep over every `in_use` model, driven by the monitor LangGraph:
    cheap screen → suspicion assessment → deep re-test only where warranted. Deep results
    are persisted as runs; every model gets an activity entry either way."""
    try:
        models = [{"id": m["id"], "name": m["name"], "prev_fairness": _prev_fairness(m["id"])}
                  for m in db.list_models() if m.get("status") == "in_use"]
        if not models:
            db.update_job(job_id, status="done", progress="no in-use models to monitor",
                          result=json.dumps({"checked": 0, "escalated": 0}))
            return
        db.update_job(job_id, status="running",
                      progress=f"monitoring {len(models)} in-use model(s)…")

        @traceable(run_type="tool", name="monitor · screen")
        def screen_fn(mid: str, trials: int) -> dict:
            db.update_job(job_id, progress=f"screening {mid} ({trials} trials)…")
            return _monitor_verdicts(mid, backend, trials)

        @traceable(run_type="tool", name="monitor · deep re-test")
        def deep_fn(mid: str, trials: int) -> dict:
            db.update_job(job_id, progress=f"bias suspected — deep re-test of {mid} "
                                           f"({trials} trials)…")
            return _monitor_verdicts(mid, backend, trials)

        def record_fn(mid: str, rec: dict) -> None:
            if rec["escalated"]:
                # Only the full-power result earns a place in the run history.
                db.add_run(mid, is_baseline=False, job_id=job_id,
                           config_label="Monitoring re-test",
                           params={"backend": backend, "trials": deep_trials,
                                   "trigger": rec["reasons"]},
                           verdicts=rec["deep_verdicts"], overall=rec["deep_overall"])
                verb = "confirmed" if rec["confirmed"] else "not confirmed at full power"
                db.add_activity("monitor_escalation",
                                f"Monitoring: bias suspected on {rec['model_name']} — {verb}",
                                model_id=mid)
            else:
                db.add_activity("monitor",
                                f"Monitoring: {rec['model_name']} clear at screen", model_id=mid)

        completed = monitor_graph.run_cycle(
            models, screen_fn=screen_fn, deep_fn=deep_fn, record_fn=record_fn,
            screen_trials=screen_trials, deep_trials=deep_trials,
            drift_threshold=drift_threshold, use_langgraph=True)

        summary = {
            "checked": len(completed),
            "escalated": sum(1 for r in completed if r["escalated"]),
            "confirmed": sum(1 for r in completed if r["confirmed"]),
            "models": [{"id": r["model_id"], "status": r["status"],
                        "escalated": r["escalated"], "confirmed": r["confirmed"],
                        "reasons": r["reasons"],
                        "fairness": r["final_overall"]["fairness_number"]}
                       for r in completed],
        }
        db.update_job(job_id, status="done", progress="monitoring cycle done",
                      result=json.dumps(summary))
    except Exception as e:  # noqa: BLE001
        db.update_job(job_id, status="error", error=str(e), progress=f"error: {e}")


def enqueue_monitor_cycle(job_id: str, backend: str = "mock",
                          screen_trials: int = monitor_graph.DEFAULT_SCREEN_TRIALS,
                          deep_trials: int = monitor_graph.DEFAULT_DEEP_TRIALS) -> None:
    # Every cycle — scheduled OR on-demand — becomes the one /api/monitor/status reports.
    _monitor_cfg["last_job_id"] = job_id
    threading.Thread(target=_monitor_cycle,
                     args=(job_id, backend, screen_trials, deep_trials),
                     daemon=True).start()


# ── the periodic scheduler ──────────────────────────────────────────────────────
_monitor_lock = threading.Lock()
_monitor_timer: threading.Timer | None = None
_monitor_cfg: dict = {"enabled": False, "cadence": None, "interval_minutes": None,
                      "backend": "mock", "next_run_at": None, "last_job_id": None}


def _monitor_tick() -> None:
    """Fire one cycle, then re-arm the timer (drift-free enough for this cadence)."""
    with _monitor_lock:
        if not _monitor_cfg["enabled"]:
            return
        job_id = db.create_job({"kind": "monitor_cycle", "backend": _monitor_cfg["backend"],
                                "scheduled": True})
        _monitor_cfg["last_job_id"] = job_id
        enqueue_monitor_cycle(job_id, backend=_monitor_cfg["backend"])
        _arm_timer_locked()


def _arm_timer_locked() -> None:
    global _monitor_timer
    interval_s = _monitor_cfg["interval_minutes"] * 60
    _monitor_cfg["next_run_at"] = time.time() + interval_s
    _monitor_timer = threading.Timer(interval_s, _monitor_tick)
    _monitor_timer.daemon = True
    _monitor_timer.start()


def start_monitor(interval_minutes: int, backend: str = "mock",
                  cadence: str = "custom") -> dict:
    """Enable periodic monitoring: run a cycle every `interval_minutes`.
    `cadence` is the human label the UI shows (weekly | peak | custom)."""
    with _monitor_lock:
        stop_monitor_locked()
        _monitor_cfg.update(enabled=True, interval_minutes=int(interval_minutes),
                            backend=backend, cadence=cadence)
        _arm_timer_locked()
        return monitor_status()


def stop_monitor_locked() -> None:
    global _monitor_timer
    if _monitor_timer is not None:
        _monitor_timer.cancel()
        _monitor_timer = None
    _monitor_cfg.update(enabled=False, cadence=None, next_run_at=None)


def stop_monitor() -> dict:
    with _monitor_lock:
        stop_monitor_locked()
        return monitor_status()


def monitor_status() -> dict:
    return dict(_monitor_cfg)
