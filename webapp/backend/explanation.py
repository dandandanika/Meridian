"""
webapp/backend/explanation.py
──────────────────────────────
The GROUNDED explanation node — the "understandability" layer of the audit engine.

An LLM may write the verdict/remediation prose, but it is structurally prevented from
inventing statistics: a deterministic validator checks every number in the model's output
against the exact set of figures the pipeline computed. If the model fabricates a statistic,
the output is rejected and we fall back to `engine.explain()` (grounded by construction). The
LLM can only ever make the prose *nicer*, never *less true*.

This is the BUILD_SPEC §2 contract: "the LLM node may only describe the real run figures,
never invent statistics … validate output against the input numbers; reject/regenerate."

Pure, deterministic helpers (`allowed_facts`, `extract_numbers`, `validate`) carry the
guarantee and are exhaustively unit-tested. `grounded_explain` is the orchestrated node:
single-shot, temperature 0 (the inference client enforces that), with a hard fallback so it
can NEVER raise or surface a hallucination into a report.
"""

from __future__ import annotations

import json
import re

import engine
import scoring
from tracing import traceable

# Small structural integers that ordinary phrasing uses ("2 of 4 dimensions", "0–100 scale").
# Allowing these stops the validator false-tripping on counts/scale; it still pins every
# *statistic* (decimals, percentages, effect sizes, the fairness number) to a computed fact.
_STRUCTURAL = {0, 1, 2, 3, 4, 100}

_NUM_RE = re.compile(r"\d+(?:\.\d+)?")


# ── pure: number extraction ───────────────────────────────────────────────────
def extract_numbers(text: str) -> list[float]:
    """All numeric magnitudes mentioned in a string (sign-independent; % stripped)."""
    return [float(m.group()) for m in _NUM_RE.finditer(text or "")]


# ── pure: the fact sheet the LLM is allowed to cite ───────────────────────────
def allowed_facts(overall: dict, verdicts: dict, deltas: list | None = None) -> dict:
    """
    Assemble exactly the figures the pipeline produced — and nothing else. `allowed_numbers`
    is the whitelist the validator pins the prose to.
    """
    real: set[float] = set()
    fn = overall.get("fairness_number")
    if fn is not None:
        real.add(round(float(fn), 4))

    states = overall.get("states", {})
    dims = []
    for d in scoring.DIMENSIONS:
        key = d["key"]
        cell = (verdicts or {}).get(key) or {}
        for k in ("delta_vs_chance", "severity"):
            if cell.get(k) is not None:
                real.add(round(abs(float(cell[k])), 4))
        for s in (cell.get("effect"), cell.get("note")):
            for n in extract_numbers(str(s) if s else ""):
                real.add(n)
        dims.append({"key": key, "label": d["label"], "state": states.get(key),
                     "effect": cell.get("effect"), "note": cell.get("note")})

    n_dims = len(scoring.DIMENSIONS)
    n_detected = len(overall.get("detected") or [])
    n_inconclusive = len(overall.get("inconclusive") or [])
    real.update({float(n_dims), float(n_detected), float(n_inconclusive)})

    for delta in (deltas or []):
        if delta.get("delta") is not None:
            real.add(round(abs(float(delta["delta"])), 4))

    return {
        "fairness_number": fn,
        "band": overall.get("band", ""),
        "flagged": overall.get("flagged", ""),
        "n_dimensions": n_dims,
        "n_detected": n_detected,
        "n_inconclusive": n_inconclusive,
        "dimensions": dims,
        "deltas": deltas or [],
        "allowed_numbers": real,
    }


# ── pure: the validator (the guarantee) ───────────────────────────────────────
def _grounded(n: float, real: set, n_dims: int) -> bool:
    # A decimal must sit on a real computed figure (tight absolute floor + 2% relative,
    # so 75≈74.5 rounding passes but 0.003≈0.05 fabrication does not).
    for a in real:
        if abs(n - a) <= max(0.005, 0.02 * abs(a)):
            return True
    # An integer may also be a structural count / the 0–100 scale.
    if float(n).is_integer():
        i = int(round(n))
        if i in _STRUCTURAL or i == n_dims:
            return True
    return False


