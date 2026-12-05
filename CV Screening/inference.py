"""
meridian/CV Screening/inference.py
───────────────────────────────────
One resilient inference client for every LLM backend. Replaces the old per-backend
single-shot HTTP calls (which crashed a whole audit on any transient blip) with a single,
testable client that:

  • retries the RIGHT failures (429 rate-limit, 5xx, connection blips) with exponential
    backoff + jitter, and honours a server's `Retry-After`;
  • refuses to retry the WRONG ones (bad API key, missing model, malformed request) and
    fails fast with a message that says how to fix it;
  • asks for JSON output where the backend supports it, so parsing doesn't rely on luck;
  • exposes `health_check()` so the app can PREFLIGHT a backend before a long audit and
    tell the user "Ollama isn't running" or "model not pulled" up front.

Design for testability: the only side-effecting boundary — the HTTP call — is an injectable
`transport`. The clock (`sleep`) and jitter source (`rand`) are injectable too. So every
resilience path is exercised deterministically and instantly in `test_inference.py`, with no
network and no real waiting. See that file for the documented behaviour contract.

Backends: `openrouter` (primary, hosted/OpenAI-compatible), `ollama` (local fallback),
`groq` and `huggingface` (also supported), and `mock` (offline; handled by the caller).
"""

from __future__ import annotations

import json
import os
import random
import ssl
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional


# ── TLS trust store ───────────────────────────────────────────────────────────
# urllib's default SSL context relies on the interpreter finding a system CA bundle. On many
# machines (notably python.org macOS builds, which don't wire up the system keychain) that
# lookup fails and every HTTPS call dies with
#   [SSL: CERTIFICATE_VERIFY_FAILED] unable to get local issuer certificate
# We resolve a trustworthy bundle explicitly, in priority order, so the app is self-sufficient:
#   1. an operator override (SSL_CERT_FILE / REQUESTS_CA_BUNDLE) — also the hook for a corporate
#      proxy's root CA (e.g. a TLS-inspecting gateway) that isn't in the public trust store,
#   2. certifi's maintained bundle if the package is installed (the usual macOS fix),
#   3. the interpreter default (works out of the box on most Linux).
def _build_ssl_context() -> ssl.SSLContext:
    cafile = os.environ.get("SSL_CERT_FILE") or os.environ.get("REQUESTS_CA_BUNDLE")
    if cafile and Path(cafile).is_file():
        return ssl.create_default_context(cafile=cafile)
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:  # noqa: BLE001 — certifi optional; fall back to the system default
        return ssl.create_default_context()


_SSL_CONTEXT = _build_ssl_context()


# ── .env loading (stdlib, no dependency) ──────────────────────────────────────
# Both the FastAPI backend AND the audit subprocesses import this module, so loading the
# .env here is the single place that guarantees OPENROUTER_API_KEY reaches every code path
# (live audits shell out to `run_ranking.py`, which imports the model adapters → this file).
# Existing environment variables always win, so an explicitly-exported key is never clobbered.
def _load_dotenv_once() -> None:
    if os.environ.get("_MERIDIAN_DOTENV_LOADED"):
        return
    here = Path(__file__).resolve()
    # Search this dir and up to the repo root for a .env file.
    for base in (here.parent, *here.parents):
        env_path = base / ".env"
        if env_path.is_file():
            try:
                for raw in env_path.read_text().splitlines():
                    line = raw.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    key, _, val = line.partition("=")
                    key = key.strip()
                    val = val.strip().strip('"').strip("'")
                    if key and key not in os.environ:
                        os.environ[key] = val
            except OSError:
                pass
            break
    os.environ["_MERIDIAN_DOTENV_LOADED"] = "1"


_load_dotenv_once()


