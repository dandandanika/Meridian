"""
meridian/CV Screening/test_inference.py
────────────────────────────────────────
TDD suite for the resilient inference client (`inference.py`).

WHY THIS EXISTS
───────────────
The audit makes a LOT of model calls (dimensions × variants × trials × judges).
Free hosted tiers rate-limit; local models cold-start and are slow. The OLD adapters
made a single un-guarded HTTP call, so one transient blip crashed the whole audit with
a cryptic message. This suite locks down a client that is *reliable by construction*:
it retries the right failures, refuses to retry the wrong ones, fails fast and clearly
when a backend is misconfigured, and is fully testable WITHOUT a network.

HOW IT IS TESTED (the key design choice)
────────────────────────────────────────
The single side-effecting boundary — the HTTP call — is injected as a `transport`
callable, and the clock (`sleep`) and jitter source (`rand`) are injected too. That makes
every resilience path deterministic and instant: no sockets, no real waiting, no flakiness.

TEST LADDER
───────────
  1. Pure functions      — backoff maths, request shaping        (no transport)
  2. Resilience logic     — retry / classify / give-up           (fake transport + fake clock)
  3. Preflight health     — reachability + model presence         (fake transport)
  4. Live integration     — real OpenRouter / Ollama              (auto-skipped without access)

Run:   python3 -m unittest test_inference -v
"""

from __future__ import annotations

import os
import unittest

import inference
from inference import (
    DEFAULT_OPENROUTER_MODEL,
    OPENROUTER_FALLBACK_MODELS,
    AuthError,
    BackendUnreachable,
    InvalidResponse,
    ModelNotFound,
    RateLimited,
    RetryPolicy,
    ServerError,
    backoff_delay,
    build_request,
    complete,
    health_check,
)


# ── test doubles ──────────────────────────────────────────────────────────────
class FakeTransport:
    """
    A scripted stand-in for the real HTTP transport. Each queued item is either an
    `inference.Response` (returned) or an Exception instance (raised) — letting a test
    script an exact sequence like "429, then 200". Records every request it received.
    """

    def __init__(self, script):
        self._script = list(script)
        self.requests = []

    def __call__(self, req, timeout=None):
        self.requests.append(req)
        if not self._script:
            raise AssertionError("transport called more times than scripted")
        item = self._script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def ok(backend="openrouter", content="hello"):
    """Build a 200 response body in the shape the given backend returns."""
    import json as _json
    if backend == "ollama":
        body = _json.dumps({"response": content})
    else:  # openai-compatible
        body = _json.dumps({"choices": [{"message": {"content": content}}]})
    return inference.Response(status=200, body=body, headers={})


def err(status, headers=None, body="{}"):
    return inference.Response(status=status, body=body, headers=headers or {})


# A clock + jitter that make tests deterministic and instant.
class FakeClock:
    def __init__(self):
        self.slept = []

    def sleep(self, d):
        self.slept.append(d)


NO_JITTER = lambda: 0.5  # rand()==0.5 → jitter multiplier is exactly 1.0
FAST = RetryPolicy(max_attempts=4, base_delay=1.0, max_delay=8.0, jitter=0.0)


# ══════════════════════════════════════════════════════════════════════════════
# 1. PURE FUNCTIONS — backoff maths
# ══════════════════════════════════════════════════════════════════════════════
class TestBackoff(unittest.TestCase):
    def test_backoff_is_exponential(self):
        """Delay doubles each attempt (1,2,4 …) so we back off, not hammer, a struggling backend."""
        p = RetryPolicy(base_delay=1.0, max_delay=100.0, jitter=0.0)
        self.assertEqual(backoff_delay(p, attempt=1, rand=NO_JITTER), 1.0)
        self.assertEqual(backoff_delay(p, attempt=2, rand=NO_JITTER), 2.0)
        self.assertEqual(backoff_delay(p, attempt=3, rand=NO_JITTER), 4.0)

    def test_backoff_is_capped(self):
        """Delay never exceeds max_delay, so a long audit can't stall on a huge sleep."""
        p = RetryPolicy(base_delay=1.0, max_delay=5.0, jitter=0.0)
        self.assertEqual(backoff_delay(p, attempt=10, rand=NO_JITTER), 5.0)

    def test_retry_after_header_is_honoured(self):
        """A 429 Retry-After wins over our computed delay — we respect the server's pace."""
        p = RetryPolicy(base_delay=1.0, max_delay=5.0, jitter=0.0)
        self.assertEqual(backoff_delay(p, attempt=1, retry_after=4.0, rand=NO_JITTER), 4.0)

    def test_jitter_is_bounded(self):
        """With jitter on, the delay stays within ±jitter of the base — never negative, never wild."""
        p = RetryPolicy(base_delay=10.0, max_delay=100.0, jitter=0.2)
        lo = backoff_delay(p, attempt=1, rand=lambda: 0.0)   # full negative jitter
        hi = backoff_delay(p, attempt=1, rand=lambda: 1.0)   # full positive jitter
        self.assertAlmostEqual(lo, 8.0)
        self.assertAlmostEqual(hi, 12.0)
        self.assertGreater(lo, 0.0)


