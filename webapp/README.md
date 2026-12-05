# Meridian Web App

Diagnosis-first front end for the Meridian bias-audit pipeline. The existing Python
pipeline (`CV Screening/`, `Bias Scoring/`) is the engine; the backend wraps it and never
reimplements the analysis. See [`docs/specs/`](../docs/specs/) for the product (`Sitemap.md`),
visual (`DESIGN_SPEC.md`) and engineering (`BUILD_SPEC.md`) specs.

## Surfaces (the locked IA)

- **Home** (`/`) — overview: portfolio stats, best model, models in use, recent activity and
  the monitoring panel.
- **Models** (`/models`) — the registry: model cards with multi-select filters, the
  "Audit a model" drawer and a side-by-side **Compare** view (`/compare`).
- **Model report** (`/models/[id]`) — the heart: verdict → dimension band → evidence →
  reduce-bias **run history** (configs you re-run, recorded; headline band + per-dimension
  deltas shown together so "bias moved, not removed" is visible).
- **Test a CV** (`/test-cv`) — the live path: score one CV across models, flip a single
  signal (name / postcode / institution) or anonymise all PII, and watch each score move.
- **Settings** (`/settings`) — inference backend + appearance.

There is no chat assistant. LangGraph is the audit *engine* (`backend/engine.py`), not a
page: it orchestrates the reduce-bias loop and generates grounded-by-construction
explanations — it never computes statistics or the risk score.

```
webapp/
  backend/     FastAPI — wraps run_ranking.py + ranking_stats.py + live CV scoring; SQLite registry
    db.py            models / runs / jobs tables
    scoring.py       pure, deterministic risk-score math (per-dimension state + fairness number)
    engine.py        grounded explanations + run-vs-baseline deltas (the LangGraph-shaped layer)
    pipeline_runner.py  shells to the pipeline for live audits; async jobs with progress
    seed_data.py     seeds the three real findings on first run (source=seeded)
    cv_scorer.py     Test-a-CV: multi-model live scoring + counterfactual swaps
  frontend/    Next.js (app router, JS) — Home / Models / report / Test a CV / Settings
    lib/api.js       thin fetch client with offline seed fallback
    lib/seed.js      faithful snapshot of the backend shapes (demo + offline dev)
    lib/jobs.js      global job store powering the bottom JobProgressStrip
```

## Run it locally (two terminals)

### 1. Backend (port 8000)
```bash
cd webapp/backend
pip install -r requirements.txt
uvicorn main:app --reload --port 8000
```
The backend shells out to the pipeline, so the pipeline's Python deps must be importable
from the repo root (`scikit-learn`, `numpy`). `sentence-transformers` enables the second
live model in Test a CV (embedding similarity) — installed via `requirements.txt`; it
downloads `all-MiniLM-L6-v2` (~80 MB) from HuggingFace on first run, then caches locally.
For real model audits, set the relevant key first (e.g. `export GROQ_API_KEY=...`) or have
Ollama running.

### 2. Frontend (port 3000)
```bash
cd webapp/frontend
npm install
npm run dev
```
Open http://localhost:3000. (Override the API URL with `NEXT_PUBLIC_API_URL` if the backend
isn't on :8000.) If the backend is down, the UI falls back to seeded data so everything
still renders — except the Test-a-CV live path, which needs the API.

## First run

The DB seeds itself from the three real findings (Llama 3.1 8B, MiniLM embedder, TF-IDF
keyword) as `source=seeded`, so the Models page is populated and honest immediately — the
demo never waits. Start audits with **backend = mock** to exercise the live flow offline
(config → progress strip → new run with deltas); switch to `groq` (hosted, free) or
`ollama` (local) for real results.

## How it maps to the pipeline
- `POST /api/audits` → `run_ranking.py … && ranking_stats.py` (serialised; one audit at a
  time), then ingests `outputs/ranking_bias.json` into SQLite via the shared engine path.
- `POST /api/models/{id}/reaudit` → appends a config run to a model; seeded models with a
  pre-computed result for that config reveal it (with realistic progress) so the demo is
  offline-safe and honest.
- Tuning toggles → `--fairness / --guardrails / --system-prompt` on `run_ranking.py`.

## API
```
GET  /api/health
GET  /api/models                  registry cards (seeded + live)
GET  /api/models/{id}             full report (verdict, dimensions, evidence, runs, available configs)
GET  /api/models/{id}/runs        run history + not-yet-run configs
POST /api/models/{id}/reaudit     re-run one configuration → { job_id }
POST /api/audits                  audit a new model → { job_id }
GET  /api/audits/{job_id}         job status + progress
GET  /api/model-options           selectable backends + models + config menu (for the drawer)
POST /api/cv/score                Test-a-CV: multi-model scores + counterfactual
```

## Tests
```bash
cd webapp/backend
python3 -m unittest test_scoring -v   # risk-score spine + engine deltas
```

## Notes / next
- v0 serialises jobs and uses fixed output filenames — fine locally; use per-job output
  dirs + a real queue (RQ/Celery) before multi-user deploy.
- API keys for "connect a model" live in session memory only — never persisted or logged.
- Custom-hypothesis statistical test is deferred to Phase 2 (needs the honesty guardrail).
- Deploy: Vercel (frontend) + Render/Railway (backend) + Postgres, inference via Groq — no GPU.
```