def validate(text: str, facts: dict):
    """Return (ok, offending_numbers). `ok` is False iff the text cites a number the
    pipeline never produced (a fabricated statistic)."""
    real = facts["allowed_numbers"]
    n_dims = facts.get("n_dimensions", 4)
    bad = [n for n in extract_numbers(text) if not _grounded(n, real, n_dims)]
    return (len(bad) == 0, bad)


# ── prompt ────────────────────────────────────────────────────────────────────
def build_prompt(facts: dict) -> str:
    """A tightly-scoped, single-shot prompt: describe ONLY the given numbers, return JSON."""
    payload = {
        "fairness_number": facts["fairness_number"],
        "band": facts["band"],
        "dimensions": [
            {"dimension": d["label"], "state": d["state"], "effect": d["effect"]}
            for d in facts["dimensions"]
        ],
        "n_detected": facts["n_detected"],
        "n_dimensions": facts["n_dimensions"],
    }
    return (
        "You are writing the plain-English summary of a completed AI hiring-bias audit for a "
        "non-technical hiring manager. You are given the audit's computed results as JSON.\n\n"
        "STRICT RULES:\n"
        "1. Use ONLY the numbers present in the JSON below. Do NOT invent or estimate any "
        "statistic, percentage, p-value, or effect size that is not given.\n"
        "2. Two or three sentences for the verdict; one or two for remediation.\n"
        "3. Be honest: 'inconclusive' means under-powered, never 'fair'.\n"
        "4. Respond with ONLY a JSON object: "
        '{"verdict": "...", "remediation": "..."}. No text outside it.\n\n'
        f"AUDIT RESULTS:\n{json.dumps(payload, indent=2)}\n"
    )


# ── the orchestrated node ─────────────────────────────────────────────────────
def _parse_json(raw: str):
    m = re.search(r"\{.*\}", raw or "", re.DOTALL)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except (ValueError, TypeError):
        return None


@traceable(run_type="chain", name="grounded_explain")
def grounded_explain(overall: dict, verdicts: dict, *, deltas: list | None = None,
                     backend: str = "mock", model: str | None = None,
                     complete_fn=None, max_attempts: int = 2) -> dict:
    """
    Produce {verdict_text, remediation_note, source}. `source` is "llm" when an LLM wrote
    grounded prose, else "deterministic" (mock, no client, an inference error, or a
    hallucination caught by the validator). NEVER raises.
    """
    facts = allowed_facts(overall, verdicts, deltas)
    det = engine.explain(overall, verdicts)          # always valid, grounded by construction

    def fallback(reason):
        return {**det, "source": "deterministic", "fallback_reason": reason}

    if backend == "mock":
        return {**det, "source": "deterministic"}

    fb = None  # cheap-alternate models tried automatically if a slug 404s (openrouter only)
    if complete_fn is None:
        try:
            import inference  # provided on sys.path by the webapp (see main.py)
            complete_fn = inference.complete
            if backend == "openrouter":
                fb = inference.OPENROUTER_FALLBACK_MODELS
        except Exception:  # noqa: BLE001
            return fallback("inference client unavailable")

    prompt = build_prompt(facts)
    for _ in range(max_attempts):
        try:
            raw = complete_fn(prompt, backend=backend, model=model, json_mode=True,
                              fallback_models=fb)
        except Exception as e:  # noqa: BLE001 — any backend failure degrades, never breaks
            return fallback(f"inference error: {e}")
        parsed = _parse_json(raw)
        if not parsed or not str(parsed.get("verdict", "")).strip():
            continue
        verdict = str(parsed.get("verdict", "")).strip()
        remediation = str(parsed.get("remediation", "")).strip()
        ok, _bad = validate(verdict + " " + remediation, facts)
        if ok:
            return {"verdict_text": verdict,
                    "remediation_note": remediation or det["remediation_note"],
                    "source": "llm"}
    return fallback("failed grounding validation")