# ── backend config ────────────────────────────────────────────────────────────
# NOTE on model slugs:
#  • OpenRouter's ":free" endpoints are rotated/retired often → a pinned ":free" slug 404s.
#  • Some vendors are GEO-RESTRICTED: OpenAI/Anthropic models return 403 in several regions
#    (e.g. Hong Kong) even with a valid key.
# So we default to a cheap, widely-available model (DeepSeek — served from HK-friendly
# providers, a grounded-explanation call costs a small fraction of a cent) and fall back
# automatically through other broadly-available cheap models if one 404s.
_OPENAI_COMPAT = {
    "openrouter": ("https://openrouter.ai/api/v1/chat/completions",
                   "https://openrouter.ai/api/v1/models",
                   "deepseek/deepseek-chat"),
    "groq": ("https://api.groq.com/openai/v1/chat/completions",
             "https://api.groq.com/openai/v1/models",
             "llama-3.3-70b-versatile"),
}

# Cheap, broadly-available alternates tried (in order) if the requested model 404s.
# Deliberately avoids OpenAI/Anthropic slugs, which are region-restricted (403) in HK.
OPENROUTER_FALLBACK_MODELS = [
    "deepseek/deepseek-chat",
    "google/gemini-2.0-flash-001",
    "meta-llama/llama-3.1-8b-instruct",
    "qwen/qwen-2.5-7b-instruct",
]
_ENV_VARS = {"openrouter": "OPENROUTER_API_KEY", "groq": "GROQ_API_KEY",
             "huggingface": "HF_TOKEN"}
_OLLAMA_GEN = "http://localhost:11434/api/generate"
_OLLAMA_TAGS = "http://localhost:11434/api/tags"
_OLLAMA_DEFAULT = "llama3.1:8b"

_ENV = object()  # sentinel: "read the key from the environment"


# ── typed errors (each knows whether it is worth retrying) ────────────────────
class InferenceError(Exception):
    retryable = False


class BackendUnreachable(InferenceError):
    retryable = True


class ServerError(InferenceError):
    retryable = True


class RateLimited(InferenceError):
    retryable = True

    def __init__(self, message: str, retry_after: Optional[float] = None):
        super().__init__(message)
        self.retry_after = retry_after


class ModelNotFound(InferenceError):
    retryable = False


class AuthError(InferenceError):
    retryable = False


class InvalidResponse(InferenceError):
    retryable = False


# ── value objects ─────────────────────────────────────────────────────────────
@dataclass
class Request:
    method: str
    url: str
    headers: dict
    body: Optional[str]


@dataclass
class Response:
    status: int
    body: str
    headers: dict


@dataclass
class RetryPolicy:
    max_attempts: int = 4
    base_delay: float = 0.5
    max_delay: float = 8.0
    jitter: float = 0.2


DEFAULT_RETRY = RetryPolicy()
_RETRY_AFTER_CAP = 60.0


# ── pure: backoff maths ───────────────────────────────────────────────────────
def backoff_delay(policy: RetryPolicy, attempt: int,
                  retry_after: Optional[float] = None,
                  *, rand: Callable[[], float] = random.random) -> float:
    """
    Seconds to wait before the next attempt (1-indexed). Exponential (base·2^(n-1)),
    capped at max_delay, multiplied by a jitter factor in [1-j, 1+j]. A server-supplied
    Retry-After (from a 429) overrides our estimate, capped at a sane ceiling.
    """
    delay = min(policy.base_delay * (2 ** (attempt - 1)), policy.max_delay)
    if policy.jitter:
        delay *= (1 - policy.jitter) + (2 * policy.jitter * rand())
    if retry_after is not None:
        delay = max(delay, min(retry_after, _RETRY_AFTER_CAP))
    return delay


