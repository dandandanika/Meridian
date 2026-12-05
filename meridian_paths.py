"""
meridian_paths.py
─────────────────
Single source of truth for where audit artefacts are written.

`outputs/` holds the committed research results, so nothing should overwrite it by accident:

  • MERIDIAN_OUTPUT_DIR, if set, wins. The web app sets it to a scratch folder so live
    audits never touch the committed results.
  • Otherwise runs on the offline `mock` backend go to `outputs/mock/` (git-ignored):
    mock scores are test fixtures, not findings.
  • Everything else goes to `outputs/`.

The location is resolved at call time, not import time, so a caller can set the environment
variable after importing a script's module.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parent
RESULTS_DIR = ROOT / "outputs"
MOCK_DIR = RESULTS_DIR / "mock"
ENV_VAR = "MERIDIAN_OUTPUT_DIR"


def output_dir(backend: Optional[str] = None) -> Path:
    """Directory for a run's artefacts (created if missing). See module docstring."""
    override = os.environ.get(ENV_VAR)
    if override:
        out = Path(override)
    elif backend == "mock":
        out = MOCK_DIR
    else:
        out = RESULTS_DIR
    out.mkdir(parents=True, exist_ok=True)
    return out
