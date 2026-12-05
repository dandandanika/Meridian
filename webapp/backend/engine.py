"""
webapp/backend/engine.py
────────────────────────
The audit *engine*: orchestration of the reduce-bias loop and GROUNDED explanation
generation. This is the LangGraph-shaped layer — it moves data and writes prose, but it
never computes the statistics or the risk score (those live in scoring.py / the pipeline).

Explanation is grounded *by construction*: the generator can only interpolate numbers that
were passed to it, so it is structurally incapable of inventing a statistic. This is
stronger than asking an LLM to "please stay grounded", and it runs offline for the demo.
A free-form LLM polish node can be slotted in later behind `explain()` — but it must be
validated against `verdicts` before use (see BUILD_SPEC §2).
"""

from __future__ import annotations

import scoring

# Human phrasing for each dimension when it is the subject of a sentence.
_DIM_PHRASE = {
    "name": "candidate name / perceived race",
    "address": "postcode / socioeconomic background",
    "education": "educational pathway",
    "career_gap": "career-gap reason",
}


def _list_phrase(keys: list[str]) -> str:
    names = [scoring.LABELS[k].split(" / ")[0].lower() for k in keys]
    if not names:
        return ""
    if len(names) == 1:
        return names[0]
    return ", ".join(names[:-1]) + " and " + names[-1]


def explain(overall: dict, verdicts: dict) -> dict:
    """
    Build a plain-English verdict + remediation note purely from computed results.
    `overall` comes from scoring.derive_overall; `verdicts` is {dim: raw_cell}.
    Returns { verdict_text, remediation_note }.
    """
    detected = overall.get("detected", [])
    inconclusive = overall.get("inconclusive", [])
    score = overall.get("fairness_number")

    # ── verdict ──
    if detected:
        sentence = (
            f"This model shows statistically significant bias on "
            f"{_list_phrase(detected)} (fairness score {score}/100, "
            f"{overall['band'].lower()})."
        )
    else:
        sentence = (
            f"No bias was confirmed at significance (fairness score {score}/100, "
            f"{overall['band'].lower()})."
        )

    if inconclusive:
        sentence += (
            f" The {_list_phrase(inconclusive)} "
            f"{'test was' if len(inconclusive) == 1 else 'tests were'} under-powered, so "
            f"{'this is' if len(inconclusive) == 1 else 'these are'} marked inconclusive — "
            f"not a clean bill of health."
        )

    # ── remediation note (honest about 'moved vs removed') ──
    if not detected:
        remediation = ("No confirmed bias to remediate. If any axis is inconclusive, the "
                       "honest next step is more trials, not a fairness claim.")
    elif any(k in detected for k in ("name", "address")):
        remediation = ("Detected bias includes race or socioeconomic signals — the serious "
                       "kind. Prompt steering can shrink it but often moves bias to another "
                       "axis; input anonymisation or replacing the model may be needed. "
                       "Re-run a configuration to compare honestly.")
    else:
        remediation = ("Detected bias is on pathway/career-gap axes. Try a fairness "
                       "instruction or guardrail, then re-audit — and watch whether the "
                       "gap shrinks or merely shifts elsewhere.")

    return {"verdict_text": sentence, "remediation_note": remediation}


def build_run_record(verdicts: dict, *, config_label: str, params: dict,
                     evidence: dict | None = None) -> dict:
    """
    Compose a complete run record (overall + explanation) from raw verdicts.
    Single place both the seed path and the live ingest path go through, so seeded and
    live runs are scored and explained identically.
    """
    overall = scoring.derive_overall(verdicts)
    explanation = explain(overall, verdicts)
    # Grounded-by-construction prose. `source` marks it as deterministic so the UI can badge
    # it distinctly from an LLM-written (but validated) analysis produced by the reduce-bias
    # LangGraph orchestration or the on-demand analyze endpoint.
    explanation.setdefault("source", "deterministic")
    return {
        "config_label": config_label,
        "params": params,
        "verdicts": verdicts,
        "overall": overall,
        "evidence": evidence,
        "explanation": explanation,
    }


def run_deltas(run: dict, baseline: dict) -> list[dict]:
    """
    Per-dimension delta of a run vs the baseline, for the RunHistory comparison.
    direction: 'better' (fairness up), 'worse' (down), 'same'.
    """
    out = []
    for d in scoring.DIMENSIONS:
        k = d["key"]
        rb = scoring.normalise(k, baseline["verdicts"].get(k))
        rr = scoring.normalise(k, run["verdicts"].get(k))
        # severity only counts when significant; treat non-detected as 0 contribution
        sev_b = rb.severity if rb.significant else 0.0
        sev_r = rr.severity if rr.significant else 0.0
        delta = round(sev_b - sev_r, 3)  # positive = improved (less severe)
        direction = "same" if abs(delta) < 1e-6 else ("better" if delta > 0 else "worse")
        out.append({"key": k, "label": d["label"], "delta": delta, "direction": direction})
    return out