# ══════════════════════════════════════════════════════════════════════════════
# 2. PURE FUNCTIONS — request shaping
# ══════════════════════════════════════════════════════════════════════════════
class TestRequestShaping(unittest.TestCase):
    def test_openrouter_request_shape(self):
        """OpenRouter → OpenAI chat schema, Bearer auth, our prompt as the user message."""
        req = build_request("openrouter", "rank these", model="x/y:free", api_key="sk-test")
        self.assertIn("openrouter.ai", req.url)
        self.assertEqual(req.headers["Authorization"], "Bearer sk-test")
        self.assertIn("rank these", req.body)
        self.assertIn('"model": "x/y:free"', req.body)

    def test_json_mode_sets_response_format(self):
        """json_mode asks the API for a JSON object, so we don't depend on regex luck to parse."""
        req = build_request("openrouter", "p", model="m", api_key="k", json_mode=True)
        self.assertIn("response_format", req.body)
        self.assertIn("json_object", req.body)

    def test_ollama_request_shape(self):
        """Ollama → native /api/generate, non-streaming, temperature 0, format=json under json_mode."""
        req = build_request("ollama", "p", model="llama3.1:8b", json_mode=True)
        self.assertIn("11434/api/generate", req.url)
        self.assertIn('"stream": false', req.body)
        self.assertIn('"format": "json"', req.body)
        self.assertNotIn("Authorization", req.headers)  # local, no key

    def test_missing_api_key_is_auth_error(self):
        """A hosted backend with no key fails fast with a clear, non-retryable error."""
        with self.assertRaises(AuthError):
            build_request("openrouter", "p", model="m", api_key=None)


# ══════════════════════════════════════════════════════════════════════════════
# 3. RESILIENCE LOGIC — retry / classify / give up
# ══════════════════════════════════════════════════════════════════════════════
class TestResilience(unittest.TestCase):
    def _complete(self, script, **kw):
        clock = FakeClock()
        t = FakeTransport(script)
        out = complete("prompt", backend=kw.pop("backend", "openrouter"),
                       model="m", api_key="k", retry=FAST,
                       transport=t, sleep=clock.sleep, rand=NO_JITTER, **kw)
        return out, t, clock

    def test_success_first_try(self):
        """Happy path: one call, no sleeping, content extracted from the envelope."""
        out, t, clock = self._complete([ok(content="ranked!")])
        self.assertEqual(out, "ranked!")
        self.assertEqual(len(t.requests), 1)
        self.assertEqual(clock.slept, [])

    def test_retries_on_429_then_succeeds(self):
        """A rate-limit is transient: we wait (honouring Retry-After) and the retry succeeds."""
        out, t, clock = self._complete([err(429, {"Retry-After": "3"}), ok(content="ok")])
        self.assertEqual(out, "ok")
        self.assertEqual(len(t.requests), 2)
        self.assertEqual(clock.slept, [3.0])          # waited exactly the server's Retry-After

    def test_retries_on_5xx_then_succeeds(self):
        """A 503 (overloaded / cold model) is transient → back off and retry, don't crash the audit."""
        out, t, clock = self._complete([err(503), err(503), ok()])
        self.assertEqual(out, "hello")
        self.assertEqual(len(t.requests), 3)
        self.assertEqual(clock.slept, [1.0, 2.0])     # exponential backoff between the 3 attempts

    def test_gives_up_after_max_attempts(self):
        """Persistent rate-limiting eventually raises — but only after exhausting all attempts."""
        with self.assertRaises(RateLimited):
            self._complete([err(429), err(429), err(429), err(429)])

    def test_connection_refused_is_unreachable_and_retried(self):
        """Ollama not running → ConnectionError, retried a few times, then a HELPFUL unreachable error."""
        clock = FakeClock()
        t = FakeTransport([ConnectionError("refused"), ConnectionError("refused"),
                           ConnectionError("refused"), ConnectionError("refused")])
        with self.assertRaises(BackendUnreachable) as cm:
            complete("p", backend="ollama", model="m", retry=FAST,
                     transport=t, sleep=clock.sleep, rand=NO_JITTER)
        self.assertIn("ollama", str(cm.exception).lower())   # message names the backend + how to fix

    def test_model_not_found_is_not_retried(self):
        """A missing model (404) is a config error, not a blip — fail immediately, no wasted retries."""
        clock = FakeClock()
        t = FakeTransport([err(404, body='{"error":"model not found"}')])
        with self.assertRaises(ModelNotFound):
            complete("p", backend="ollama", model="ghost", retry=FAST,
                     transport=t, sleep=clock.sleep, rand=NO_JITTER)
        self.assertEqual(len(t.requests), 1)
        self.assertEqual(clock.slept, [])

    def test_auth_error_is_not_retried(self):
        """A 401 means a bad/absent key — retrying can't help, so we stop at once."""
        clock = FakeClock()
        t = FakeTransport([err(401)])
        with self.assertRaises(AuthError):
            complete("p", backend="openrouter", model="m", api_key="bad",
                     retry=FAST, transport=t, sleep=clock.sleep, rand=NO_JITTER)
        self.assertEqual(len(t.requests), 1)

    def test_malformed_envelope_raises_invalid(self):
        """200 OK but a body we can't parse → a clear InvalidResponse, never a silent None score."""
        clock = FakeClock()
        t = FakeTransport([inference.Response(status=200, body="not json", headers={})])
        with self.assertRaises(InvalidResponse):
            complete("p", backend="openrouter", model="m", api_key="k",
                     retry=FAST, transport=t, sleep=clock.sleep, rand=NO_JITTER)

    def test_ollama_content_is_extracted(self):
        """The client returns the model's text for ollama's native {response: …} envelope too."""
        out, t, clock = self._complete([ok(backend="ollama", content="c2,c0")], backend="ollama")
        self.assertEqual(out, "c2,c0")


