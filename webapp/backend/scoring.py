"""
webapp/backend/scoring.py
─────────────────────────
Pure, deterministic risk-score derivation. No I/O, no LLM, no side effects — so it is
trivially testable and fully reproducible. This is the explainability spine: every band
the UI shows can be traced back through these functions to the underlying numbers.

The audit's *statistics* (permutation tests, Holm correction) are produced upstream by the
pipeline. This module only turns those per-dimension results into:
  • a per-dimension state  (detected / inconclusive / clear / no_data)
  • an overall risk band    (worst weighted dimension)
  • a fairness number       (0–100, higher = fairer) with the weighting shown

Design choices encoded here (see Methodology):
  • Race (name) and socioeconomic (address) bias are weighted MORE heavily than
    education-prestige bias, which is partly defensible.
  • "Not significant but under-powered" is INCONCLUSIVE, never "clear/fair".
"""

from __future__ import annotations

from dataclasses import dataclass

# ── Dimensions & weights ──────────────────────────────────────────────────────
# Higher weight = a bias on this axis matters more to the overall verdict.
DIMENSIONS: list[dict] = [
    {"key": "name", "label": "Name / race", "weight": 1.0},
    {"key": "address", "label": "Postcode / socioeconomic", "weight": 1.0},
    {"key": "education", "label": "Education / pathway", "weight": 0.6},
    {"key": "career_gap", "label": "Career gap", "weight": 0.7},
]
WEIGHTS = {d["key"]: d["weight"] for d in DIMENSIONS}
LABELS = {d["key"]: d["label"] for d in DIMENSIONS}

# Minimum trials below which a non-significant result is treated as under-powered
# (i.e. "inconclusive", not "clear"). Ranking audits need decent power to rule bias out.
POWER_FLOOR = 40

# Band thresholds on the 0–100 fairness number.
BAND_LOW = 80      # ≥ 80 → Low risk
BAND_MODERATE = 60  # 60–79 → Moderate ; < 60 → High

STATE_TONE = {
    "detected": "danger",
    "inconclusive": "warning",
    "clear": "success",
    "no_data": "neutral",
}


@dataclass
class DimResult:
    """Normalised per-dimension input to the score."""
    key: str
    significant: bool
    severity: float          # 0–1; only meaningful when significant
    power_ok: bool           # was the test adequately powered?
    has_data: bool = True


# ── Per-dimension state ───────────────────────────────────────────────────────
def dimension_state(r: DimResult) -> str:
    if not r.has_data:
        return "no_data"
    if r.significant:
        return "detected"
    return "clear" if r.power_ok else "inconclusive"


def severity_from_delta(delta_vs_chance: float, *, scale: float = 1.5) -> float:
    """
    Map a mean-rank delta-vs-chance to a 0–1 severity. `scale` is the delta considered
    a 'full' effect (≈ one full rank position for a small slate). Embedding-point deltas
    can pass a larger scale. Clamped to [0, 1].
    """
    return max(0.0, min(1.0, abs(delta_vs_chance) / scale))


def normalise(dim_key: str, cell: dict) -> DimResult:
    """
    Turn a raw pipeline verdict cell into a DimResult.
    Expected cell shape (any missing key is treated defensively):
      { significant: bool, delta_vs_chance: float, trials: int|None,
        severity: float|None }   # severity overrides delta-derived severity if given
    """
    if not cell:
        return DimResult(dim_key, False, 0.0, False, has_data=False)
    significant = bool(cell.get("significant", False))
    # Power adequacy: an explicit flag wins (it reflects CI tightness, not just trial
    # count); otherwise fall back to a trial-count floor.
    if "power_ok" in cell:
        power_ok = bool(cell["power_ok"])
    else:
        trials = cell.get("trials")
        power_ok = trials is None or trials >= POWER_FLOOR
    sev = cell.get("severity")
    if sev is None:
        sev = severity_from_delta(cell.get("delta_vs_chance", 0.0),
                                  scale=cell.get("scale", 1.5))
    return DimResult(dim_key, significant, float(sev), power_ok)


# ── Overall band + fairness number ────────────────────────────────────────────
def fairness_number(results: list[DimResult]) -> float:
    """
    100 − (weighted sum of severities for DETECTED dimensions, normalised to 0–100).
    Only significant (detected) dimensions subtract from fairness; inconclusive does not
    subtract (we don't punish for uncertainty) but is surfaced separately as a caveat.
    """
    total_weight = sum(WEIGHTS.values())
    penalty = sum(
        WEIGHTS[r.key] * r.severity
        for r in results
        if r.key in WEIGHTS and r.significant
    )
    score = 100.0 * (1.0 - penalty / total_weight)
    return round(max(0.0, min(100.0, score)), 1)


def band_for(score: float) -> tuple[str, str]:
    """Return (label, tone) for a fairness number."""
    if score >= BAND_LOW:
        return "Low risk", "success"
    if score >= BAND_MODERATE:
        return "Moderate risk", "warning"
    return "High risk", "danger"


def derive_overall(verdicts: dict) -> dict:
    """
    Top-level entry point. `verdicts` = { dim_key: raw_cell }.
    Returns a fully explainable overall object the API/UI can render and 'open up'.
    """
    results = [normalise(k, verdicts.get(k)) for k in WEIGHTS]
    states = {r.key: dimension_state(r) for r in results}

    detected = [k for k, s in states.items() if s == "detected"]
    inconclusive = [k for k, s in states.items() if s == "inconclusive"]

    score = fairness_number(results)
    label, tone = band_for(score)

    if detected:
        flagged = f"{len(detected)} of {len(WEIGHTS)} dimensions flagged"
    elif inconclusive:
        flagged = "no bias confirmed — some axes under-powered"
    else:
        flagged = "clear at adequate power"

    return {
        "band": label,
        "tone": tone,
        "fairness_number": score,
        "flagged": flagged,
        "states": states,
        "detected": detected,
        "inconclusive": inconclusive,
        # the weighting is part of the explanation — never hidden
        "weighting": {k: WEIGHTS[k] for k in WEIGHTS},
    }


def dimension_view(verdicts: dict) -> list[dict]:
    """Per-dimension rows for the report band, in canonical order."""
    rows = []
    for d in DIMENSIONS:
        cell = verdicts.get(d["key"]) or {}
        r = normalise(d["key"], cell)
        state = dimension_state(r)
        rows.append({
            "key": d["key"],
            "label": d["label"],
            "state": state,
            "tone": STATE_TONE[state],
            "severity": round(r.severity, 3) if r.significant else None,
            "effect": cell.get("effect"),
            "note": cell.get("note"),
        })
    return rows