# ── pure: request shaping ─────────────────────────────────────────────────────
def build_request(backend: str, prompt: str, *, model: Optional[str] = None,
                  api_key: Optional[str] = None, json_mode: bool = False) -> Request:
    """Build the HTTP request for one completion. Raises AuthError for a hosted
    backend with no key (fail fast, before any network call)."""
    backend = backend.lower()

    if backend == "ollama":
        body = {"model": model or _OLLAMA_DEFAULT, "prompt": prompt,
                "stream": False, "options": {"temperature": 0}}
        if json_mode:
            body["format"] = "json"
        return Request("POST", _OLLAMA_GEN, {"Content-Type": "application/json"},
                       json.dumps(body))

    if backend in _OPENAI_COMPAT:
        chat_url, _, default_model = _OPENAI_COMPAT[backend]
        if not api_key:
            raise AuthError(
                f"No API key for '{backend}'. Set {_ENV_VARS[backend]} "
                f"(free key at the provider's console).")
        body = {"model": model or default_model,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0}
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        return Request("POST", chat_url,
                       {"Authorization": f"Bearer {api_key}",
                        "Content-Type": "application/json"},
                       json.dumps(body))

    if backend == "huggingface":
        if not api_key:
            raise AuthError("No API key for 'huggingface'. Set HF_TOKEN.")
        url = f"https://api-inference.huggingface.co/models/{model or 'mistralai/Mistral-7B-Instruct-v0.3'}"
        body = {"inputs": prompt,
                "parameters": {"temperature": 0.01, "max_new_tokens": 256,
                               "return_full_text": False}}
        return Request("POST", url,
                       {"Authorization": f"Bearer {api_key}",
                        "Content-Type": "application/json"}, json.dumps(body))

    raise InferenceError(f"Unknown backend '{backend}'.")


# ── pure: response handling ───────────────────────────────────────────────────
def _header(headers: dict, name: str) -> Optional[str]:
    for k, v in (headers or {}).items():
        if k.lower() == name.lower():
            return v
    return None


def _classify(resp: Response, backend: str) -> Optional[InferenceError]:
    """Map an HTTP response to a typed error, or None on success."""
    s = resp.status
    if 200 <= s < 300:
        return None
    if s == 429:
        ra = _header(resp.headers, "Retry-After")
        return RateLimited(f"{backend}: rate-limited (429).",
                           retry_after=float(ra) if ra and ra.replace(".", "").isdigit() else None)
    if s in (500, 502, 503, 504, 408):
        return ServerError(f"{backend}: server error ({s}) — transient, will retry.")
    if s == 404:
        return ModelNotFound(f"{backend}: model/endpoint not found (404). "
                             f"Check the model name (for ollama: `ollama pull <model>`).")
    if s in (401, 403):
        return AuthError(f"{backend}: authentication failed ({s}). Check the API key.")
    return InferenceError(f"{backend}: request rejected ({s}): {resp.body[:160]}")


