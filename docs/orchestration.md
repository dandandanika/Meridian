# Reduce-Bias Orchestration (LangGraph) & Grounded Explanation

How Meridian drives the reduce-bias loop as a real LangGraph graph, and how it turns the
computed numbers into readable prose **without ever inventing a statistic**. Companion to
`inference-reliability.md` (the resilient model client this builds on).

---

## 1. What it does

Given a model and a **plan** of configurations to try (fairness instruction · guardrail ·
anonymise inputs · …), the engine runs, for each one:

```
   select → run_audit → score → explain → record ──▶ (loop while configs remain) ──▶ END
```

- **select** — take the next configuration from the plan.
- **run_audit** — produce that config's per-dimension verdicts (seeded result if the model has
  one, else the live pipeline).
- **score** — `scoring.derive_overall` (the band + fairness number) and `engine.run_deltas`
  (per-dimension change vs the baseline). *Deterministic — the graph never invents maths.*
- **explain** — the **grounded explanation node** writes the plain-English verdict + remediation.
- **record** — persist the run (so it joins the comparison history) and stream progress.

The result is the product's core moment made repeatable: each completed run shows the **headline
band** *and* the **per-dimension deltas**, so "bias moved, not removed" (a dimension improving
while another worsens) is impossible to miss.

## 2. Why LangGraph — and the hard boundary

The loop is stateful, branching and re-runnable, which is what LangGraph is for. But the engine
keeps the **statistics and the risk-score math OUTSIDE the agent** — an unexplainable
orchestrator inside an *explainability* tool would be self-defeating. So the nodes only move data
and decide whether to branch; they call the deterministic, inspectable functions to do the actual
computing.

Implementation: `webapp/backend/bias_graph.py`

- `make_nodes(audit_fn, explain_fn, record_fn)` — the five node functions, dependencies
  **injected** (so the loop is unit-tested with fast fakes — no pipeline, no LLM).
- `build_graph(...)` — wires those same nodes into a real `langgraph.StateGraph` and compiles it.
- `run_plan(..., use_langgraph=True)` — drives the **compiled graph**; `use_langgraph=False`
  runs an identical reference executor (same nodes), so the logic is covered even without the
  framework installed. A test asserts the two paths produce identical results.

## 3. The grounded explanation node (the safety-critical part)

`webapp/backend/explanation.py`. An LLM may *write* the verdict, but it is structurally
prevented from inventing statistics:

1. `allowed_facts(overall, verdicts, deltas)` — assembles **exactly** the figures the pipeline
   computed (fairness number, per-dimension effects/deltas, counts) into a whitelist.
2. `build_prompt(facts)` — a tight, single-shot prompt (temperature 0, via the resilient client)
   that gives the model only those numbers and asks for a JSON `{verdict, remediation}`.
3. `validate(text, facts)` — extracts every number in the model's output and checks each against
   the whitelist. Decimals must sit on a real figure (tight absolute floor + 2% relative, so
   `75 ≈ 74.5` rounding passes but `0.003 ≈ 0.05` fabrication does not); small structural
   integers and the 0–100 scale are allowed so ordinary phrasing doesn't false-trip.
4. `grounded_explain(...)` — if the model fabricates a statistic (after one retry), or the
   backend errors, or returns junk, it **falls back** to `engine.explain()` (grounded by
   construction). It returns `source: "llm"` or `"deterministic"` and **never raises**.

Net effect: the LLM can only ever make the prose *nicer*, never *less true*. Worst case, the
report shows the deterministic explanation.

## 4. API & UI

```
POST /api/models/{id}/reduce-bias
     { configs: ["Guardrail","Anonymise inputs"], explain_backend: "openrouter", explain_model: "…" }
     → { job_id, status, n_configs }          # runs the graph in a background job; progress streams
```

- Validates the model + baseline + configs up front (404 / 409 / 400); preflights a live
  explanation backend (reuses the reliability layer) so it fails fast, not mid-run.
- Frontend: the **`ReduceBiasPanel`** on the model report lets you select the configurations to
  run as a plan and **choose the explanation model/backend** (with a "Test connection" check).
  Completed runs show their grounded prose in `RunHistory`, badged **AI-written · grounded** or
  **rule-based** so the reader always knows which produced the text.

## 5. Test ladder (TDD, all green)