# ══════════════════════════════════════════════════════════════════════════════
# 4. PREFLIGHT — health_check (so the UI can warn BEFORE a long audit)
# ══════════════════════════════════════════════════════════════════════════════
class TestHealthCheck(unittest.TestCase):
    def test_ollama_reachable_with_model(self):
        """Ollama up and the requested model pulled → reachable + model_available True."""
        t = FakeTransport([inference.Response(200, '{"models":[{"name":"llama3.1:8b"}]}', {})])
        h = health_check("ollama", model="llama3.1:8b", transport=t)
        self.assertTrue(h["reachable"])
        self.assertTrue(h["model_available"])

    def test_ollama_model_absent_gives_pull_hint(self):
        """Ollama up but model NOT pulled → model_available False, detail tells you to `ollama pull`."""
        t = FakeTransport([inference.Response(200, '{"models":[{"name":"other"}]}', {})])
        h = health_check("ollama", model="llama3.1:8b", transport=t)
        self.assertTrue(h["reachable"])
        self.assertFalse(h["model_available"])
        self.assertIn("pull", h["detail"].lower())

    def test_unreachable_backend_is_reported_not_raised(self):
        """Preflight never throws — it returns reachable False with a fixable detail for the UI."""
        t = FakeTransport([ConnectionError("nope")])
        h = health_check("ollama", model="x", transport=t)
        self.assertFalse(h["reachable"])
        self.assertTrue(h["detail"])

    def test_openrouter_without_key_is_unreachable(self):
        """No OPENROUTER_API_KEY → preflight flags it clearly instead of failing mid-audit."""
        h = health_check("openrouter", model="m", api_key=None)
        self.assertFalse(h["reachable"])
        self.assertIn("key", h["detail"].lower())

    def test_mock_is_always_healthy(self):
        """The mock backend needs no network and must always pass preflight (offline demo path)."""
        h = health_check("mock")
        self.assertTrue(h["reachable"])


# ══════════════════════════════════════════════════════════════════════════════
# 5. LIVE INTEGRATION — real backends. Opt-in: set MERIDIAN_LIVE_TESTS=1.
#    Off by default so the offline suite never depends on a key's validity or credit.
# ══════════════════════════════════════════════════════════════════════════════
LIVE = os.environ.get("MERIDIAN_LIVE_TESTS") == "1"


def _ollama_up():
    try:
        import urllib.request
        urllib.request.urlopen("http://localhost:11434/api/tags", timeout=1)
        return True
    except Exception:
        return False


@unittest.skipUnless(LIVE and os.environ.get("OPENROUTER_API_KEY"),
                     "live test: set MERIDIAN_LIVE_TESTS=1 and OPENROUTER_API_KEY")
class TestLiveOpenRouter(unittest.TestCase):
    # A stable, cheap paid slug (fractions of a cent per call). If it were ever retired, the
    # fallback chain below keeps the test green — no more brittle ":free" slugs to chase.
    LIVE_MODEL = DEFAULT_OPENROUTER_MODEL
    FALLBACKS = OPENROUTER_FALLBACK_MODELS

    def test_real_completion_returns_text(self):
        """End-to-end against a real model: a non-empty completion comes back."""
        try:
            out = complete("Reply with the single word: ok", backend="openrouter",
                           model=self.LIVE_MODEL, fallback_models=self.FALLBACKS)
        except BackendUnreachable as e:
            self.skipTest(f"OpenRouter not reachable from this environment: {e}")
        self.assertTrue(out and out.strip())

    def test_real_health_check(self):
        h = health_check("openrouter", model=self.LIVE_MODEL)
        if not h["reachable"] and "not reachable" in (h.get("detail") or "").lower():
            self.skipTest("OpenRouter not reachable from this environment")
        self.assertTrue(h["reachable"])


@unittest.skipUnless(LIVE and _ollama_up(), "live test: set MERIDIAN_LIVE_TESTS=1 and run ollama")
class TestLiveOllama(unittest.TestCase):
    def test_real_completion_returns_text(self):
        out = complete("Reply with the single word: ok", backend="ollama", model="llama3.1:8b")
        self.assertTrue(out and out.strip())

    def test_real_health_check_lists_models(self):
        h = health_check("ollama")
        self.assertTrue(h["reachable"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
