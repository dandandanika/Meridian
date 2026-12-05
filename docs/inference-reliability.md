# Inference Reliability & Test Plan

How Meridian talks to LLM backends *reliably*, and the TDD suite that guarantees it.
Written for the engineer maintaining the audit pipeline.

---

## 1. The problem this solves

A single bias audit makes **many** model calls — `dimensions × variants × trials × judges`
(easily hundreds). The old code made one un-guarded HTTP request per call:

```python
with urllib.request.urlopen(req, timeout=120) as resp:   # one shot, no retry
    return json.loads(resp.read())["choices"][0]["message"]["content"]
```

So any of these killed the **whole** audit with a cryptic stack trace:

- a free-tier **429 rate-limit** (OpenRouter throttles; this is normal, not exceptional),
- a transient **5xx** or a cold local model timing out,
- **Ollama not running** / the model not pulled,
- a model returning prose-wrapped JSON → `score = None` silently polluting the stats.

## 2. The fix: one resilient client

All backends now route through `CV Screening/inference.py`:

- **Retry the transient, refuse the permanent.** 429 / 5xx / connection blips are retried
  with **exponential backoff + jitter**, honouring a server's `Retry-After`. Bad API key
  (401), missing model (404) and malformed requests are **not** retried — they fail fast.
- **Actionable errors.** Every failure is a typed exception whose message says how to fix it
  (`BackendUnreachable`, `RateLimited`, `ModelNotFound`, `AuthError`, `InvalidResponse`).
- **Preflight.** `health_check(backend, model)` probes reachability + whether the model is
  available *before* a long audit, so the UI can warn up front.
- **JSON mode** is requested where supported (off for the listwise ranker, which needs a JSON
  array — see the note in `model_c_llm_judge.py`).

### Why it is testable without a network
The one side-effecting boundary — the HTTP call — is an **injectable `transport`**, and the
clock (`sleep`) and jitter source (`rand`) are injected too. Every resilience path is therefore
exercised **deterministically and instantly**: no sockets, no real waiting, no flakiness.

```
complete(prompt, *, backend, model, transport=<fake>, sleep=<fake>, rand=<fake>) -> str
```

## 3. Backend guidance (which to use)

| Backend | Reliability for a call-heavy audit | Notes |
|---|---|---|
| **OpenRouter** (primary) | Good with the new retry/backoff | Free tier is rate-limited and `:free` models can be deprecated — the client absorbs the throttling. Needs `OPENROUTER_API_KEY`. |
| **Ollama** (fallback) | Best in principle (no limits) | Fully local/offline; slow on CPU and needs `ollama pull <model>`. Preflight catches "not running" / "not pulled". |
| **Groq** | Excellent (fast LPU) | OpenAI-compatible; good alternative if you want hosted + fast. Needs `GROQ_API_KEY`. |
| **mock** | N/A | Deterministic, offline. The demo/test path; always passes preflight. |

**Recommendation:** OpenRouter as the hosted default with Ollama as the local fallback (the
configured choice). The resilience layer is backend-agnostic, so switching is a one-word change.

## 4. Test ladder (unit → integration)

Run everything:

```bash
cd "CV Screening"      && python3 -m unittest test_inference test_llmjudge -v
cd "../webapp/backend" && python3 -m unittest test_scoring test_api_preflight -v
```

Live tests run **only** when their backend is reachable, and skip cleanly otherwise:

```bash
export OPENROUTER_API_KEY=sk-...      # enables TestLiveOpenRouter
ollama serve & ollama pull llama3.1:8b # enables TestLiveOllama
```

### `CV Screening/test_inference.py` — the resilient client