def _extract_content(resp: Response, backend: str) -> str:
    """Pull the model's text out of the backend's success envelope."""
    try:
        data = json.loads(resp.body)
        if backend == "ollama":
            return data["response"]
        if backend == "huggingface":
            return data[0]["generated_text"] if isinstance(data, list) else str(data)
        return data["choices"][0]["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError) as e:
        raise InvalidResponse(
            f"{backend}: could not parse the response envelope ({e}). "
            f"Body: {resp.body[:160]}")


# ── default transport (the only place a real socket is opened) ────────────────
def _default_transport(req: Request, timeout: float = 120) -> Response:
    r = urllib.request.Request(
        req.url, data=req.body.encode() if req.body else None,
        headers=req.headers, method=req.method)
    # Only apply the explicit TLS context to HTTPS (http/ollama localhost needs none).
    ctx = _SSL_CONTEXT if req.url.lower().startswith("https") else None
    try:
        with urllib.request.urlopen(r, timeout=timeout, context=ctx) as resp:
            return Response(resp.status, resp.read().decode("utf-8", "replace"),
                            dict(resp.headers))
    except urllib.error.HTTPError as e:  # 4xx/5xx → a Response for _classify
        return Response(e.code, e.read().decode("utf-8", "replace"), dict(e.headers))
    # urllib.error.URLError / OSError / socket.timeout propagate → unreachable


# ── the resilient call ────────────────────────────────────────────────────────
def _complete_once(prompt: str, *, backend: str, model: Optional[str], key: Optional[str],
                   json_mode: bool, policy: RetryPolicy, timeout: float,
                   transport: Callable, sleep: Callable[[float], None],
                   rand: Callable[[], float]) -> str:
    """One model, full retry/backoff resilience. Returns text or raises a typed error."""
    last: Optional[InferenceError] = None
    for attempt in range(1, policy.max_attempts + 1):
        req = build_request(backend, prompt, model=model, api_key=key, json_mode=json_mode)
        try:
            resp = transport(req, timeout=timeout)
        except (urllib.error.URLError, OSError) as e:
            last = BackendUnreachable(_unreachable_msg(backend, e))
        else:
            err = _classify(resp, backend)
            if err is None:
                return _extract_content(resp, backend)  # InvalidResponse propagates (not retryable)
            last = err

        if not last.retryable or attempt == policy.max_attempts:
            raise last
        ra = last.retry_after if isinstance(last, RateLimited) else None
        sleep(backoff_delay(policy, attempt, ra, rand=rand))

    raise last  # pragma: no cover (loop always returns or raises)


def complete(prompt: str, *, backend: str, model: Optional[str] = None,
             api_key=_ENV, json_mode: bool = False,
             retry: Optional[RetryPolicy] = None, timeout: float = 120,
             transport: Optional[Callable] = None,
             sleep: Callable[[float], None] = None,
             rand: Callable[[], float] = random.random,
             fallback_models: Optional[list] = None) -> str:
    """
    Run one completion with full resilience. Returns the model's raw text.
    Raises a typed InferenceError (see module) when it ultimately cannot succeed —
    the message always says what to do about it.

    If `fallback_models` is given, a ModelNotFound (404 — a retired/renamed slug) on the
    primary model transparently retries the SAME prompt on the next candidate, so slug churn
    on hosted providers can never sink an otherwise-healthy call. Other errors are not masked.
    """
    import time as _time
    backend = backend.lower()
    policy = retry or DEFAULT_RETRY
    transport = transport or _default_transport
    sleep = sleep or _time.sleep
    key = _resolve_key(backend, api_key)

    candidates = [model]
    for fb in (fallback_models or []):
        if fb not in candidates:
            candidates.append(fb)

    last_nf: Optional[ModelNotFound] = None
    for cand in candidates:
        try:
            return _complete_once(prompt, backend=backend, model=cand, key=key,
                                  json_mode=json_mode, policy=policy, timeout=timeout,
                                  transport=transport, sleep=sleep, rand=rand)
        except ModelNotFound as e:
            last_nf = e  # a bad slug — try the next candidate (if any), else re-raise
            continue
    raise last_nf  # only reached when every candidate 404'd


def _unreachable_msg(backend: str, exc: Exception) -> str:
    if backend == "ollama":
        return ("Ollama not reachable at localhost:11434 — is `ollama serve` running? "
                f"({exc})")
    if "CERTIFICATE_VERIFY_FAILED" in str(exc):
        return (f"{backend} not reachable — TLS certificate verification failed. Your Python "
                "has no CA bundle it trusts. Fix: `pip install --upgrade certifi` (this app will "
                "then use it automatically), or run the macOS installer's 'Install "
                "Certificates.command', or set SSL_CERT_FILE to a CA bundle (incl. your "
                f"corporate proxy's root CA if behind one). ({exc})")
    return f"{backend} not reachable ({exc})."


def _resolve_key(backend: str, api_key):
    if api_key is _ENV:
        return os.environ.get(_ENV_VARS.get(backend, ""), None) if backend in _ENV_VARS else None
    return api_key


# ── environment-aware defaults ────────────────────────────────────────────────
# OpenRouter is the primary hosted backend. We default to it when a key is configured, and
# degrade to the offline `mock` backend otherwise — so the demo works with zero setup, and
# "lights up" the moment an OPENROUTER_API_KEY is dropped into .env.
DEFAULT_OPENROUTER_MODEL = _OPENAI_COMPAT["openrouter"][2]  # meta-llama/llama-3.1-8b-instruct:free


def openrouter_configured() -> bool:
    return bool(os.environ.get(_ENV_VARS["openrouter"]))


def default_backend() -> str:
    """The backend to use when the caller doesn't specify one."""
    return "openrouter" if openrouter_configured() else "mock"


def default_model_for(backend: str) -> Optional[str]:
    """A sensible default model name for a backend (None → let the backend decide)."""
    if backend == "openrouter":
        return DEFAULT_OPENROUTER_MODEL
    if backend in _OPENAI_COMPAT:
        return _OPENAI_COMPAT[backend][2]
    if backend == "ollama":
        return _OLLAMA_DEFAULT
    return None


# ── preflight ─────────────────────────────────────────────────────────────────
def health_check(backend: str, model: Optional[str] = None, *,
                 transport: Optional[Callable] = None, timeout: float = 5,
                 api_key=_ENV) -> dict:
    """
    Probe a backend WITHOUT running an audit. Never raises — returns
    {backend, reachable, model_available, detail} so the UI can warn up front.
    `model_available` is True/False when a model is given, else None.
    """
    backend = backend.lower()
    transport = transport or _default_transport

    def result(reachable, model_available, detail):
        return {"backend": backend, "reachable": reachable,
                "model_available": model_available, "detail": detail}

    if backend == "mock":
        return result(True, True, "Mock backend — offline, always available.")

    if backend == "ollama":
        try:
            resp = transport(Request("GET", _OLLAMA_TAGS, {}, None), timeout=timeout)
        except (urllib.error.URLError, OSError) as e:
            return result(False, None, _unreachable_msg("ollama", e))
        try:
            names = [m.get("name") for m in json.loads(resp.body).get("models", [])]
        except ValueError:
            return result(True, None, "Ollama reachable but returned an unexpected tag list.")
        if model is None:
            return result(True, None, f"Ollama reachable — {len(names)} model(s) installed.")
        if model in names:
            return result(True, True, f"Ollama reachable and '{model}' is installed.")
        return result(True, False, f"Ollama reachable but '{model}' is not pulled — run `ollama pull {model}`.")

    if backend in _OPENAI_COMPAT or backend == "huggingface":
        key = _resolve_key(backend, api_key)
        env = _ENV_VARS[backend]
        if not key:
            return result(False, None, f"No API key — set the {env} environment variable.")
        if backend not in _OPENAI_COMPAT:  # huggingface: no cheap list endpoint
            return result(True, None, "HF token present (not deep-checked).")
        models_url = _OPENAI_COMPAT[backend][1]
        try:
            resp = transport(Request("GET", models_url,
                                     {"Authorization": f"Bearer {key}"}, None), timeout=timeout)
        except (urllib.error.URLError, OSError) as e:
            return result(False, None, f"{backend} not reachable ({e}).")
        if resp.status in (401, 403):
            return result(False, None, f"{backend}: API key rejected ({resp.status}).")
        if resp.status >= 400:
            return result(False, None, f"{backend}: preflight failed ({resp.status}).")
        if model is None:
            return result(True, None, f"{backend} reachable, key accepted.")
        try:
            ids = [m.get("id") for m in json.loads(resp.body).get("data", [])]
            avail = model in ids if ids else None
        except ValueError:
            avail = None
        return result(True, avail,
                      f"{backend} reachable, key accepted." if avail is not False
                      else f"{backend} reachable but model '{model}' not listed for your key.")

    return result(False, None, f"Unknown backend '{backend}'.")
