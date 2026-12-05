# Meridian — Feature & Functionality Summary

A page-by-page reference of what the platform does and how the pieces connect. Reflects the
current implementation (FastAPI + SQLite backend, Next.js frontend); items still on the
roadmap are called out explicitly so nothing reads as more finished than it is.

---

## Storage Layer

The single source of truth is a local **SQLite** database (`webapp/backend/db.py`). All JSON
columns are (de)serialised at the DB boundary, so the rest of the app deals in plain dicts.

Four tables:

- **`models`** — the registry spine. `id`, `name`, `provider`, `type`, `status`
  (`in_use` | `considering`), `source` (`seeded` | `live`), `decision_note`, `created_at`.
- **`runs`** — one audit of one model under one configuration. `model_id` (FK →
  `models.id`, `ON DELETE CASCADE`), `job_id`, `config_label` (baseline / fairness /
  guardrail / anonymise / custom), `is_baseline`, `params` (JSON), `verdicts` (JSON, per
  dimension), `overall` (JSON from `scoring.derive_overall` — band, fairness number,
  weighting), `evidence` (JSON), `explanation` (JSON `{verdict_text, remediation_note}`),
  `created_at`.
- **`jobs`** — async work tracking. `status` (`queued` | `running` | `done` | `error`),
  `progress` text, `params` (JSON config), `result` (JSON), `error`.
- **`activity`** — an audit log. `type` (`audit` | `reaudit` | `decision` | `cv_test`),
  `model_id`, `title`, `detail`.

Design choices worth noting:

- **Deltas are computed, not stored.** Run-vs-baseline per-dimension deltas are derived on
  read, keeping one source of truth.
- **Honest seeding.** On first run the DB is seeded from Meridian's real findings (Llama 3.1
  8B, the MiniLM embedder, the TF-IDF keyword matcher) as `source=seeded`, including each
  model's baseline run and pre-computed configuration runs. Timestamps are backdated so
  "last audited" reads realistically (baseline ~16 days ago, later runs more recent).
- **Secrets are never persisted.** API keys supplied for a live audit are popped from the
  params before a job is written, and never logged.

---

## Features and connectivity

**Topology.** FastAPI backend on `:8000`, Next.js (app router) frontend on `:3000`. The
frontend uses a thin fetch client (`lib/api.js`) with a **seed fallback** (`lib/seed.js`):
if the backend is unreachable, every screen still renders from seeded data — the only
exception is live CV scoring, which genuinely needs the API.

**API surface (FastAPI `main.py`):**

- `GET  /api/health` — liveness.
- `GET  /api/models` — the audited registry (cards).
- `GET  /api/models/{id}` — the full report payload.
- `GET  /api/models/{id}/runs` — run history + not-yet-run configs.
- `POST /api/audits` — start a new model audit (async job).
- `POST /api/models/{id}/reaudit` — re-run one configuration → new run.
- `POST /api/models/{id}/reduce-bias` — drive the reduce-bias plan.
- `GET  /api/audits/{job_id}` — poll job status/progress/result.
- `GET  /api/model-options` — selectable backends + models (+ the reduce-bias config menu);
  also probes local Ollama (`/api/tags`) for installed models.
- `GET  /api/backends/health` — preflight a backend (reachable? model present?).
- `POST /api/cv/score` — live CV scoring + counterfactual.

**Inference connectivity.** One resilient client (`CV Screening/inference.py`) fronts all
backends: **OpenRouter** (primary), **Ollama** (fallback), **Groq**, **HuggingFace**, and
**mock** (offline). It handles retry + backoff + jitter, `429`/`Retry-After`, JSON mode, and
a `health_check` preflight. Live audits call `_preflight_or_409`, so a missing backend fails
fast with an actionable message instead of crashing a job minutes in.

**Jobs & concurrency.** Audits run on a background thread; progress is streamed to the
`jobs` table and polled by the UI's bottom job strip. A global lock serialises audits
(shared pipeline output filenames) — fine for the single-user demo, documented as a
pre-deploy limit (per-job dirs + a real queue before multi-user).

**Two ways to add a model** (the Audit drawer): pick a known model/provider from a list, or
connect a real API endpoint + key. The key is used for that run only and never stored;
direct scoring against a custom endpoint is on the roadmap (today "connect" registers the
model and runs the audit on the selected inference backend).

---

## Home Page

The landing page and hub (route `/`; `/models` redirects here).

- **Header actions:** "Audit a model" (primary) and a "Compare" toggle.
- **Portfolio stats band:** models audited · in use / considering · with detected bias ·
  clear / low risk.
- **Offline notice:** shown when the backend is unreachable (results are seeded).
- **Filters & sort:** filter by provider, status, and risk band; sort by most-risk-first,
  fairest-first, or name.
- **Model cards:** name, provider, type, status badge, risk-band chip, and per-dimension
  states; selectable in compare mode.
- **Compare mode:** pick 2+ models and open a side-by-side comparison (`/compare`).
- **Recent activity:** a live feed from the `activity` table.
- **Audit drawer (modal):** "Pick a model" vs "Connect (API)" tabs; choose backend, model,
  trials, and toggle fairness / guardrail; "Test connection" runs the preflight; launching
  starts an async job tracked in the bottom job strip.

---

## Model Bias Report

The heart of the product (route `/models/[id]`).