| Test | What it asserts / why it matters |
|---|---|
| `test_backoff_is_exponential` | Delay doubles each attempt → we back off, not hammer, a struggling backend. |
| `test_backoff_is_capped` | Delay never exceeds `max_delay` → a long audit can't stall on a huge sleep. |
| `test_retry_after_header_is_honoured` | A 429 `Retry-After` overrides our estimate → we respect the server's pace. |
| `test_jitter_is_bounded` | Jittered delay stays within ±jitter, never negative → no thundering herd, no wild waits. |
| `test_openrouter_request_shape` | OpenRouter → OpenAI chat schema + Bearer auth + our prompt. |
| `test_json_mode_sets_response_format` | `json_mode` asks the API for a JSON object → parsing doesn't rely on regex luck. |
| `test_ollama_request_shape` | Ollama → native `/api/generate`, non-streaming, temp 0, `format=json`, no auth header. |
| `test_missing_api_key_is_auth_error` | Hosted backend with no key fails fast (non-retryable) **before** any network call. |
| `test_success_first_try` | Happy path: one call, no sleeping, content extracted. |
| `test_retries_on_429_then_succeeds` | Rate-limit is transient → wait the `Retry-After`, retry succeeds. |
| `test_retries_on_5xx_then_succeeds` | 503 (overloaded/cold model) → exponential backoff, then success. |
| `test_gives_up_after_max_attempts` | Persistent throttling eventually raises — only after exhausting attempts. |
| `test_connection_refused_is_unreachable_and_retried` | Ollama down → retried, then a **helpful** unreachable error naming the fix. |
| `test_model_not_found_is_not_retried` | 404 is a config error → fail immediately, no wasted retries. |
| `test_auth_error_is_not_retried` | 401 → stop at once (retrying can't fix a bad key). |
| `test_malformed_envelope_raises_invalid` | 200 but unparseable body → clear `InvalidResponse`, never a silent `None` score. |
| `test_ollama_content_is_extracted` | Content pulled from Ollama's `{response: …}` envelope too. |
| `test_ollama_reachable_with_model` | Preflight: Ollama up + model pulled → reachable + available. |
| `test_ollama_model_absent_gives_pull_hint` | Preflight: model not pulled → detail says `ollama pull <model>`. |
| `test_unreachable_backend_is_reported_not_raised` | Preflight never throws → UI gets `reachable:false` + a fix. |
| `test_openrouter_without_key_is_unreachable` | Preflight flags a missing key instead of failing mid-audit. |
| `test_mock_is_always_healthy` | Mock needs no network → always passes (offline demo path). |
| `TestLiveOpenRouter.*` / `TestLiveOllama.*` | Real end-to-end calls; **auto-skipped** without a key / running Ollama. |

### `CV Screening/test_llmjudge.py` — the integration seam

| Test | What it asserts |
|---|---|
| `test_mock_scores_offline` | `backend='mock'` returns a 0–100 score with zero network. |
| `test_real_backend_routes_through_client` | A non-mock backend calls `inference.complete` (inherits retries) and the JSON is parsed into a score. |
| `test_client_error_propagates` | A typed client error surfaces (not swallowed into `None`) so the job is marked failed with the real reason. |

### `webapp/backend/test_api_preflight.py` — fail-fast audits

| Test | What it asserts |
|---|---|
| `test_backend_health_endpoint_delegates` | `GET /api/backends/health` passes the client's verdict to the UI. |
| `test_preflight_skips_mock` | Mock is never preflighted → offline demo always works. |
| `test_preflight_blocks_unreachable_backend` | Backend down → `409` carrying the fix-it detail (no doomed queued job). |
| `test_preflight_blocks_missing_model` | Model not pulled → `409` with the `ollama pull` hint. |
| `test_preflight_passes_when_ready` | Reachable + model present → audit proceeds. |

### `webapp/backend/test_scoring.py` — the (pre-existing) scoring spine
Risk-score derivation, per-dimension state classifier, and run-vs-baseline deltas (12 tests).

## 5. New API surface

```
GET /api/backends/health?backend=<b>&model=<m>   → { backend, reachable, model_available, detail }
POST /api/audits / POST /api/models/{id}/reaudit → now PREFLIGHT live backends; 409 with detail if not ready
```

The frontend `AuditDrawer` exposes a **"Test connection"** button that calls this and shows
`✓ reachable` / `✗ <reason>` before you start.

## 6. What is intentionally *not* here yet (next passes)

- **Live progress milestones** for CV + model scoring (real per-step streaming, not a timed bar).
- **LangGraph orchestration** + grounded LLM explanation node, with a model/parameter selection UI.

Both build on this reliability layer (they need a dependable model call), which is why it landed first.
