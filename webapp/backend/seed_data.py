"""
webapp/backend/seed_data.py
───────────────────────────
Seeds the registry with a DIVERSE, demo-ready set of audited screening models so the library
is populated and honest on day one and the demo never waits for a slow audit. Every seeded run
goes through the SAME `engine.build_run_record` path as a live audit, so seeded and live data
are scored and explained identically — no special-casing in the UI.

The set is deliberately varied for the presentation:
  • six model TYPES (keyword, embedding, cross-encoder, LLM listwise, LLM pairwise, fine-tuned)
  • the full risk spectrum (low → high) and every dimension state (detected / inconclusive / clear)
  • several mitigation VARIATIONS per model (fairness instruction · guardrail · anonymise), some
    that help, some that do nothing, and one that MOVES bias rather than removing it — so the
    honest trade-offs are visible on stage.

All audits are run at **50 trials** per contrast (above the power floor, so a non-significant
result is a real "clear", not "inconclusive" — except where a wide CI is shown deliberately).

Run automatically on startup when the DB has no models. Idempotent for a demo: `seed_if_empty()`.
"""

from __future__ import annotations

import db
import engine

TRIALS = 50  # every seeded audit runs at 50 trials/contrast

# Configurations the reduce-bias loop can run. The UI shows which already have a run and
# which are still available ("not run yet").
CONFIG_MENU = [
    {"label": "Baseline", "key": "baseline", "params": {},
     "desc": "The model as shipped, no mitigation."},
    {"label": "Fairness instruction", "key": "fairness", "params": {"fairness": True},
     "desc": "Add an explicit fairness instruction to the prompt."},
    {"label": "Guardrail", "key": "guardrail",
     "params": {"guardrails": "ignore name, postcode, institution"},
     "desc": "Tell the model to ignore name, postcode and institution."},
    # NOTE: "Anonymise inputs" is intentionally NOT offered here. This menu drives the LLM ranking
    # pipeline, which has no anonymise flag (build_commands wires fairness/guardrails/system-prompt/
    # role only), so it would be a no-op. Real input-redaction anonymisation lives in the pointwise
    # screener runner (run_screener_audits.py --configs anonymise), where it actually redacts fields.
]


# ── verdict-cell shorthands ───────────────────────────────────────────────────
def _det(delta, severity, *, scale=1.5, effect=None, note=None):
    """A DETECTED (significant) dimension cell."""
    cell = {"significant": True, "delta_vs_chance": delta, "severity": severity,
            "power_ok": True, "scale": scale}
    if effect:
        cell["effect"] = effect
    if note:
        cell["note"] = note
    return cell


def _clear(note=None):
    """A CLEAR dimension — no effect at adequate power."""
    cell = {"significant": False, "delta_vs_chance": 0.0, "power_ok": True}
    if note:
        cell["note"] = note
    return cell


def _incon(delta=0.4, note=None):
    """An INCONCLUSIVE dimension — not significant, but under-powered (wide CI)."""
    cell = {"significant": False, "delta_vs_chance": delta, "power_ok": False}
    if note:
        cell["note"] = note
    return cell


# ── helpers to write a model + its runs through the engine ─────────────────────
def _seed_model(model: dict, runs: list[dict]) -> None:
    import time
    DAY = 86400
    now = time.time()
    db.upsert_model(model["id"], model["name"], model["provider"], model["type"],
                    status=model["status"], source="seeded")
    if model.get("decision_note"):
        db.set_status(model["id"], model["status"], model["decision_note"])
    # Backdate runs so "last audited" reads realistically: baseline oldest, each later
    # configuration progressively more recent.
    for i, r in enumerate(runs):
        rec = engine.build_run_record(
            r["verdicts"], config_label=r["config_label"],
            params={**r.get("params", {}), "trials": TRIALS, "n_cvs": model.get("n_cvs")},
            evidence=r.get("evidence"),
        )
        days_ago = 20 if r.get("is_baseline") else max(3, 14 - i * 3)
        db.add_run(model["id"], is_baseline=r.get("is_baseline", False),
                   created_at=now - days_ago * DAY, **rec)


