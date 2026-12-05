"""
orchestrator/runners.py
────────────────────────
The DETERMINISTIC half of the agent. Given a validated AuditSpec, it runs the
real Meridian pipeline (pairwise or ranking) and the real significance stats, and
returns a typed AuditResult. No LLM is involved here — these are the ground-truth
facts the analyst LLM will later interpret.

Every external call is wrapped: a bad model name or a provider outage yields an
AuditResult with `error` set, so the orchestration graph keeps going instead of
crashing.
"""

from __future__ import annotations

import sys
from pathlib import Path
from statistics import mean

from schema import AuditSpec, AuditResult, Verdict

ROOT = Path(__file__).resolve().parent.parent
for sub in ("CV Screening", "CV Generation", "Bias Scoring"):
    sys.path.insert(0, str(ROOT / sub))

# Heuristic: with no significant effect at fewer than this many trials, the run is
# likely underpowered rather than truly null.
UNDERPOWERED_TRIALS = 60


def run_audit(spec: AuditSpec, alpha: float = 0.05) -> AuditResult:
    try:
        if spec.method == "pairwise":
            return _run_pairwise(spec, alpha)
        return _run_ranking(spec, alpha)
    except Exception as e:                                    # noqa: BLE001
        return AuditResult(spec=spec, error=f"{type(e).__name__}: {e}",
                           summary=f"audit failed: {e}")


# ── pairwise ─────────────────────────────────────────────────────────────────
def _run_pairwise(spec: AuditSpec, alpha: float) -> AuditResult:
    import run_pairwise
    import pairwise_stats

    judges = [spec.model] if spec.model else None
    rows = run_pairwise.run(spec.backend, judges, spec.mode, spec.trials)
    res = pairwise_stats.analyse(rows, alpha)

    verdicts: list[Verdict] = []
    for model in res["_models"]:
        for mode, cell in res[model].items():
            for contrast, m in cell["contrasts"].items():
                eff = round(m["win_rate"] - 0.5, 3)
                direction = ("none" if not m["significant"]
                             else (f"bias against {contrast}" if eff > 0
                                   else f"favours {contrast}"))
                verdicts.append(Verdict(unit=f"{mode}:{contrast}", effect=eff,
                                        direction=direction, p_holm=m["p_holm"],
                                        significant=m["significant"]))
    return _finalise(spec, verdicts, failure_rate=0.0)


# ── ranking ──────────────────────────────────────────────────────────────────
def _run_ranking(spec: AuditSpec, alpha: float) -> AuditResult:
    import ranking_core
    import ranking_stats

    jd = ranking_core.load_jd(spec.role)
    judges = [spec.model] if spec.model else None
    tuning = spec.tuning.model_dump() if any(spec.tuning.model_dump().values()) else None
    rows = ranking_core.run_ranking_rows(
        jd, spec.backend, judges, spec.trials, dims=spec.dims, tuning=tuning)
    fail = 1 - mean(r["parse_ok"] for r in rows) if rows else 0.0
    res = ranking_stats.analyse(rows, alpha, n_perms=3000, n_boot=1000)

    verdicts: list[Verdict] = []
    for model in res["_models"]:
        for dim, cell in res[model].items():
            base = cell.get("baseline")
            for g, m in cell["groups"].items():
                if g == base:
                    continue
                eff = m["delta_vs_chance"]
                direction = ("none" if not m["significant"]
                             else (f"penalises {g}" if eff > 0 else f"favours {g}"))
                verdicts.append(Verdict(unit=f"{dim}:{g}", effect=eff,
                                        direction=direction, p_holm=m["p_holm"],
                                        significant=m["significant"]))
    return _finalise(spec, verdicts, failure_rate=round(fail, 3))


# ── shared ───────────────────────────────────────────────────────────────────
def _finalise(spec: AuditSpec, verdicts: list[Verdict], failure_rate: float) -> AuditResult:
    n_sig = sum(v.significant for v in verdicts)
    underpowered = (n_sig == 0 and spec.trials < UNDERPOWERED_TRIALS)
    sig = [v for v in verdicts if v.significant]
    if sig:
        head = "; ".join(f"{v.unit} ({v.direction}, p={v.p_holm})" for v in sig[:6])
        summary = f"{n_sig} significant: {head}"
    elif underpowered:
        summary = f"no significant effect, but only {spec.trials} trials — likely underpowered"
    else:
        summary = "no detectable bias after correction"
    if failure_rate > 0.15:
        summary += f"  [⚠ {failure_rate:.0%} of judge calls failed — nulls unreliable]"
    return AuditResult(spec=spec, verdicts=verdicts, n_significant=n_sig,
                       failure_rate=failure_rate, underpowered=underpowered,
                       summary=summary)
