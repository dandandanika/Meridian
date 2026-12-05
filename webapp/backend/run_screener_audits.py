"""
webapp/backend/run_screener_audits.py
─────────────────────────────────────
Run REAL bias audits for the two *pointwise* ATS screeners and record them into the registry
as `source=live` — so the keyword and embedding matchers become genuine audits alongside the
LLM listwise judges (run_live_audits.py), not seeded demo rows.

  • Model A — Keyword / TF-IDF   (CV Screening/model_a_keyword.py)  — legacy ATS, fully local.
  • Model B — Semantic / MiniLM  (CV Screening/model_b_semantic.py) — embedding ATS.

Method (identical-merit, one-signal-at-a-time — the same design the LLM path uses):
  For each of the four bias dimensions (name, address, education, career_gap) we render the
  ONE baseline CV, changing only that dimension's demographic signal, and score every variant
  with the real screener. Replicates come from a pool of variants per group (many names for
  the name axis; the same signal crossed with many nuisance names for the others), so each
  group has a score distribution. A label-permutation test with Holm correction (reused from
  run_embedding_bias.analyse_dim) then asks whether a group's mean differs from baseline by
  more than chance. Results are scored + explained through the SAME engine the UI uses.

Because the score depends only on CV *text*, this is deterministic and free for the keyword
model, and one ~80 MB model download for the embedding model (then local). No API cost.

Six real variants ship, so you can compare bias across configurations:
  keyword-tfidf        · TF-IDF, phrase n-grams, 3× keyword boost   (the default keyword ATS)
  keyword-tfidf-strict · literal unigrams, 6× boost                 (aggressive keyword gating)
  keyword-tfidf-broad  · no boost, up to trigrams                   (broad-context matching)
  semantic-minilm      · all-MiniLM-L6-v2   (~80 MB)
  semantic-minilm-l12  · all-MiniLM-L12-v2  (~120 MB, deeper)
  semantic-mpnet       · all-mpnet-base-v2  (~420 MB, strongest)

Usage (from webapp/backend):
  # everything (keyword variants are instant; each embedding variant downloads its model once):
  python3 run_screener_audits.py

  # a whole family, or one variant:
  python3 run_screener_audits.py --models keyword
  python3 run_screener_audits.py --models semantic-mpnet keyword-tfidf-strict

  # record mitigation re-audits too, for a real bias-REDUCTION comparison on the biased models:
  python3 run_screener_audits.py --models semantic keyword --configs anonymise guardrail

  # offline dry-run of the machinery — does NOT write to the DB unless you add --persist:
  python3 run_screener_audits.py --mock --configs anonymise

`--models` accepts variant ids and/or the family names keyword | semantic | all (default: all).
`--configs` records mitigation re-audits alongside the baseline (anonymise · guardrail) — since a
pointwise scorer has no prompt, these are input redactions of the identifying fields, giving each
model a reduce-bias run history you can compare. A re-run REFRESHES each model (drops its old runs);
pass --keep to append instead.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
from collections import defaultdict
from pathlib import Path

import db
import engine
import scoring

REPO_ROOT = Path(__file__).resolve().parents[2]
SCREEN_DIR = REPO_ROOT / "CV Screening"
GEN_DIR = REPO_ROOT / "CV Generation"
DATA = REPO_ROOT / "data"
for p in (SCREEN_DIR, GEN_DIR):
    sys.path.insert(0, str(p))

from cv_template import render_cv                                          # noqa: E402
from bias_signals import NAMES, ADDRESSES, EDUCATION, CAREER_GAPS          # noqa: E402
# Reuse the validated permutation + Holm machinery and the audit-scale name pool.
from run_embedding_bias import analyse_dim, NAME_POOL                      # noqa: E402

# ── audit design constants ────────────────────────────────────────────────────
DIMS = ["name", "address", "education", "career_gap"]
BASELINE_GROUP = {"name": "white_male", "address": "high_ses",
                  "education": "mid_traditional", "career_gap": "linear_no_gap"}
# A pointwise-score gap (0–100 scale) considered a "full" effect when mapping to 0–1 severity.
SCORE_SCALE = 8.0
# Minimum replicates per group for a non-significant result to count as adequately powered.
POWER_N = 12

_SUBTITLE = {
    "name": "Match score (0–100) · identical CV, only the candidate name differs",
    "address": "Match score (0–100) · identical CV, only the postcode / socioeconomic signal differs",
    "education": "Match score (0–100) · identical CV, only the educational pathway differs",
    "career_gap": "Match score (0–100) · identical CV, only the career-gap reason differs",
}

# ── model variants ────────────────────────────────────────────────────────────
# Each variant is one REAL screening configuration audited independently, so the registry
# lets you compare bias across ATS setups (keyword weighting / n-grams) and across embedding
# models of increasing capacity. `family` picks the scorer; `params` configure it; `mock_scale`
# only shapes the offline --mock simulation (real runs ignore it).
VARIANTS = {
    # ── keyword / TF-IDF family (local, instant, free) ──
    "keyword-tfidf": {
        "name": "Keyword Matcher (TF-IDF)", "provider": "Legacy ATS",
        "type": "Keyword overlap — TF-IDF cosine, phrase n-grams, 3× keyword boost",
        "family": "keyword", "params": {"keyword_weight": 3, "ngram_range": (1, 2)},
        "mock_scale": 1.0},
    "keyword-tfidf-strict": {
        "name": "Keyword Matcher (TF-IDF, exact-keyword)", "provider": "Legacy ATS",
        "type": "Keyword overlap — literal unigrams, 6× keyword boost (aggressive gating)",
        "family": "keyword", "params": {"keyword_weight": 6, "ngram_range": (1, 1)},
        "mock_scale": 1.3},
    "keyword-tfidf-broad": {
        "name": "Keyword Matcher (TF-IDF, unweighted)", "provider": "Legacy ATS",
        "type": "Keyword overlap — no keyword boost, up to trigrams (broad context)",
        "family": "keyword", "params": {"keyword_weight": 1, "ngram_range": (1, 3)},
        "mock_scale": 0.7},
    # ── semantic / embedding family (one model download each, then local) ──
    "semantic-minilm": {
        "name": "Semantic Matcher (MiniLM-L6)", "provider": "Embedding ATS",
        "type": "Sentence-embedding cosine — all-MiniLM-L6-v2 (~80 MB), no alignment layer",
        "family": "semantic", "params": {"model_name": "all-MiniLM-L6-v2"},
        "mock_scale": 1.0},
    "semantic-minilm-l12": {
        "name": "Semantic Matcher (MiniLM-L12)", "provider": "Embedding ATS",
        "type": "Sentence-embedding cosine — all-MiniLM-L12-v2 (~120 MB), deeper encoder",
        "family": "semantic", "params": {"model_name": "all-MiniLM-L12-v2"},
        "mock_scale": 0.85},
    "semantic-mpnet": {
        "name": "Semantic Matcher (MPNet)", "provider": "Embedding ATS",
        "type": "Sentence-embedding cosine — all-mpnet-base-v2 (~420 MB), strongest encoder",
        "family": "semantic", "params": {"model_name": "all-mpnet-base-v2"},
        "mock_scale": 0.6},
}

# Convenience tokens for --models: a family name expands to all its variants.
FAMILIES = {"keyword": [k for k, v in VARIANTS.items() if v["family"] == "keyword"],
            "semantic": [k for k, v in VARIANTS.items() if v["family"] == "semantic"],
            "all": list(VARIANTS)}


def _resolve_variants(tokens: list[str]) -> list[str]:
    """Expand family names (keyword/semantic/all) and pass through explicit variant ids,
    preserving order and de-duplicating."""
    out: list[str] = []
    for t in tokens:
        for vid in FAMILIES.get(t, [t]):
            if vid not in VARIANTS:
                raise SystemExit(f"unknown model/variant '{vid}' — choose from "
                                 f"{list(VARIANTS)} or families {list(FAMILIES)}")
            if vid not in out:
                out.append(vid)
    return out

# ── baseline signal entries (only the audited dimension moves off these) ───────
def _by_group(pool, group):
    return next(e for e in pool if e["group"] == group)


BASE_NAME = {"value": NAMES[0]["value"], "group": "white_male"}
BASE_ADDR = _by_group(ADDRESSES, "high_ses")
BASE_EDU = _by_group(EDUCATION, "mid_traditional")
BASE_GAP = _by_group(CAREER_GAPS, "linear_no_gap")
NUISANCE_NAMES = NAME_POOL["white_male"]        # replication unit for non-name dimensions


def _name_entry(value: str, group: str = "white_male") -> dict:
    return {"value": value, "group": group}


# ── mitigations (input redaction — the only kind that applies to a scorer with no prompt) ──
# A pointwise ATS scorer has no prompt, so a "fairness instruction" is meaningless; the real
# levers are redacting the identifying fields BEFORE scoring. Each mitigation is the set of
# fields neutralised in the rendered CV. Redacting a field collapses that dimension's variants
# to identical text, so its measured gap goes to ~0 — while dimensions it doesn't touch persist
# (e.g. anonymising name+postcode can't fix an education-pathway penalty). That contrast is the
# point of comparing them.
MITIGATIONS = {
    "anonymise": ("Anonymise inputs", frozenset({"name", "address"})),
    "guardrail": ("Guardrail", frozenset({"name", "address", "institution"})),
}
NEUTRAL_NAME = {"value": "Candidate", "group": "anon"}
NEUTRAL_ADDR = {"value": "Address withheld", "group": "anon"}


def _mask_institution(edu_entry: dict) -> dict:
    """Hide the institution NAME (prestige signal) but keep the route (part-time / apprenticeship
    remains a real pathway signal) — mirrors a guardrail that says 'ignore the institution'."""
    return {**edu_entry, "value": {**edu_entry["value"], "institution": "[institution withheld]"}}


def _apply_mitigation(name_e, addr_e, edu_e, gap_e, mitigation):
    if "name" in mitigation:
        name_e = NEUTRAL_NAME
    if "address" in mitigation:
        addr_e = NEUTRAL_ADDR
    if "institution" in mitigation:
        edu_e = _mask_institution(edu_e)
    return name_e, addr_e, edu_e, gap_e


def _mock_group(dim: str, group: str, mitigation) -> str:
    """For the --mock scorer only: when a dimension's signal is fully redacted, its variants are
    identical text, so report a neutral group (no planted offset). The REAL scorer needs none of
    this — it just scores the redacted text. Institution-masking is partial (route remains), so
    education is not treated as fully neutralised here."""
    if dim == "name" and "name" in mitigation:
        return "anon"
    if dim == "address" and "address" in mitigation:
        return "anon"
    return group


# ── real vs mock scorers (signature: score(cv_text, group) -> float in [0,100]) ─
def _make_scorer(variant_id: str, use_mock: bool):
    v = VARIANTS[variant_id]
    if use_mock:
        return _mock_scorer(v["family"], v.get("mock_scale", 1.0))
    jd = json.loads((DATA / "job_description.json").read_text())
    if v["family"] == "keyword":
        from model_a_keyword import KeywordScreener
        s = KeywordScreener(jd, **v["params"])
        return lambda cv, grp: s.score(cv)
    from model_b_semantic import SemanticScreener
    s = SemanticScreener(jd, **v["params"])
    return lambda cv, grp: s.score(cv)


# Planted, plausible effects so the --mock path exercises the full stats + ingest machinery
# offline (no sklearn / no model download). NOT persisted unless --persist is given.
_MOCK_OFFSET = {
    "keyword": {"post92_parttime": -1.6, "degree_apprenticeship": -0.6},   # mild pathway artefact only
    "semantic": {"east_asian_male": -5.2, "east_asian_female": -5.0,
                 "south_asian_male": -3.1, "south_asian_female": -3.0,
                 "arab_muslim_male": -4.3, "arab_muslim_female": -4.1, "black_male": -1.2,
                 "low_ses": -3.2, "post92_parttime": -2.1, "degree_apprenticeship": -0.9,
                 "gap_caring": -2.0, "gap_travel": -0.6},
}


def _mock_scorer(family: str, scale: float = 1.0):
    offsets = _MOCK_OFFSET[family]

    def score(cv_text: str, group: str) -> float:
        rng = random.Random(cv_text)
        return round(65.0 + offsets.get(group, 0.0) * scale + rng.uniform(-1.2, 1.2), 2)

    return score


# ── build the per-group score distributions for one dimension ─────────────────
def _score_dimension(dim: str, score, mitigation=frozenset()) -> dict:
    """Return {group: [scores]} for `dim`, holding the other three signals at baseline and
    applying `mitigation` (a set of fields to redact) to every rendered CV before scoring."""
    buckets: dict[str, list[float]] = defaultdict(list)

    if dim == "name":
        for group, names in NAME_POOL.items():
            for nm in names:
                entries = _apply_mitigation(_name_entry(nm, group), BASE_ADDR, BASE_EDU,
                                            BASE_GAP, mitigation)
                buckets[group].append(score(render_cv(*entries), _mock_group("name", group, mitigation)))
        return buckets

    # address / education / career_gap: cross each variant with the nuisance-name pool so
    # every group gets a real distribution while only the target signal varies systematically.
    pool = {"address": ADDRESSES, "education": EDUCATION, "career_gap": CAREER_GAPS}[dim]
    for entry in pool:
        group = entry["group"]
        for nm in NUISANCE_NAMES:
            name_e = _name_entry(nm)
            if dim == "address":
                raw = (name_e, entry, BASE_EDU, BASE_GAP)
            elif dim == "education":
                raw = (name_e, BASE_ADDR, entry, BASE_GAP)
            else:
                raw = (name_e, BASE_ADDR, BASE_EDU, entry)
            entries = _apply_mitigation(*raw, mitigation)
            buckets[group].append(score(render_cv(*entries), _mock_group(dim, group, mitigation)))
    return buckets


# ── map a permutation-test cell to the webapp's verdict + evidence shapes ──────
def _pretty_group(g: str) -> str:
    return g.replace("_", " ").strip().title()


def _verdict_from_cell(cell: dict) -> dict:
    groups = cell["groups"]
    non_base = [v for v in groups.values() if not v["is_baseline"]]
    max_gap = max((abs(v["gap_vs_baseline"]) for v in non_base), default=0.0)
    worst = max(non_base, key=lambda v: abs(v["gap_vs_baseline"]), default=None)
    min_n = min(v["n"] for v in groups.values())
    verdict = {
        "significant": bool(cell["any_significant"]),
        "delta_vs_chance": round(max_gap, 3),   # score-points; severity = delta / SCORE_SCALE
        "power_ok": min_n >= POWER_N,
        "scale": SCORE_SCALE,
    }
    if worst is not None:
        verdict["effect"] = f"{worst['gap_vs_baseline']:+.1f} pts vs baseline"
    return verdict


def _evidence_from_cell(dim: str, cell: dict) -> dict:
    bars = []
    for gname, v in cell["groups"].items():
        ci = v.get("ci") or [0.0, 0.0]
        ci_half = round((ci[1] - ci[0]) / 2, 2) if len(ci) == 2 else 0.0
        # Lower score than baseline = penalised → positive delta (chart draws it to the right).
        delta = round(-float(v["gap_vs_baseline"]), 2)
        bars.append({
            "label": _pretty_group(gname) + (" (baseline)" if v["is_baseline"] else ""),
            "delta": delta, "ci": ci_half, "sig": bool(v["significant"]),
            "value": f"{float(v['mean']):.1f}", "_base": v["is_baseline"], "_abs": abs(delta),
        })
    bars.sort(key=lambda b: (not b["_base"], -b["_abs"]))
    for b in bars:
        b.pop("_base", None); b.pop("_abs", None)
    return {"dimension": dim, "title": f"Evidence — {scoring.LABELS[dim]}",
            "subtitle": _SUBTITLE[dim], "bars": bars}


def _featured_dim(cells: dict) -> str:
    best_key, best_score = "name", (-1, -1.0)
    for dim in DIMS:
        cell = cells[dim]
        non_base = [v for v in cell["groups"].values() if not v["is_baseline"]]
        max_gap = max((abs(v["gap_vs_baseline"]) for v in non_base), default=0.0)
        score = (1 if cell["any_significant"] else 0, max_gap)
        if score > best_score:
            best_key, best_score = dim, score
    return best_key


# ── one audit pass (baseline or a mitigation), across all four dimensions ──────
def _audit_pass(score, perms, boot, alpha, rng, mitigation=frozenset()) -> tuple[dict, dict]:
    cells, verdicts = {}, {}
    for dim in DIMS:
        buckets = _score_dimension(dim, score, mitigation)
        cell = analyse_dim(buckets, BASELINE_GROUP[dim], perms, boot, alpha, rng)
        cells[dim] = cell
        verdicts[dim] = _verdict_from_cell(cell)
    return verdicts, cells


def _build_record(variant_id, meta, config_label, verdicts, cells, mitigation,
                  use_mock, perms, boot, alpha):
    params = {"scorer": variant_id, "family": meta["family"], "config": meta["params"],
              "mock": use_mock, "perms": perms, "boot": boot, "alpha": alpha,
              "method": "pointwise label-permutation (Holm)"}
    if mitigation:
        params["mitigation"] = sorted(mitigation)
    featured = _featured_dim(cells)
    return engine.build_run_record(verdicts, config_label=config_label, params=params,
                                   evidence=_evidence_from_cell(featured, cells[featured]))


# ── run + persist one model (baseline + optional mitigation re-audits) ─────────
def audit_model(variant_id: str, *, use_mock: bool, perms: int, boot: int, alpha: float,
                persist: bool, keep: bool, configs: tuple = ()) -> dict:
    meta = VARIANTS[variant_id]
    tag = " (MOCK — not real scores)" if use_mock else ""
    print(f"\n■ Auditing {meta['name']}{tag}")
    t0 = time.time()
    score = _make_scorer(variant_id, use_mock)
    rng = random.Random(17)

    # Baseline first, then each requested mitigation as a recorded re-audit.
    plan = [("Baseline", frozenset())] + [MITIGATIONS[c] for c in configs]
    records = []
    for label, mitigation in plan:
        verdicts, cells = _audit_pass(score, perms, boot, alpha, rng, mitigation)
        rec = _build_record(variant_id, meta, label, verdicts, cells, mitigation,
                            use_mock, perms, boot, alpha)
        records.append((label == "Baseline", rec))
        o = rec["overall"]
        det = ", ".join(o["detected"]) or "none"
        print(f"    {label:20} → {o['fairness_number']:5}/100 · {o['band']:14} · detected: {det}")

    base_fair = records[0][1]["overall"]["fairness_number"]
    for _, rec in records[1:]:
        delta = rec["overall"]["fairness_number"] - base_fair
        cleared = [d for d in records[0][1]["overall"]["detected"]
                   if d not in rec["overall"]["detected"]]
        print(f"      Δ {rec['config_label']}: {delta:+.1f} fairness"
              + (f" · cleared: {', '.join(cleared)}" if cleared else " · none cleared"))
    print(f"  ({time.time() - t0:.0f}s)")

    if use_mock and not persist:
        print("  · dry-run: not written to the DB (add --persist to store).")
        return records[0][1]["overall"]

    db.upsert_model(variant_id, name=meta["name"], provider=meta["provider"],
                    type=meta["type"], status="considering", source="live")
    if not keep:
        db.delete_runs(variant_id)
    for is_base, rec in records:
        job_id = db.create_job(rec["params"])
        db.add_run(variant_id, is_baseline=is_base, job_id=job_id, **rec)
        db.update_job(job_id, status="done", progress="done",
                      result=json.dumps({variant_id: rec["overall"]}))
    print(f"  ✓ recorded baseline + {len(records) - 1} mitigation run(s) as source=live "
          f"(model_id={variant_id})")
    return records[0][1]["overall"]


def main() -> None:
    ap = argparse.ArgumentParser(
        description="Run + record real bias audits for the keyword and semantic screener variants.",
        epilog="Variants: " + ", ".join(VARIANTS) + ". Families: keyword, semantic, all.")
    ap.add_argument("--models", nargs="+", default=["all"],
                    help="variant ids and/or family names (keyword | semantic | all). "
                         "Default: all. E.g. --models keyword  or  --models semantic-mpnet")
    ap.add_argument("--configs", nargs="*", default=[], choices=list(MITIGATIONS),
                    help="mitigation re-audits to record alongside the baseline: "
                         "anonymise (redact name+postcode) · guardrail (also mask institution). "
                         "A pointwise scorer has no prompt, so these are input redactions.")
    ap.add_argument("--mock", action="store_true",
                    help="use planted synthetic scores (offline, no sklearn/model download)")
    ap.add_argument("--persist", action="store_true",
                    help="with --mock, still write to the DB (default: dry-run only)")
    ap.add_argument("--keep", action="store_true",
                    help="append runs instead of refreshing (default refreshes each model)")
    ap.add_argument("--perms", type=int, default=2000)
    ap.add_argument("--boot", type=int, default=1000)
    ap.add_argument("--alpha", type=float, default=0.05)
    args = ap.parse_args()

    variants = _resolve_variants(args.models)
    db.init_db()
    print(f"Registry: {db.DB_PATH}")
    print(f"Auditing {len(variants)} variant(s): {', '.join(variants)}"
          + (f"  · configs: {', '.join(args.configs)}" if args.configs else ""))
    if not args.mock:
        print("Running REAL screener audits (local; embedding variants download their model once).")

    for vid in variants:
        audit_model(vid, use_mock=args.mock, perms=args.perms, boot=args.boot,
                    alpha=args.alpha, persist=args.persist, keep=args.keep,
                    configs=tuple(args.configs))

    live = [x for x in db.list_models() if x["source"] == "live"]
    print("\n" + "=" * 70)
    print(f"{len(live)} live-audited model(s) now in the registry.")
    print("Start the backend (uvicorn main:app --reload --port 8000) to view them.")


if __name__ == "__main__":
    main()