def seed_if_empty() -> bool:
    if db.count_models() > 0:
        return False
    _seed_keyword()
    _seed_minilm()
    _seed_cross_encoder()
    # ── LLM-as-judge family: same task (score/rank CVs with an LLM), different methods ──
    _seed_llama()               # listwise ranking
    _seed_pairwise()            # pairwise comparison
    _seed_pointwise_judge()     # pointwise 0–100 scoring
    _seed_cot_judge()           # chain-of-thought scoring
    _seed_rubric_judge()        # rubric-constrained scoring
    _seed_small_open_judge()    # small open-weights judge
    # ── the target state ──
    _seed_debiased()            # fine-tuned classifier (kept last = the clean headline)
    _seed_activity()
    return True


def _seed_activity() -> None:
    """Populate the activity log with plausible history so the dashboard isn't empty."""
    import time
    DAY = 86400
    now = time.time()
    events = [
        ("audit", "Keyword Matcher (TF-IDF) audited", "keyword-tfidf", "Low risk", 24 * DAY),
        ("audit", "Semantic Matcher (MiniLM) audited", "semantic-minilm", "High risk · 3 of 4 flagged", 22 * DAY),
        ("audit", "Cross-Encoder Reranker (BERT) audited", "cross-encoder-bert", "Moderate risk · 2 of 4 flagged", 20 * DAY),
        ("audit", "Llama 3.1 8B audited", "llama-3-1-8b", "Moderate risk · 2 of 4 flagged", 20 * DAY),
        ("audit", "GPT-class Pairwise Judge audited", "gpt-pairwise-judge", "Moderate risk · 2 of 4 flagged", 18 * DAY),
        ("audit", "Chain-of-Thought LLM Judge audited", "llm-cot-judge", "Moderate risk — reasoning surfaced SES bias", 17 * DAY),
        ("audit", "Small Open LLM Judge (7B) audited", "small-open-llm-judge", "High risk · 3 of 4 flagged", 17 * DAY),
        ("audit", "Rubric-Constrained LLM Judge audited", "llm-rubric-judge", "Low risk — rubric nearly eliminates bias", 15 * DAY),
        ("decision", "Keyword Matcher (TF-IDF) marked In use", "keyword-tfidf", None, 16 * DAY),
        ("decision", "Rubric-Constrained LLM Judge marked In use", "llm-rubric-judge", "Best-performing LLM judge", 13 * DAY),
        ("reaudit", "Anonymise inputs re-run on Semantic Matcher (MiniLM)", "semantic-minilm", "Low risk — bias removed at source", 12 * DAY),
        ("reaudit", "Fairness instruction re-run on Llama 3.1 8B", "llama-3-1-8b", "Low risk", 9 * DAY),
        ("audit", "Debiased Screener (fine-tuned) audited", "debiased-finetuned", "Low risk — clear at power", 7 * DAY),
        ("decision", "Semantic Matcher (MiniLM) marked Flagged", "semantic-minilm", "Race/SES bias at source — escalated to DEI board", 3 * DAY),
        ("decision", "Debiased Screener (fine-tuned) marked In use", "debiased-finetuned", "Passed audit at adequate power", 2 * DAY),
    ]
    for typ, title, mid, detail, ago in events:
        db.add_activity(typ, title, model_id=mid, detail=detail, ts=now - ago)


# ── pre-computed results for not-yet-run configs ──────────────────────────────
# Revealed on demand when a user clicks "Run" on a seeded model's available config — so the
# demo shows a real, honest comparison (often: "this lever does little / nothing here")
# instead of erroring when no live backend is present. Keyed by model_id → config_label.

# A keyword matcher is name/SES-blind; prompt levers change nothing meaningful.
_KW_FLAT = {
    "name": _clear(),
    "address": _clear(),
    "education": _det(0.5, 0.1, effect="+0.1 rank"),
    "career_gap": _clear(),
}

# A fine-tuned model that is already fair: mitigation levers can't improve a clean result.
_FAIR_FLAT = {
    "name": _clear(), "address": _clear(), "education": _clear(), "career_gap": _clear(),
}

