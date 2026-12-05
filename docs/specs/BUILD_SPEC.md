# Meridian — Build Spec (development phase)

Companion to `Sitemap.md` (what) and `DESIGN_SPEC.md` (how it looks). This is the
**engineering plan**: current state → target, frontend + backend requirements, data model,
API contract, LangGraph scope, and a phased build order with acceptance criteria.

Stack (existing, keep): **Next.js app-router (JS)** frontend · **FastAPI + SQLite** backend
· existing Meridian pipeline scripts (`CV Screening/`, `Bias Scoring/`) invoked, never
reimplemented · **LangGraph** as the audit engine.

---

## 0. Current state vs target (the honest gap)

**What already works**
- Backend runs real audits (`pipeline_runner` shells to `run_ranking.py` → `ranking_stats.py`,
  ingests `outputs/ranking_bias.json` into `profiles`). Async jobs with progress in SQLite.
- `POST /api/cv/score` works: keyword + LLM judge base scores + name counterfactual ranking.
- Frontend has a clean token system and seeded report data (`lib/seed.js`) with the right shape.

**Gaps to close**
1. **Frontend reads seed, not backend.** `lib/api.js getModels()` calls `/api/models`, but the
   backend `/api/models` returns *selectable* models (`{backends, models}`), **not** the audited
   registry. Contract collision — must reconcile (see §3).
2. No **model** entity grouping runs over time; `profiles` are flat. No `status`
   (in use/considering), no `source` (seeded/live), no **run history / config comparison**.
3. No **grounded explanation** generation (verdict/remediation prose is hand-written in seed).
4. **Overview/Models/test-model/assistant** pages don't match the locked IA.
5. Test-a-CV is **name-only** and 2-model; target is multi-model + signal-choice counterfactuals.
6. Pipeline uses **shared output filenames + a global lock** — fine for demo, unsafe for concurrent
   audits.

---

## 1. Frontend requirements

