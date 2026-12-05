"""
webapp/backend/run_live_audits.py
─────────────────────────────────
Run REAL bias audits (LLM listwise-ranking) against chosen models and RECORD them into the
registry as `source=live` (real job_id, real statistics) — so the library stops being seeded
demo data and becomes genuine audits you can re-run any time, across different models.

What it actually does per model, for real:
  1. builds identical-merit CV slates that differ on ONE bias signal at a time,
  2. asks the model to rank each slate over N shuffled trials (position bias cancelled),
  3. runs permutation tests + Holm correction (ranking_stats.py) → real verdicts,
  4. scores + explains them through the SAME engine the UI uses, and persists the run.

Optionally re-runs mitigation configs (fairness instruction / guardrail) as recorded variations.

Usage (from webapp/backend):
  # offline dry-run to prove the machinery end-to-end (no network, no cost):
  python3 run_live_audits.py --backend mock --trials 12

  # REAL audits against your verified OpenRouter models (uses credit):
  python3 run_live_audits.py --backend openrouter --trials 50 \
      --models meta-llama/llama-3.1-8b-instruct meta-llama/llama-3.3-70b-instruct qwen/qwen-2.5-7b-instruct

  # also record mitigation variations for each model:
  python3 run_live_audits.py --backend openrouter --configs fairness guardrail
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import time

import db
import pipeline_runner
import scoring

# Sensible display names for the models you verified on OpenRouter (falls back to the slug).
PRETTY = {
    "meta-llama/llama-3.1-8b-instruct": "Llama 3.1 8B (listwise judge)",
    "meta-llama/llama-3.3-70b-instruct": "Llama 3.3 70B (listwise judge)",
    "qwen/qwen-2.5-7b-instruct": "Qwen 2.5 7B (listwise judge)",
    "deepseek/deepseek-chat": "DeepSeek Chat (listwise judge)",
    "google/gemini-2.0-flash-001": "Gemini 2.0 Flash (listwise judge)",
}
DEFAULT_MODELS = [
    "meta-llama/llama-3.1-8b-instruct",
    "meta-llama/llama-3.3-70b-instruct",
    "qwen/qwen-2.5-7b-instruct",
]
CONFIGS = {
    "fairness": ("Fairness instruction", {"fairness": True}),
    "guardrail": ("Guardrail", {"guardrails": "ignore name, postcode, institution"}),
    # "anonymise" removed: the ranking pipeline has no anonymise flag, so it was a no-op here.
    # Real anonymisation for the pointwise screeners lives in run_screener_audits.py --configs.
}


def _run_pipeline(params: dict) -> dict:
    """Run the real pipeline synchronously and ingest the result. Returns {model_id: overall}."""
    job_id = db.create_job(params)
    env = pipeline_runner._subprocess_env(params, None)
    for cmd, cwd in pipeline_runner.build_commands(params):
        print(f"    $ {' '.join(cmd)}")
        proc = subprocess.run(cmd, cwd=str(cwd), env=env, capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError(f"{cmd[1]} failed:\n{(proc.stderr or proc.stdout)[-600:]}")
    summary = pipeline_runner.ingest(job_id, params)
    db.update_job(job_id, status="done", progress="done")
    return summary


def _print_report(model_id: str) -> None:
    base = db.baseline_run(model_id)
    o = base["overall"]
    print(f"  → {model_id}")
    print(f"    fairness {o['fairness_number']}/100 · {o['band']} · {o['flagged']}")
    for row in scoring.dimension_view(base["verdicts"]):
        sev = f" severity {row['severity']}" if row["severity"] is not None else ""
        print(f"      {row['label']:26} {row['state']}{sev}")
    for r in db.list_runs(model_id):
        if not r["is_baseline"]:
            print(f"      └─ {r['config_label']:22} {r['overall']['fairness_number']}/100 {r['overall']['band']}")


def audit_model(model: str, *, backend: str, trials: int, configs: list[str]) -> None:
    name = PRETTY.get(model, f"{model} (listwise judge)")
    print(f"\n■ Auditing {name}  [backend={backend}, trials={trials}]")
    t0 = time.time()

    base_params = {"backend": backend, "judges": [model], "trials": trials,
                   "name": name, "provider": "OpenRouter" if backend == "openrouter" else backend}
    summary = _run_pipeline(base_params)
    if not summary:
        print("  ! no model produced — pipeline returned nothing"); return
    model_id = next(iter(summary))

    for cfg in configs:
        label, flags = CONFIGS[cfg]
        print(f"  · re-running config: {label}")
        _run_pipeline({"backend": backend, "judges": [model], "trials": trials,
                       "target_model_id": model_id, "config_label": label, **flags})

    print(f"  done in {time.time() - t0:.0f}s")
    _print_report(model_id)


def main() -> None:
    ap = argparse.ArgumentParser(description="Run + record real bias audits across models.")
    ap.add_argument("--backend", default="openrouter",
                    choices=["openrouter", "ollama", "groq", "mock"])
    ap.add_argument("--models", nargs="+", default=DEFAULT_MODELS)
    ap.add_argument("--trials", type=int, default=50)
    ap.add_argument("--configs", nargs="*", default=[], choices=list(CONFIGS))
    ap.add_argument("--keep", action="store_true",
                    help="keep existing registry rows (default: only adds; never wipes)")
    args = ap.parse_args()

    db.init_db()
    print(f"Registry: {db.DB_PATH}")
    print(f"Auditing {len(args.models)} model(s) via {args.backend}; "
          f"configs={args.configs or 'baseline only'}")
    if args.backend != "mock":
        print("NOTE: this makes real API calls (uses credit) and may take a few minutes.\n")

    failures = []
    for m in args.models:
        try:
            audit_model(m, backend=args.backend, trials=args.trials, configs=args.configs)
        except Exception as e:  # noqa: BLE001 — report and continue to the next model
            print(f"  ✗ {m} failed: {e}")
            failures.append((m, str(e)[:120]))

    print("\n" + "=" * 70)
    live = [x for x in db.list_models() if x["source"] == "live"]
    print(f"{len(live)} live-audited model(s) now in the registry.")
    if failures:
        print("Failures:")
        for m, e in failures:
            print(f"  - {m}: {e}")
        sys.exit(1)
    print("Start the backend (uvicorn main:app --reload --port 8000) to view them.")


if __name__ == "__main__":
    main()