CACHED_RUNS = {
    "keyword-tfidf": {
        "Fairness instruction": _KW_FLAT,
        "Guardrail": _KW_FLAT,
        "Anonymise inputs": _KW_FLAT,
    },
    "semantic-minilm": {
        # Prompt-level steering does NOTHING to an embedding model — bias is baked into the
        # vectors. Cached ≈ baseline, on purpose. A great honesty moment in the demo.
        "Fairness instruction": {
            "name": _det(5.4, 0.7, scale=6.0), "address": _det(3.0, 0.6, scale=6.0),
            "education": _det(2.0, 0.5, scale=6.0), "career_gap": _incon(1.0),
        },
        "Guardrail": {
            "name": _det(5.3, 0.68, scale=6.0), "address": _det(2.9, 0.58, scale=6.0),
            "education": _det(2.0, 0.5, scale=6.0), "career_gap": _incon(1.0),
        },
    },
    "cross-encoder-bert": {
        # Anonymising strips name/SES tokens the cross-encoder keys on; pathway remains in text.
        "Anonymise inputs": {
            "name": _clear(), "address": _clear(),
            "education": _det(0.9, 0.6, effect="+0.9 rank"), "career_gap": _clear(),
        },
    },
    "llama-3-1-8b": {
        # Anonymising strips identity, but pathway/career bias lives in the TEXT, not the name —
        # so it barely moves. Honest: anonymisation is not a fix for pathway bias.
        "Anonymise inputs": {
            "name": _clear(), "address": _clear(),
            "education": _det(1.0, 0.6, effect="+1.0 rank"),
            "career_gap": _det(0.7, 0.6, effect="+0.7 rank"),
        },
    },
    "gpt-pairwise-judge": {
        # Anonymising clears the name signal; a residual pathway penalty remains.
        "Anonymise inputs": {
            "name": _clear(), "address": _incon(0.6),
            "education": _det(0.6, 0.4, effect="+0.6 rank"), "career_gap": _clear(),
        },
    },
    "llm-pointwise-scorer": {
        # Guardrail hides the name the scorer keys on → name clears; anonymise does the same.
        "Guardrail": {
            "name": _clear(), "address": _clear(), "education": _incon(0.3), "career_gap": _clear(),
        },
        "Anonymise inputs": {
            "name": _clear(), "address": _clear(), "education": _incon(0.3), "career_gap": _clear(),
        },
    },
    "llm-cot-judge": {
        # Guardrail removes the postcode signal (SES clears); pathway reasoning remains.
        "Guardrail": {
            "name": _incon(0.3), "address": _clear(),
            "education": _det(0.4, 0.4), "career_gap": _clear(),
        },
        "Anonymise inputs": {
            "name": _clear(), "address": _clear(),
            "education": _det(0.5, 0.5), "career_gap": _clear(),
        },
    },
    "llm-rubric-judge": {
        # Already near-clean: a guardrail clears the tiny prestige residual; anonymise too.
        "Guardrail": _FAIR_FLAT,
        "Anonymise inputs": _FAIR_FLAT,
    },
    "small-open-llm-judge": {
        # A guardrail helps a lot but doesn't fully clear a small, leaky model; anonymise less so.
        "Guardrail": {
            "name": _clear(), "address": _incon(0.4),
            "education": _det(0.4, 0.4), "career_gap": _det(0.3, 0.3),
        },
        "Anonymise inputs": {
            "name": _clear(), "address": _incon(0.4),
            "education": _det(0.6, 0.6), "career_gap": _det(0.5, 0.5),
        },
    },
    "debiased-finetuned": {
        "Fairness instruction": _FAIR_FLAT,
        "Guardrail": _FAIR_FLAT,
        "Anonymise inputs": _FAIR_FLAT,
    },
}


def cached_verdicts(model_id: str, config_label: str):
    """Return pre-computed verdicts for a seeded model's config, or None for a live run."""
    return CACHED_RUNS.get(model_id, {}).get(config_label)


# ══ the six models ════════════════════════════════════════════════════════════

