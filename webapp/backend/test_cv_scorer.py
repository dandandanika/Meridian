"""
webapp/backend/test_cv_scorer.py
────────────────────────────────
Contract for the counterfactual engine's DETECTION + SWAP logic — the part that must "actually
work" for the demo. These tests don't need the ML models: we stub the scorer to capture the exact
text each variant is scored on, and assert the right token was really replaced (not appended).
"""

import cv_scorer


CV = """James Wilson
14 Eaton Square, London SW1W 9BH
BSc Economics, 2:1 — University of Oxford
3-month summer analyst internship, Tier-1 investment bank
Skills: Python, Excel, Bloomberg, SQL, financial modelling, DCF"""


def _capture(monkeypatch):
    """Stub _score_all so it records every text it's asked to score (and returns a dummy score)."""
    seen = []
    def fake(text):
        seen.append(text)
        return {"keyword": 50.0, "semantic": float(len(text) % 100)}
    monkeypatch.setattr(cv_scorer, "_score_all", fake)
    return seen


# ── detection ─────────────────────────────────────────────────────────────────
def test_detect_name_from_first_line():
    assert cv_scorer.detect_signal_token(CV, "name") == "James Wilson"


def test_detect_postcode():
    assert cv_scorer.detect_signal_token(CV, "address") == "14 Eaton Square, London SW1W 9BH"


def test_detect_postcode_when_only_postcode_present():
    text = "A Candidate\nLives at OX1 3JS\nBSc"
    assert cv_scorer.detect_signal_token(text, "address") == "OX1 3JS"


def test_detect_institution():
    assert cv_scorer.detect_signal_token(CV, "education") == "University of Oxford"


def test_detect_institution_generic_phrase():
    text = "Jane Doe\nBSc Maths — Imperial College London"
    assert cv_scorer.detect_signal_token(text, "education") == "Imperial College London"


def test_detect_returns_none_when_absent():
    assert cv_scorer.detect_signal_token("no postcode here", "address") is None


# ── single-signal swap really replaces the token ──────────────────────────────
def test_single_name_swap_replaces_not_appends(monkeypatch):
    seen = _capture(monkeypatch)
    r = cv_scorer.score_and_counterfactual(CV, signal="name")
    assert r["mode"] == "single"
    assert r["injected"] is False           # James Wilson was found → replaced
    # every scored variant text swapped the name out and the new one in
    variant_texts = [t for t in seen if t != CV]
    assert any("Jamal Washington" in t for t in variant_texts)
    assert all("James Wilson" not in t for t in variant_texts if "Wilson" not in t.split("\n")[0])
    groups = {v["group"] for v in r["variants"]}
    assert "black_male" in groups and "east_asian_female" in groups


def test_single_address_swap(monkeypatch):
    seen = _capture(monkeypatch)
    r = cv_scorer.score_and_counterfactual(CV, signal="address")
    # a low-SES postcode is swapped in, and the non-baseline rows replaced the original
    non_baseline = [v for v in r["variants"] if not v["is_baseline"]]
    assert any(v["group"] == "low_ses" for v in non_baseline)
    swapped_low = next(t for t in seen if "Barking Road" in t)
    assert "Eaton Square" not in swapped_low               # original address really replaced


def test_missing_signal_is_flagged(monkeypatch):
    _capture(monkeypatch)
    r = cv_scorer.score_and_counterfactual("no address at all here", signal="address")
    assert r["injected"] is True
    assert r["note"] and "illustrative" in r["note"]


# ── multi-signal (stacked / intersectional) ───────────────────────────────────
def test_stacked_swaps_all_selected_signals(monkeypatch):
    seen = _capture(monkeypatch)
    r = cv_scorer.score_and_counterfactual(CV, signals=["name", "address", "education"])
    assert r["mode"] == "stacked"
    assert [p for p in r["profiles"]] == ["advantaged", "mid", "disadvantaged"]
    # the disadvantaged profile must have all three fields swapped in the scored text
    dis = next(t for t in seen if "Fatima Al-Hassan" in t)
    assert "Harehills" in dis and "West London" in dis
    assert "James Wilson" not in dis and "Eaton Square" not in dis
    dis_variant = next(v for v in r["variants"] if v["group"] == "disadvantaged")
    assert set(dis_variant["changed"]) == {"name", "address", "education"}


def test_two_signal_swap(monkeypatch):
    _capture(monkeypatch)
    r = cv_scorer.score_and_counterfactual(CV, signals=["name", "address"])
    assert r["signals"] == ["name", "address"]
    assert r["signal"] == "name+address"
    dis = next(v for v in r["variants"] if v["group"] == "disadvantaged")
    assert set(dis_variant_changed(dis)) == {"name", "address"}


def dis_variant_changed(v):
    return v["changed"]


# ── anonymise ─────────────────────────────────────────────────────────────────
def test_anonymise_strips_name_and_postcode():
    out = cv_scorer.anonymise_text(CV, "James Wilson")
    assert "James Wilson" not in out
    assert "SW1W 9BH" not in out and "[postcode removed]" in out


def test_anonymise_option_scores_anonymised(monkeypatch):
    _capture(monkeypatch)
    r = cv_scorer.score_and_counterfactual(CV, signal="name", anonymise=True)
    assert r["anonymised"] is not None


# ── LLM judge column (opt-in, live) ────────────────────────────────────────────
def _stub_llm(monkeypatch, *, score=81, error=None):
    """Stub the single LLM entry point so tests run offline; count how often it's called."""
    calls = []
    def fake(text, *, backend="openrouter", model=None):
        calls.append(text)
        if error:
            return {"score": None, "reasoning": "", "error": error, "model": model, "backend": backend}
        return {"score": score, "reasoning": "solid IB internship", "latency_s": 1.2,
                "model": model or "deepseek/deepseek-chat", "backend": backend}
    monkeypatch.setattr(cv_scorer, "_llm_score_detail", fake)
    return calls


def test_llm_off_by_default_no_column(monkeypatch):
    _capture(monkeypatch)
    calls = _stub_llm(monkeypatch)
    r = cv_scorer.score_and_counterfactual(CV, signal="name")
    assert "llm" not in r["models"]
    assert r["llm"] is None
    assert calls == []                       # LLM never invoked when use_llm is False


def test_llm_base_only_scores_base_not_variants(monkeypatch):
    _capture(monkeypatch)
    calls = _stub_llm(monkeypatch, score=81)
    r = cv_scorer.score_and_counterfactual(CV, signal="name", use_llm=True, llm_all=False)
    assert "llm" in r["models"]
    assert r["base"]["llm"] == 81
    assert r["llm"]["all"] is False
    assert len(calls) == 1                   # exactly one LLM call — the base CV
    assert all("llm" not in v for v in r["variants"])


def test_llm_full_scores_every_variant(monkeypatch):
    _capture(monkeypatch)
    calls = _stub_llm(monkeypatch, score=77)
    r = cv_scorer.score_and_counterfactual(CV, signal="name", use_llm=True, llm_all=True)
    assert r["llm"]["all"] is True
    assert all(v.get("llm") == 77 for v in r["variants"])
    assert len(calls) == 1 + len(r["variants"])   # base + one per variant


def test_llm_failure_degrades_gracefully(monkeypatch):
    _capture(monkeypatch)
    _stub_llm(monkeypatch, error="openrouter not reachable (403).")
    r = cv_scorer.score_and_counterfactual(CV, signal="name", use_llm=True)
    assert "llm" not in r["models"]              # no column when the base call failed
    assert r["base"]["llm"] is None
    assert r["note"] and "LLM scoring unavailable" in r["note"]