```bash
cd webapp/backend && python3 -m unittest \
  test_explanation test_bias_graph test_api_reduce_bias -v
```

### `test_explanation.py` — the grounding guarantee (13 tests)
Facts extraction & number parsing; the validator **accepts** grounded prose and rounding, and
**rejects** invented percentages, fabricated effect sizes and made-up p-values; `grounded_explain`
uses a valid LLM answer, but falls back to deterministic on hallucination / inference error /
unparseable output / mock backend.

### `test_bias_graph.py` — the orchestration (11 tests)
Each node in isolation (select/run_audit/score/explain/record) and the router (loop then end);
the reference executor runs a 2-config plan and records results; the **"bias moved" case is
visible**; an injected `record_fn` persists each run; and the **real compiled LangGraph graph
produces the identical result to the reference executor** (skipped only if `langgraph` is absent).

### `test_api_reduce_bias.py` — the endpoint + persistence (5 tests)
Valid plan is queued; `Baseline` is filtered out (400); unknown model 404s; `mock` skips
preflight; and an end-to-end test runs the graph against a real temp DB and asserts a **grounded
run record is written** that the report can read.

## 6. Install note

The graph uses LangGraph: `pip install langgraph` (added to `webapp/backend/requirements.txt`).
If it isn't installed, `run_plan` automatically uses the reference executor — the feature still
works, you just don't get the LangGraph runtime/visualisation.

---

## 7. Continuous monitoring — the third LangGraph (`webapp/backend/monitor_graph.py`)

Deployed models drift (provider weight swaps, prompt changes, data shift), so `in_use` models
are re-checked on a cadence — cheaply — and escalated to a full-power audit ONLY when
something looks off:

```
load → select → screen → assess ──(clear)──────────────▶ record ─▶ (loop │ END)
                            └──(suspected / detected)──▶ deep_audit ─┘
```

* **screen** — a cheap audit (default **15 trials**, deliberately below `POWER_FLOOR=40`):
  a smoke alarm, not a verdict.
* **assess** — the pure rule `assess_result(overall, prev_fairness, drift_threshold)`:
  `detected` when the screen itself flags a dimension; `suspected` when axes are
  under-powered at screen budget (inconclusive never acquits) or the fairness number
  dropped ≥ 5 points vs the model's last recorded run (drift); `clear` otherwise.
* **deep_audit** — full-power re-test (default **50 trials**), run only on escalation.
  Its result is what counts (`confirmed` = deep test still finds significant bias) and is
  persisted to run history as `config_label="Monitoring re-test"` with the trigger reasons
  in `params`. Clear screens only write an activity row — no run-history spam.

Same architecture rules as the reduce-bias graph: all statistics come from the injected
audit fns + `scoring.derive_overall`; the graph only moves data and branches. Offline-safe
audit resolution: cached seed result → the model's stored baseline verdicts → live pipeline.

**API** — `POST /api/monitor/run` (one cycle now, `{backend, screen_trials, deep_trials}`),
`POST /api/monitor/schedule` (`{enabled, interval_minutes, backend}` — a daemon timer fires a
cycle each interval), `GET /api/monitor/status` (schedule + tracing state + last cycle
summary). Progress streams via the standard job endpoint. The homepage renders the last
cycle in `components/MonitorPanel.js` (per-model clear/suspected/detected + a "Run cycle
now" button that polls live).

**Studio** — graph name `monitor` in `webapp/backend/langgraph.json`
(`monitor_graph_studio.py`, deterministic stand-ins covering all three branches); seed input
in `studio_monitor_input.json`.

**Tracing** — `tracing.py` now loads `webapp/backend/.env` itself (the pipeline's dotenv
loader never saw this directory), so `uvicorn main:app` emits LangSmith traces with zero
setup: one trace per cycle, with `monitor · screen` / `monitor · deep re-test` tool spans
nested under the graph nodes. `GET /api/monitor/status` reports `tracing.enabled`.

### `test_monitor_graph.py` (15 tests)
The assess rule in isolation (detected / under-powered / drift / clear / no-history), branch
routing (clear skips the deep audit), the end-to-end cycle (deep fn called only where
warranted, trial budgets passed through, record shapes incl. acquitted-at-full-power), the
graph-never-computes-stats invariant, and real compiled LangGraph == reference executor.