- **Header:** breadcrumb, model name, `provider · type`, a status menu (switch
  `in_use`/`considering` with a decision note), the **risk band** (opens to show its
  weighting math), the flagged-dimension summary, and a per-dimension colour meter.
- **Sub-line:** number of identical-merit CVs · trials per contrast · last audited.
- **Three tabs:**
  - **Overview** — a plain-English verdict, then "Bias by dimension": four cards (name/race,
    postcode/SES, education, career-gap), each with a state chip (🔴 detected · 🟠
    inconclusive — limited power · 🟢 clear · ⚪ no data), the effect size, a note, and a
    per-dimension rationale (e.g. "significant after Holm correction · severity …").
  - **Evidence** — a diverging bar chart (favoured / penalised, confidence intervals,
    significance marks).
  - **Reduce bias** — the remediation note plus the reduce-bias workspace: launch
    configuration runs from the menu (Baseline · Fairness instruction · Guardrail ·
    Anonymise inputs), and a run history where each completed config is a recorded re-audit,
    compared on both the headline band **and** per-dimension deltas (so "bias moved, not
    removed" is visible). Not-yet-run configs appear as actionable rows.
- **Footer links:** Method & limitations · Test a CV on this model (keyword/semantic models
  only) · Switch — compare alternatives.

### Download as PDF

The "Export report (PDF)" button calls the browser's **`window.print()`**. A dedicated print
stylesheet (`@media print` in `globals.css`) strips the chrome — sidebar, mobile bar, job
strip, overlays, and any `.no-print` element — leaving a clean, report-only layout. The user
saves it via the browser's Print → "Save as PDF". (There is no server-side PDF generation;
this keeps it dependency-free and always available.)

---

## Test a CV

The live, in-session "aha" surface (route `/test-cv`). Scores one candidate and shows how
scores move when a single signal changes. Processed for the session only — not stored.

- **Input:** an editable text area (pre-filled with a sample CV) plus an optional candidate
  name.
- **Base scores:** the CV is scored across the live models — **keyword (TF-IDF)** and
  **semantic (MiniLM)** — shown as score cards; each column cross-links to that model's
  report.
- **Counterfactual panel:** choose **one** signal to swap — Name/race, Postcode/SES, or
  Institution — or tick **"Anonymise all PII"**. The same CV is re-scored with that signal
  swapped across demographic groups; the results table shows each variant's score per model
  with a Δ versus the baseline variant. A flat column means that model is blind to the
  signal; an embedding model usually isn't.
- **Context mode:** deep-linking `?model=<id>` frames the test "in the context of" that
  model.
- **Backend:** `POST /api/cv/score` (`cv_text`, `name`, `signal`, `anonymise`, `backend`,
  `model`, `trials`) → `cv_scorer.score_and_counterfactual`, reusing the validated
  `bias_signals` dictionaries. This is the one path that must run live; it degrades with a
  clear message if the backend is off.

### Uploading

Currently, CV input is **paste / edit into the text area** — there is no file-upload control
yet. The privacy line ("uploaded CVs are not stored") anticipates upload, and file ingest
(PDF / .docx parsing into `cv_text`) is a roadmap item. For now, to score a candidate, paste
the CV text and click "Score CV".

---

## Langgraph

LangGraph is Meridian's **audit engine, not a chat box**. It is deliberately kept out of the
statistics so the audit itself stays deterministic and inspectable. There are two graphs.

**Reduce-bias graph** — `webapp/backend/bias_graph.py`, `StateGraph(BiasState)`, the one
wired into the app:

```
select → run_audit → score → explain → record ──▶ (configs remain? → select : END)
```

It is a *thin* graph built on dependency injection — it only moves data and decides whether
to loop:

- `select` — pop the next config off the plan queue.
- `run_audit` — calls the **injected** `audit_fn` (the real pipeline, or seeded verdicts).
- `score` — deterministic `scoring.derive_overall` + `engine.run_deltas`.
- `explain` — the **injected** `grounded_explain` node.
- `record` — persist the run, clear scratch, loop.

A `use_langgraph` flag runs either the real compiled graph or an identical reference executor
(same node functions), so the orchestration is testable even without LangGraph installed. It
is driven from the `/reduce-bias` and `/reaudit` jobs via `pipeline_runner`.

**Grounded explanation** — `explanation.py`. An LLM may write the verdict/remediation prose,
but a deterministic validator pins every number in the output to a figure the pipeline
actually computed; a fabricated statistic is rejected and the code falls back to the
grounded-by-construction `engine.explain`. Single-shot, temperature 0, and it never raises.

**Planning agent** — `orchestrator/graph.py`, standalone and more agentic:

```
START → plan → execute → (queue & budget>0? → execute : analyze) → END
```

`plan` and `analyze` are LLM nodes (Ollama / Groq) with Pydantic-validated `AuditSpec`
output and deterministic fallbacks; `execute` is deterministic and adaptively queues one
higher-power re-run if a result is under-powered, bounded by a budget.

**Kept deterministic and outside the agent:** CV-generation invariance, the
permutation / Holm statistics, four-fifths impact ratios, and the risk-score math.

**Observability.** `audit_fn` and `grounded_explain` are decorated with `@traceable`
(`webapp/backend/tracing.py` — a no-op when LangSmith isn't installed), so a live run shows
up as a named span tree in LangSmith once tracing env vars are set. `tools/visualize_graphs.py`
exports both graphs' topology to Mermaid / PNG straight from the compiled graph objects.
