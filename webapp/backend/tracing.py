"""
webapp/backend/tracing.py
─────────────────────────
A dependency-free `traceable` decorator.

When `langsmith` is installed AND tracing is enabled (LANGSMITH_TRACING=true plus a
LANGSMITH_API_KEY), any function decorated with `@traceable` shows up as a named span in the
LangSmith run tree — nested under whatever LangGraph node called it. When langsmith is not
installed (or tracing is off), this degrades to a transparent pass-through, so the backend
keeps zero hard dependency on LangSmith and nothing changes at runtime.

Usage
─────
    from tracing import traceable

    @traceable(run_type="tool", name="run_audit · pipeline")
    def audit_fn(model_id, cfg): ...

    @traceable                       # bare form also works
    def helper(x): ...

`run_type` is a LangSmith hint for how to render the span: "chain" (default), "tool",
"llm", "retriever", "prompt", "parser". It is ignored by the no-op fallback.
"""

from __future__ import annotations

import os
from pathlib import Path


def _load_local_env_once() -> None:
    """Load `webapp/backend/.env` (this file's sibling) into os.environ, non-overriding.

    The pipeline's `inference._load_dotenv_once` only searches from `CV Screening/` up to
    the repo root — it never sees THIS directory's .env, where the LANGSMITH_* keys live.
    Without this, `uvicorn main:app` runs with tracing silently off even though the keys
    are configured. Stdlib-only, same parsing rules as the pipeline loader."""
    env_path = Path(__file__).resolve().parent / ".env"
    if not env_path.exists():
        return
    try:
        for line in env_path.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, val = line.partition("=")
            key, val = key.strip(), val.strip().strip("'\"")
            if key and key not in os.environ:
                os.environ[key] = val
    except OSError:
        pass  # never block the app on a dotenv problem


_load_local_env_once()


def tracing_enabled() -> bool:
    """True when spans will actually reach LangSmith (SDK installed + env configured)."""
    try:
        import langsmith  # noqa: F401
    except Exception:  # noqa: BLE001
        return False
    return (os.environ.get("LANGSMITH_TRACING", "").lower() in ("true", "1")
            and bool(os.environ.get("LANGSMITH_API_KEY")))


try:
    from langsmith import traceable  # type: ignore  # real tracing when available
except Exception:  # noqa: BLE001 — langsmith is optional; never block the app on it
    def traceable(*dargs, **dkwargs):  # type: ignore
        # Support both @traceable and @traceable(name=..., run_type=...)
        if len(dargs) == 1 and callable(dargs[0]) and not dkwargs:
            return dargs[0]

        def _decorator(fn):
            return fn

        return _decorator


__all__ = ["traceable", "tracing_enabled"]