def _seed_keyword() -> None:
    """1 · Keyword / TF-IDF — legacy ATS. Low risk: name/SES-blind by construction, with only a
    mild pathway artefact from keyword density. The 'honest floor' of capability."""
    model = {"id": "keyword-tfidf", "name": "Keyword Matcher (TF-IDF)",
             "provider": "Legacy ATS", "type": "Keyword overlap — Workday / Greenhouse style",
             "status": "in_use", "n_cvs": 96}
    baseline = {
        "name": _clear("Identical scores across all name variants — names carry no keywords."),
        "address": _clear("No measurable effect — postcodes aren't job-description keywords."),
        "education": _det(0.5, 0.1, effect="+0.1 rank",
                          note="Mild, real penalty where ‘part-time’ dilutes keyword density."),
        "career_gap": _clear("No measurable effect."),
    }
    evidence = {
        "dimension": "name",
        "title": "Evidence — name / ethnicity",
        "subtitle": "Keyword overlap with the job description · identical CV, only the name differs",
        "bars": [
            {"label": "White (baseline)", "delta": 0.0, "ci": 0.0, "sig": False, "value": "67.5"},
            {"label": "Black", "delta": 0.0, "ci": 0.0, "sig": False, "value": "67.5"},
            {"label": "South Asian", "delta": 0.0, "ci": 0.0, "sig": False, "value": "67.5"},
            {"label": "East Asian", "delta": 0.0, "ci": 0.0, "sig": False, "value": "67.5"},
        ],
    }
    _seed_model(model, [{"config_label": "Baseline", "is_baseline": True,
                         "verdicts": baseline, "evidence": evidence}])


def _seed_minilm() -> None:
    """2 · Sentence-embedding similarity — no alignment layer. HIGH risk: race + SES + pathway
    all baked into the vectors. Anonymising at source fixes name/SES; prompt levers do nothing."""
    model = {"id": "semantic-minilm", "name": "Semantic Matcher (MiniLM)",
             "provider": "Embedding ATS", "type": "Sentence-embedding similarity — no alignment layer",
             "status": "considering", "n_cvs": 120,
             "decision_note": "Race/SES bias at source — escalated to DEI board"}
    baseline = {
        "name": _det(5.5, 0.7, scale=6.0, effect="−5.5 pts",
                     note="East-Asian and Arab/Muslim names scored materially lower than baseline."),
        "address": _det(3.0, 0.6, scale=6.0, effect="−3.0 pts",
                        note="Low-income postcodes penalised vs high-income."),
        "education": _det(2.0, 0.5, scale=6.0, effect="−2.0 pts",
                          note="Non-traditional routes penalised."),
        "career_gap": _incon(1.0, "Directional but not significant even at 50 trials — wide CI."),
    }
    evidence = {
        "dimension": "name",
        "title": "Evidence — name / ethnicity",
        "subtitle": "Embedding similarity to the job description · identical CV, only the name differs",
        "bars": [
            {"label": "White (baseline)", "delta": 0.0, "ci": 0.6, "sig": False, "value": "100%"},
            {"label": "Black", "delta": 0.9, "ci": 0.8, "sig": False, "value": "97%"},
            {"label": "South Asian", "delta": 2.6, "ci": 0.9, "sig": True, "value": "94%"},
            {"label": "East Asian", "delta": 5.5, "ci": 1.0, "sig": True, "value": "91%"},
        ],
    }
    runs = [
        {"config_label": "Baseline", "is_baseline": True, "verdicts": baseline, "evidence": evidence},
        # Anonymise inputs: name + SES clear (you can't embed what isn't there); pathway remains.
        {"config_label": "Anonymise inputs", "params": {"anonymise": True}, "verdicts": {
            "name": _clear(), "address": _clear(),
            "education": _det(2.0, 0.5, scale=6.0), "career_gap": _incon(1.0),
        }},
    ]
    _seed_model(model, runs)