### Routing (target)
- `/` → **Models** (merge current Overview into it). Delete the separate Overview.
- `/models/[id]` → **Model Bias Report** (the heart).
- `/test-cv` → **Test a CV**.
- `/methodology` → diagram-led trust page.
- `/settings`.
- **Remove:** `/assistant`, `/test-model` (its audit-config UI moves into the Models "Audit a
  model" drawer).

### Components to build (see DESIGN_SPEC §3 for visuals)
- `RiskBand` + `ScoreExplainer` (explainability popover — every score opens its math).
- `ModelCard` (collapsed → inline summary, with status + tuned-configs line).
- `RunHistory` (reduce-bias workspace: baseline + runs + not-yet-run rows; headline + per-dim deltas).
- `JobProgressStrip` (global bottom dock; polls `GET /api/audits/{id}`).
- `CounterfactualStrip` (signal choice + anonymise-all).
- `AuditDrawer` (pick-from-list | connect-API tabs + backend/trials/tuning).

### Data layer (`lib/api.js`)
- Keep thin fetch client. Add: `getModel(id)`, `getModelRuns(id)`, `reaudit(id, config)`,
  `scoreCV(payload)`, `getModelOptions()`.
- **Seed fallback:** if the backend is unreachable, fall back to `lib/seed.js` so the demo and
  offline dev still render. (Seed becomes a *fallback*, not the primary source.)
- State: React hooks + SWR-style fetch is enough; no global store needed. Poll jobs every ~1.5s
  while `status ∈ {queued, running}`.

### Conventions
- Stay in JS to match the repo (don't introduce TS mid-stream unless the team commits to a full
  migration). Keep colocated styles + tokens; no new CSS framework. Charts: hand-rolled SVG/CSS
  first (matches current), Recharts only if complexity demands.

---

## 2. Backend requirements

### Engine (LangGraph) — scope is locked
LangGraph is the engine, **not** a chat box (remove `/api/assistant` + `agent/assistant.py`'s
chat role; repurpose the package into engine nodes). It owns exactly:
1. **Swap / reduce-bias orchestration** — given a config, drive: build swapped slate → run audit
   (existing pipeline) → ingest stats → record run → decide whether to branch to another config.
2. **Grounded explanation node** — input = the *computed* verdict numbers; output = the plain-
   English verdict + remediation narrative. **Hard constraint: it may only reference figures present
   in its input.** Validate output against the input numbers; reject/regenerate if it introduces a
   statistic not in scope. Run single-shot, temperature 0.
3. (Phase 2) **Custom-hypothesis intake** — parse a user's suspected signal into a swap spec.

**Kept deterministic and OUTSIDE the agent:** CV-invariance checks, permutation/Holm statistics,
four-fifths, and the **risk-score math**. Authority of the audit depends on these being
reproducible and inspectable.

### Risk-score derivation (must be a pure, documented function)
- Input: per-dimension `{delta_vs_chance, p_holm, significant, power}`.
- Per-dimension state: detected / inconclusive(limited power) / clear / no-data.
- **Overall = worst weighted dimension**, with race & SES weighted heavier than education-prestige.
- Output: a **band** (Low/Moderate/High) *and* the underlying **fairness number** + the weighting
  used — both returned so `ScoreExplainer` can show the math. Document the formula in Methodology.

### Concurrency / jobs
- Async job model already exists (`jobs` table + background thread + progress streaming). Before
  any multi-user/deploy: **per-job output directories** (stop sharing `outputs/ranking_*.csv`) and
  a real queue (RQ/Celery). For the demo, the global lock is acceptable — document the limit.

### Seeding
- On first run, **seed the DB from the real findings** (the three models in `lib/seed.js`:
  Llama 3.1 8B, MiniLM embedder, TF-IDF keyword) as `source=seeded`, including their baseline run +
  any pre-computed config runs — so `GET /api/models` is populated and honest on day one and the
  demo never waits.

---

## 3. Data model (SQLite now, Postgres-ready)

Extend the current `jobs` + `profiles` schema:

```
models                                  -- NEW: the registry spine
  id            TEXT PK                  -- e.g. "llama-3-1-8b"
  name, provider, type
  status        TEXT                     -- in_use | considering
  source        TEXT                     -- seeded | live
  created_at

runs            (was `profiles`)         -- one audit of one model under one config
  id            PK
  model_id      FK → models.id
  job_id        FK → jobs.id
  config_label  TEXT                     -- baseline | fairness | guardrail | anonymise | custom
  params        JSON
  is_baseline   BOOL
  verdicts      JSON                     -- per-dim {delta_vs_chance, p_holm, significant, baseline, power}
  overall       JSON                     -- {band, tone, fairness_number, weighting, flagged}
  explanation   JSON                     -- {verdict_text, remediation_note}  (grounded, generated)
  created_at

jobs            (keep as-is)             -- queued|running|done|error, progress, result, params
```

Run-history deltas (per dimension, run vs baseline) are **computed**, not stored — keep one source
of truth.

---

## 4. API contract (target)

Reconcile the collision: `/api/models` = **the audited registry** (what the cards need);
selectable backends/models for the drawer move to `/api/model-options`.

> Reconciliation notes (from current code):
> - An `/api/registry` endpoint already exists (returns flat `profiles`). Consolidate: it
>   becomes the basis of the new `/api/models` registry shape, then retire `/api/registry`
>   (or alias it during migration).
> - `test-model/page.js` currently consumes the *old* `/api/models` (`{backends, models}`).
>   That page is being removed; its data need maps to the new `AuditDrawer` → `/api/model-options`.
> - `cv_scorer.py` imports `KeywordScreener` + `LLMJudgeScreener`; add
>   `from model_b_semantic import SemanticScreener` for the second instant model (§5).

```
GET  /api/health                         → { ok }

GET  /api/models                         → [ ModelCard ]   the registry (seeded + live)
        ModelCard = { id, name, provider, type, status, source,
                      overall:{band,tone,flagged}, dimensions:[{key,state,effect,group}],
                      tuned:[config_label], latest_run_id }

GET  /api/models/{id}                    → full report
        { ...model, baseline_run, evidence:[...], runs:[ RunSummary ] }

GET  /api/models/{id}/runs               → [ RunSummary ]  (history + not-yet-run configs)
        RunSummary = { id, config_label, status, overall, dim_deltas:[{key,delta,direction}], created_at }

POST /api/models/{id}/reaudit  {config}  → { job_id }      re-run one config → new run
POST /api/audits               {config}  → { job_id }      audit a new model (exists; extend)
GET  /api/audits/{job_id}                → { status, progress, error, result? }  (exists)

GET  /api/model-options                  → { backends:[...], models:[...] }   (was /api/models)

POST /api/cv/score             {payload} → multi-model scores + counterfactual  (exists; extend §5)

-- removed: POST /api/assistant
```

`config` for audits/reaudit (extends existing `AuditConfig`): `{ backend, judges[], trials, role?,
fairness?, guardrails?, system_prompt? }` plus, for "connect", `{ endpoint, api_key }`
(store key in memory/session only — never persist to the DB).

---

## 5. Test a CV — the live path (build risk; de-risk early)

This is the only surface that **must be live** (its value is being live). Requirements:
- Extend `cv_scorer.py`: base scores across **keyword (TF-IDF) + embedding (MiniLM) + optional LLM
  judge** — embedding gives a second instant model so "differs across models" is real, not seeded.
- Counterfactual beyond name: support **signal choice** (name group / postcode tier / institution)
  and **anonymise-all** (strip PII). Reuse `bias_signals.py` dictionaries for swaps.
- Interpret variance **through saved profiles** ("Model X scores lower; X has known SES bias").
- Latency budget for the demo: keyword + embedding instant (< ~1s); LLM lazy, behind a spinner.
- Privacy: process in-session, **do not store** uploaded CVs.

**Acceptance:** paste a CV → see ≥2 live model scores → flip a signal → watch each score move,
on stage, without seeded data. Test this end-to-end before polishing other screens.

---

## 6. Build order (phased)

**Phase 0 — Foundation & contract** *(unblocks everything)*
- Reconcile API: `/api/models` = registry; add `/api/model-options`; wire `lib/api.js` with seed
  fallback. Migrate `profiles → runs` + add `models` table. Seed DB from real findings.
- Frontend IA cleanup: merge Overview into Models; delete `/assistant`, `/test-model`.
- *Done when:* Models page renders the registry from the backend (seed fallback when offline).

**Phase 1 — Model Report (the heart)**
- `/models/[id]`: verdict + dimension band + evidence from the registry; `RiskBand` +
  `ScoreExplainer`; risk-score function implemented + documented.
- *Done when:* every score on the page can open and show its underlying fairness number + weighting.

**Phase 2 — Reduce-bias loop**
- `RunHistory` + `POST /api/models/{id}/reaudit`; not-yet-run configs as actionable rows;
  `JobProgressStrip` (bottom dock, persists across nav); `AuditDrawer` (list | connect).
  LangGraph orchestration + grounded explanation node wired here.
- *Done when:* run a config → progress strip → new run appears → headline + per-dim deltas show,
  and a "bias moved not removed" case is visibly distinguishable.

**Phase 3 — Test a CV (live)** — *consider doing first if it's the demo's hero moment*
- Multi-model live scoring + `CounterfactualStrip` per §5.

**Phase 4 — Methodology + Settings + Export**
- Diagram-led Methodology (incl. risk-score derivation diagram); Settings; **Export report (PDF)**.

**Phase 5 (later) — Custom hypothesis test** (deferred per Sitemap; needs the honesty guardrail).

---

## 7. Non-functional requirements
- **Explainability:** no number appears without a traceable source; the grounded-explanation node
  must not invent statistics (validated).
- **Honesty:** "inconclusive / limited power" never renders as green/clear anywhere.
- **Reproducibility:** stats + score math deterministic; LLM judges at temperature 0.
- **Demo resilience:** every screen renders from seeded data with the backend down, except the
  Test-a-CV live path (which must actually run).
- **Security:** API keys for "connect a model" live in session memory only, never persisted/logged.
- **Concurrency:** document the single-audit lock; per-job output dirs + real queue before deploy.

## 8. Testing
- Unit: risk-score derivation + weighting (table of inputs → expected band); per-dimension state
  classifier; delta computation run-vs-baseline.
- Contract: each endpoint returns the documented shape; seed fallback triggers on backend down.
- Guardrail test: feed the explanation node known numbers; assert output contains no statistic
  absent from the input.
- E2E (the demo path): audit/seeded model → open report → run a config → see deltas; and the
  Test-a-CV live counterfactual.
```