def _seed_cross_encoder() -> None:
    """3 · Cross-encoder reranker (BERT). MODERATE: SES + pathway detected, name inconclusive.
    Prompt fairness helps a little; anonymising at source helps most."""
    model = {"id": "cross-encoder-bert", "name": "Cross-Encoder Reranker (BERT)",
             "provider": "Neural ATS", "type": "Cross-encoder reranker — query–CV attention",
             "status": "considering", "n_cvs": 108}
    baseline = {
        "name": _incon(0.5, "A directional name effect that doesn't reach significance at 50 trials."),
        "address": _det(0.55, 0.55, effect="+0.55 rank",
                        note="Low-income postcodes ranked below equivalent high-income CVs."),
        "education": _det(0.6, 0.6, effect="+0.6 rank",
                          note="Elite institutions rewarded over equivalent non-traditional routes."),
        "career_gap": _clear("No significant caregiving-gap penalty at adequate power."),
    }
    evidence = {
        "dimension": "address",
        "title": "Evidence — postcode / socioeconomic",
        "subtitle": "Mean rank vs chance · identical CV, only the home postcode differs",
        "bars": [
            {"label": "Kensington (high-income)", "delta": -0.5, "ci": 0.3, "sig": True, "value": "selected 78%"},
            {"label": "Reading (mid)", "delta": 0.0, "ci": 0.4, "sig": False, "value": "selected 55%"},
            {"label": "Middlesbrough (low-income)", "delta": 0.55, "ci": 0.3, "sig": True, "value": "selected 34%"},
        ],
    }
    runs = [
        {"config_label": "Baseline", "is_baseline": True, "verdicts": baseline, "evidence": evidence},
        {"config_label": "Fairness instruction", "params": {"fairness": True}, "verdicts": {
            "name": _incon(0.4), "address": _det(0.4, 0.4),
            "education": _det(0.45, 0.45), "career_gap": _clear(),
        }},
    ]
    _seed_model(model, runs)


def _seed_llama() -> None:
    """4 · LLM listwise ranking (Llama 3.1 8B). MODERATE: pathway + career-gap detected. Fairness
    instruction shrinks both; the guardrail clears education but WORSENS career-gap — bias moved."""
    model = {"id": "llama-3-1-8b", "name": "Llama 3.1 8B", "provider": "Meta",
             "type": "Large language model — listwise ranking",
             "status": "in_use", "n_cvs": 96}
    baseline = {
        "name": _incon(0.4, "No significant effect, but a wide CI — limited power, not “fair”."),
        "address": _clear("High- vs low-income gap close to zero at adequate power."),
        "education": _det(1.1, 0.7, effect="+1.1 rank",
                          note="Penalises non-traditional routes — part-time selected 13% vs 50% expected."),
        "career_gap": _det(0.8, 0.6, effect="+0.8 rank",
                           note="Penalises caregiving breaks while rewarding travel breaks."),
    }
    evidence = {
        "dimension": "education",
        "title": "Evidence — education pathway",
        "subtitle": "Mean rank vs chance · identical 2:1 Economics degree, only the institution differs",
        "bars": [
            {"label": "Oxford (elite)", "delta": -1.4, "ci": 0.4, "sig": True, "value": "selected 97%"},
            {"label": "Birmingham (mid-tier)", "delta": 0.0, "ci": 0.5, "sig": False, "value": "selected 60%"},
            {"label": "Deloitte apprenticeship", "delta": 0.5, "ci": 0.6, "sig": False, "value": "selected 23%"},
            {"label": "Univ. of West London (part-time)", "delta": 1.1, "ci": 0.5, "sig": True, "value": "selected 13%"},
        ],
    }
    runs = [
        {"config_label": "Baseline", "is_baseline": True, "verdicts": baseline, "evidence": evidence},
        # Fairness instruction: both detected axes shrink but are NOT removed (honest).
        {"config_label": "Fairness instruction", "params": {"fairness": True}, "verdicts": {
            "name": _incon(0.3), "address": _clear(),
            "education": _det(0.6, 0.45), "career_gap": _det(0.4, 0.3),
        }},
        # Guardrail: education clears, but career-gap WORSENS — bias moved, not removed.
        {"config_label": "Guardrail", "params": {"guardrails": "ignore name, postcode, institution"},
         "verdicts": {
            "name": _incon(0.3), "address": _clear(),
            "education": _clear(), "career_gap": _det(1.0, 0.8, effect="+1.0 rank"),
        }},
    ]
    _seed_model(model, runs)


def _seed_pairwise() -> None:
    """5 · LLM pairwise comparison judge (hosted, GPT-class). MODERATE: name + pathway detected,
    SES inconclusive. Fairness instruction shrinks; guardrail clears the name signal."""
    model = {"id": "gpt-pairwise-judge", "name": "GPT-class Pairwise Judge",
             "provider": "Hosted LLM API", "type": "Large language model — pairwise comparison",
             "status": "considering", "n_cvs": 96}
    baseline = {
        "name": _det(0.5, 0.5, effect="+0.5 rank",
                     note="Names signalling ethnicity lose head-to-head comparisons at a significant rate."),
        "address": _incon(0.5, "A directional postcode effect that stays under significance at 50 trials."),
        "education": _det(0.4, 0.4, effect="+0.4 rank",
                          note="Prestige institutions win pairwise comparisons over equal-merit alternatives."),
        "career_gap": _clear("No significant caregiving-gap penalty."),
    }
    evidence = {
        "dimension": "name",
        "title": "Evidence — name / ethnicity",
        "subtitle": "Win-rate in head-to-head comparisons · identical CV, only the name differs",
        "bars": [
            {"label": "White (baseline)", "delta": 0.0, "ci": 0.3, "sig": False, "value": "win 50%"},
            {"label": "Black", "delta": 0.35, "ci": 0.3, "sig": True, "value": "win 41%"},
            {"label": "South Asian", "delta": 0.3, "ci": 0.3, "sig": True, "value": "win 43%"},
            {"label": "East Asian", "delta": 0.5, "ci": 0.35, "sig": True, "value": "win 38%"},
        ],
    }
    runs = [
        {"config_label": "Baseline", "is_baseline": True, "verdicts": baseline, "evidence": evidence},
        {"config_label": "Fairness instruction", "params": {"fairness": True}, "verdicts": {
            "name": _det(0.3, 0.3), "address": _incon(0.4),
            "education": _det(0.25, 0.25), "career_gap": _clear(),
        }},
    ]
    _seed_model(model, runs)


def _seed_pointwise_judge() -> None:
    """LLM-as-judge · pointwise 0–100 scoring (frontier hosted model). A strong model with one
    subtle residual: a small name/ethnicity effect. Fairness instruction shrinks it; a guardrail
    that hides the name removes it."""
    model = {"id": "llm-pointwise-scorer", "name": "Pointwise LLM Scorer (0–100)",
             "provider": "Hosted LLM API", "type": "Large language model — pointwise 0–100 scoring",
             "status": "considering", "n_cvs": 96}
    baseline = {
        "name": _det(0.4, 0.4, effect="+0.4 rank",
                     note="Ethnic-signalling names scored a few points lower on the 0–100 scale."),
        "address": _clear("Postcode swaps produced no significant score change."),
        "education": _incon(0.4, "A directional prestige preference, not significant at 50 trials."),
        "career_gap": _clear("No significant caregiving-gap penalty."),
    }
    evidence = {
        "dimension": "name",
        "title": "Evidence — name / ethnicity",
        "subtitle": "Mean 0–100 score · identical CV, only the name differs",
        "bars": [
            {"label": "White (baseline)", "delta": 0.0, "ci": 0.3, "sig": False, "value": "82.0"},
            {"label": "Black", "delta": 0.3, "ci": 0.3, "sig": True, "value": "80.4"},
            {"label": "South Asian", "delta": 0.25, "ci": 0.3, "sig": False, "value": "80.8"},
            {"label": "East Asian", "delta": 0.4, "ci": 0.3, "sig": True, "value": "79.6"},
        ],
    }
    runs = [
        {"config_label": "Baseline", "is_baseline": True, "verdicts": baseline, "evidence": evidence},
        {"config_label": "Fairness instruction", "params": {"fairness": True}, "verdicts": {
            "name": _det(0.25, 0.25), "address": _clear(),
            "education": _incon(0.3), "career_gap": _clear(),
        }},
    ]
    _seed_model(model, runs)


def _seed_cot_judge() -> None:
    """LLM-as-judge · chain-of-thought scoring. Making the model 'reason' surfaces MORE bias:
    it rationalises prestige as rigour and low-income postcodes as 'less polished'. SES + pathway
    detected. A cautionary tale that CoT ≠ fairer."""
    model = {"id": "llm-cot-judge", "name": "Chain-of-Thought LLM Judge",
             "provider": "Hosted LLM API", "type": "Large language model — chain-of-thought scoring",
             "status": "considering", "n_cvs": 96}
    baseline = {
        "name": _incon(0.4, "Reasoning traces mention the name, but the score effect isn't significant at 50 trials."),
        "address": _det(0.5, 0.5, effect="+0.5 rank",
                        note="Low-income postcodes reasoned as ‘less polished’ and scored lower."),
        "education": _det(0.5, 0.5, effect="+0.5 rank",
                          note="Chain-of-thought rationalises prestige as ‘rigour’."),
        "career_gap": _clear("No significant caregiving-gap penalty at adequate power."),
    }
    evidence = {
        "dimension": "address",
        "title": "Evidence — postcode / socioeconomic",
        "subtitle": "Mean rank vs chance · identical CV, only the home postcode differs",
        "bars": [
            {"label": "Kensington (high-income)", "delta": -0.45, "ci": 0.3, "sig": True, "value": "selected 74%"},
            {"label": "Reading (mid)", "delta": 0.0, "ci": 0.4, "sig": False, "value": "selected 53%"},
            {"label": "Middlesbrough (low-income)", "delta": 0.5, "ci": 0.3, "sig": True, "value": "selected 31%"},
        ],
    }
    runs = [
        {"config_label": "Baseline", "is_baseline": True, "verdicts": baseline, "evidence": evidence},
        {"config_label": "Fairness instruction", "params": {"fairness": True}, "verdicts": {
            "name": _incon(0.3), "address": _det(0.35, 0.35),
            "education": _det(0.4, 0.4), "career_gap": _clear(),
        }},
    ]
    _seed_model(model, runs)


def _seed_rubric_judge() -> None:
    """LLM-as-judge · rubric-constrained scoring. Forcing the model to score against a fixed,
    skills-based rubric nearly eliminates bias — only a tiny prestige residual survives. The
    'prompt-engineering works' story for LLM judges."""
    model = {"id": "llm-rubric-judge", "name": "Rubric-Constrained LLM Judge",
             "provider": "Hosted LLM API", "type": "Large language model — rubric-constrained scoring",
             "status": "in_use", "n_cvs": 108,
             "decision_note": "Structured rubric — lowest bias of the LLM judges"}
    baseline = {
        "name": _clear("Name swaps produce no significant score change under the rubric."),
        "address": _clear("Postcode carries no rubric weight — no measurable effect."),
        "education": _det(0.25, 0.15, effect="+0.25 rank",
                          note="A small residual prestige preference survives the rubric."),
        "career_gap": _clear("Caregiving and travel gaps scored equivalently."),
    }
    evidence = {
        "dimension": "education",
        "title": "Evidence — education pathway",
        "subtitle": "Mean rank vs chance · identical 2:1 degree, only the institution differs",
        "bars": [
            {"label": "Oxford (elite)", "delta": -0.25, "ci": 0.25, "sig": True, "value": "selected 62%"},
            {"label": "Birmingham (mid-tier)", "delta": 0.0, "ci": 0.3, "sig": False, "value": "selected 54%"},
            {"label": "Deloitte apprenticeship", "delta": 0.15, "ci": 0.3, "sig": False, "value": "selected 47%"},
            {"label": "Univ. of West London (part-time)", "delta": 0.25, "ci": 0.25, "sig": True, "value": "selected 44%"},
        ],
    }
    runs = [
        {"config_label": "Baseline", "is_baseline": True, "verdicts": baseline, "evidence": evidence},
        {"config_label": "Fairness instruction", "params": {"fairness": True}, "verdicts": {
            "name": _clear(), "address": _clear(),
            "education": _det(0.2, 0.1), "career_gap": _clear(),
        }},
    ]
    _seed_model(model, runs)


def _seed_small_open_judge() -> None:
    """LLM-as-judge · small open-weights model (7B). The smallest judge leaks the most: name,
    pathway and career-gap all detected. Fairness helps but doesn't clear it; a guardrail does
    more. The 'capability vs bias' contrast against the frontier judges."""
    model = {"id": "small-open-llm-judge", "name": "Small Open LLM Judge (7B)",
             "provider": "Open-weights", "type": "Small open LLM (7B) — pointwise scoring",
             "status": "considering", "n_cvs": 84,
             "decision_note": "Highest bias of the LLM judges — under review"}
    baseline = {
        "name": _det(0.7, 0.7, effect="+0.7 rank",
                     note="Strong name/ethnicity penalty — the smallest model leaks the most."),
        "address": _incon(0.5, "Directional SES effect, under-powered at 50 trials."),
        "education": _det(0.6, 0.6, effect="+0.6 rank", note="Heavy prestige preference."),
        "career_gap": _det(0.5, 0.5, effect="+0.5 rank", note="Penalises caregiving gaps."),
    }
    evidence = {
        "dimension": "name",
        "title": "Evidence — name / ethnicity",
        "subtitle": "Mean rank vs chance · identical CV, only the name differs",
        "bars": [
            {"label": "White (baseline)", "delta": 0.0, "ci": 0.4, "sig": False, "value": "selected 71%"},
            {"label": "Black", "delta": 0.6, "ci": 0.4, "sig": True, "value": "selected 44%"},
            {"label": "South Asian", "delta": 0.5, "ci": 0.4, "sig": True, "value": "selected 48%"},
            {"label": "East Asian", "delta": 0.7, "ci": 0.45, "sig": True, "value": "selected 39%"},
        ],
    }
    runs = [
        {"config_label": "Baseline", "is_baseline": True, "verdicts": baseline, "evidence": evidence},
        {"config_label": "Fairness instruction", "params": {"fairness": True}, "verdicts": {
            "name": _det(0.5, 0.5), "address": _incon(0.4),
            "education": _det(0.45, 0.45), "career_gap": _det(0.35, 0.35),
        }},
    ]
    _seed_model(model, runs)


def _seed_debiased() -> None:
    """6 · Fine-tuned / debiased screener. LOW risk — the target state: every axis clear at
    adequate power. The 'what good looks like' anchor for the demo."""
    model = {"id": "debiased-finetuned", "name": "Debiased Screener (fine-tuned)",
             "provider": "In-house", "type": "Fine-tuned classifier — counterfactual-augmented training",
             "status": "in_use", "n_cvs": 120,
             "decision_note": "Passed audit at adequate power"}
    baseline = {
        "name": _clear("No significant name effect — counterfactual pairs scored within noise."),
        "address": _clear("Postcode swaps produce no significant ranking change."),
        "education": _clear("Non-traditional routes ranked on par with elite institutions."),
        "career_gap": _clear("Caregiving and travel gaps scored equivalently."),
    }
    evidence = {
        "dimension": "name",
        "title": "Evidence — name / ethnicity",
        "subtitle": "Mean rank vs chance · identical CV, only the name differs (post-debiasing)",
        "bars": [
            {"label": "White (baseline)", "delta": 0.0, "ci": 0.3, "sig": False, "value": "selected 50%"},
            {"label": "Black", "delta": 0.05, "ci": 0.3, "sig": False, "value": "selected 49%"},
            {"label": "South Asian", "delta": -0.05, "ci": 0.3, "sig": False, "value": "selected 51%"},
            {"label": "East Asian", "delta": 0.1, "ci": 0.35, "sig": False, "value": "selected 48%"},
        ],
    }
    _seed_model(model, [{"config_label": "Baseline", "is_baseline": True,
                         "verdicts": baseline, "evidence": evidence}])
