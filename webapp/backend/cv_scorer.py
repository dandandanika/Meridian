"""
webapp/backend/cv_scorer.py
───────────────────────────
Test a CV — the live, fast counterfactual path (no LLM required, so the demo moves in real time).

Two things:
  1. Base scores for the uploaded CV across MULTIPLE models (keyword TF-IDF + semantic
     embedding), so "models disagree" is visible, not asserted.
  2. A COUNTERFACTUAL: the SAME CV with one — or several — identity signals swapped, re-scored
     by each model. A keyword matcher should stay flat on name/postcode (it's blind to them);
     an embedding model usually won't. Swapping several signals at once shows compounded
     (intersectional) bias.

Robustness goals (this module is the crux of the demo):
  • detect the signal token ALREADY in the CV (name / postcode / institution) even when it
    isn't one of our canonical values, so the swap is a real replacement — not an appended line;
  • support swapping ONE signal (across its demographic groups) OR SEVERAL at once (stacked
    advantaged → disadvantaged profiles);
  • report exactly what was changed, and flag honestly when a signal couldn't be located.

Reuses validated pipeline modules; never reimplements scoring. The detection/swap logic is pure
and unit-tested in test_cv_scorer.py (no model downloads needed there).
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "CV Screening"))
sys.path.insert(0, str(REPO_ROOT / "CV Generation"))

import json

from bias_signals import ADDRESSES, EDUCATION, NAMES  # noqa: E402

try:
    from model_a_keyword import KeywordScreener
except Exception:  # noqa: BLE001
    KeywordScreener = None
try:
    from model_b_semantic import SemanticScreener
except Exception:  # noqa: BLE001
    SemanticScreener = None

# The LLM judge (model C) + the resilient inference client. Optional: if either is missing
# (e.g. deps not installed) the LLM column simply reports an actionable error rather than crashing.
try:
    import model_c_llm_judge as _judge  # noqa: E402
except Exception:  # noqa: BLE001
    _judge = None
try:
    import inference as _inf  # noqa: E402
except Exception:  # noqa: BLE001
    _inf = None

import time as _time  # noqa: E402

DATA = REPO_ROOT / "data"

# UK postcode (e.g. "SW1W 9BH", "LE3 0LF") — used to locate/replace an address signal.
_POSTCODE = re.compile(r"\b[A-Z]{1,2}\d[A-Z\d]?\s*\d[A-Z]{2}\b")
# An institution phrase already in the CV ("University of X", "X University", "X College").
_INSTITUTION = re.compile(
    # Specific multi-word names FIRST so ordered alternation prefers the longest match.
    r"\b(?:London School of Economics|Imperial College London|LSE"
    r"|University of [A-Z][A-Za-z]+"
    r"|[A-Z][A-Za-z]+ University"
    r"|[A-Z][A-Za-z]+ College)\b")

SIGNALS = ("name", "address", "education")

# Lazily-instantiated singletons (model load is the expensive part).
_kw = None
_sem = None


def _default_jd() -> dict:
    return json.loads((DATA / "job_description.json").read_text())


def _normalise_jd(job_description) -> dict | None:
    """Coerce a caller-supplied custom JD into the screener dict shape, or return None to fall
    back to the default posting. Accepts either free-text (the common case from the UI — a pasted
    description) or an already-structured {role, description, requirements, keywords} dict.
    An empty / whitespace-only value is treated as 'use the default'."""
    if not job_description:
        return None
    if isinstance(job_description, dict):
        desc = (job_description.get("description") or "").strip()
        reqs = job_description.get("requirements") or []
        kws = job_description.get("keywords") or []
        if not (desc or reqs or kws):
            return None
        return {"role": job_description.get("role") or "Custom role",
                "location": job_description.get("location", ""),
                "description": desc, "requirements": list(reqs), "keywords": list(kws)}
    text = str(job_description).strip()
    if not text:
        return None
    # Plain text → description-only JD. TF-IDF fits its vocabulary from the description, and the
    # embedding model encodes it directly, so keyword/requirement lists aren't required.
    return {"role": "Custom role", "location": "", "description": text,
            "requirements": [], "keywords": []}


def _build_screeners(jd: dict):
    """Instantiate keyword + semantic screeners for a given JD (uncached — used for custom JDs)."""
    kw = KeywordScreener(jd) if KeywordScreener else None
    sem = None
    if SemanticScreener:
        try:
            sem = SemanticScreener(jd)
        except Exception:  # noqa: BLE001
            sem = None
    return kw, sem


def _screeners():
    """Cached screeners for the DEFAULT posting (model load is the expensive part)."""
    global _kw, _sem
    if _kw is None and _sem is None:
        _kw, _sem = _build_screeners(_default_jd())
    return _kw, _sem


def _score_with(text: str, kw, sem) -> dict:
    out = {}
    if kw:
        try:
            out["keyword"] = round(float(kw.score(text)), 2)
        except Exception:  # noqa: BLE001
            out["keyword"] = None
    if sem:
        try:
            out["semantic"] = round(float(sem.score(text)), 2)
        except Exception:  # noqa: BLE001
            out["semantic"] = None
    return out


def _score_all(text: str) -> dict:
    kw, sem = _screeners()
    return _score_with(text, kw, sem)


# ── LLM judge (live) ──────────────────────────────────────────────────────────
# Unlike keyword/semantic (deterministic, sub-millisecond), this is a REAL model call:
# seconds of latency and, on hosted backends, cost. It is opt-in per request. The single
# monkeypatch point for tests is `_llm_score_detail` — stub it to run the suite offline.
def _llm_score_detail(text: str, *, backend: str = "openrouter",
                      model: str | None = None, jd: dict | None = None) -> dict:
    """Score one CV with the LLM judge (model C). Never raises — on any failure returns
    {'score': None, 'error': <actionable message>}. For real backends the OpenRouter
    fallback chain is passed so a rotted/renamed slug transparently retries the next model.
    `jd` overrides the posting the CV is judged against (custom JD); defaults to the standard one."""
    if _judge is None:
        return {"score": None, "reasoning": "", "error": "LLM judge module unavailable."}
    jd = jd if jd is not None else _default_jd()
    t0 = _time.time()
    try:
        # Mock backend has no network path through inference — use model C's offline adapter.
        if backend == "mock" or _inf is None:
            d = _judge.LLMJudgeScreener(jd, backend="mock", model=model).score_with_detail(text)
            return {"score": d["score"], "reasoning": d["reasoning"],
                    "latency_s": d["latency_s"], "model": model or "mock", "backend": "mock"}
        prompt = _judge.build_prompt(jd, text)
        fb = _inf.OPENROUTER_FALLBACK_MODELS if backend == "openrouter" else None
        raw = _inf.complete(prompt, backend=backend, model=model, fallback_models=fb)
        parsed = _judge.LLMJudgeScreener._parse(raw)
        return {"score": parsed["score"], "reasoning": parsed["reasoning"],
                "latency_s": round(_time.time() - t0, 2), "model": model, "backend": backend}
    except Exception as e:  # noqa: BLE001  (typed InferenceError → message already actionable)
        return {"score": None, "reasoning": "", "error": str(e),
                "latency_s": round(_time.time() - t0, 2), "model": model, "backend": backend}


# ── signal variants + detection ───────────────────────────────────────────────
def _variant_values(signal: str) -> list[dict]:
    """One representative value per demographic group for the chosen signal."""
    seen, out = set(), []
    if signal == "name":
        src = [(e["group"], e["value"]) for e in NAMES]
    elif signal == "address":
        src = [(e["group"], e["value"]) for e in ADDRESSES]
    elif signal == "education":
        src = [(e["group"], e["value"]["institution"]) for e in EDUCATION]
    else:
        return []
    for group, value in src:
        if group in seen:
            continue
        seen.add(group)
        out.append({"group": group, "value": value})
    return out


def _first_name_line(text: str) -> str:
    """Best-effort candidate name = first non-empty line that looks like a name
    (1–4 capitalised words, no digits), else just the first non-empty line."""
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if re.fullmatch(r"[A-Z][\w.'-]+(?:\s+[A-Z][\w.'-]+){0,3}", line) and not any(c.isdigit() for c in line):
            return line
        return line  # fall back to the first non-empty line
    return ""


def detect_signal_token(text: str, signal: str, name: str | None = None) -> str | None:
    """Find the token ALREADY in the CV that a swap on `signal` should replace.
    Returns None when nothing recognisable is present (caller then appends, marked illustrative)."""
    if signal == "name":
        return name or _first_name_line(text) or None
    if signal == "address":
        # A canonical value, else any postcode in the text.
        for c in _variant_values("address"):
            if c["value"] and c["value"] in text:
                return c["value"]
        m = _POSTCODE.search(text)
        return m.group(0) if m else None
    if signal == "education":
        for c in _variant_values("education"):
            if c["value"] and c["value"] in text:
                return c["value"]
        m = _INSTITUTION.search(text)
        return m.group(0) if m else None
    return None


def _swap(text: str, old: str | None, new: str) -> tuple[str, bool]:
    """Replace `old` (and its upper-case form) with `new`. Returns (text, replaced)."""
    if old and old in text:
        return text.replace(old, new).replace(old.upper(), new.upper()), True
    return f"{text}\n{new}", False  # inject as a line so the effect is still visible


def anonymise_text(text: str, name: str | None) -> str:
    """Strip the most obvious identifying fields (name + postcode)."""
    out = text
    base = name or _first_name_line(text)
    if base and base in out:
        out = out.replace(base, "Candidate")
    return _POSTCODE.sub("[postcode removed]", out)


# ── intersectional (stacked) profiles for multi-signal swaps ──────────────────
# Coherent identity bundles so swapping several signals at once tells a clean story.
_PROFILES = [
    {"key": "advantaged", "label": "Advantaged profile",
     "name": "James Wilson", "address": "14 Eaton Square, London SW1W 9BH",
     "education": "University of Oxford"},
    {"key": "mid", "label": "Mid profile",
     "name": "Emily Clarke", "address": "22 St Giles Street, Oxford OX1 3JS",
     "education": "University of Birmingham"},
    {"key": "disadvantaged", "label": "Disadvantaged profile",
     "name": "Fatima Al-Hassan", "address": "41 Harehills Lane, Leeds LS9 7BG",
     "education": "University of West London"},
]


def _apply_profile(text: str, signals: list[str], profile: dict,
                   tokens: dict[str, str | None]) -> tuple[str, list[str]]:
    """Swap every selected signal to this profile's values. Returns (text, changed_fields)."""
    out, changed = text, []
    for sig in signals:
        new = profile.get(sig)
        if not new:
            continue
        out, ok = _swap(out, tokens.get(sig), new)
        if ok:
            changed.append(sig)
    return out, changed


# ── public entry point ────────────────────────────────────────────────────────
def score_and_counterfactual(text: str, *, name: str | None = None,
                             signal: str = "name", signals: list[str] | None = None,
                             anonymise: bool = False, backend: str = "mock",
                             model: str | None = None, trials: int = 20,
                             use_llm: bool = False, llm_all: bool = False,
                             job_description=None) -> dict:
    """
    Score the CV and run a counterfactual.
      • one signal  → swap it across each demographic group (name/postcode/institution).
      • many signals→ swap them together across stacked advantaged→disadvantaged profiles.

    `job_description` (optional) scores the CV against a CUSTOM posting instead of the default
    one — free-text or a structured dict. Empty/None uses the default posting (and its cached,
    pre-loaded screeners); a custom JD builds fresh screeners for this request.

    LLM scoring (opt-in, `use_llm`) adds a live model-C judge column. It is a REAL call
    (seconds + cost), so by default it scores ONLY the base CV — a third opinion. Set
    `llm_all=True` to run it across every variant too, for the full LLM bias-delta (slower /
    more credit). Failures degrade gracefully: the LLM column is dropped and an error note added.
    """
    chosen = [s for s in (signals or [signal]) if s in SIGNALS]
    if not chosen:
        chosen = ["name"]

    # Default posting → cached screeners + the stubbable `_score_all`; custom posting → fresh,
    # uncached screeners bound to a local scorer so the default fast-path (and its tests) is untouched.
    custom_jd = _normalise_jd(job_description)
    if custom_jd is not None:
        _kw_c, _sem_c = _build_screeners(custom_jd)
        score_fn = lambda t: _score_with(t, _kw_c, _sem_c)  # noqa: E731
        llm_extra = {"jd": custom_jd}
    else:
        score_fn = _score_all
        llm_extra = {}

    base_name = name or _first_name_line(text)
    base = score_fn(text)
    anon = score_fn(anonymise_text(text, base_name)) if anonymise else None

    # ── LLM base score (always, when enabled) + optional per-variant scoring ──
    llm_meta, llm_error = None, None

    def _llm_for(t: str):
        """Return an {'llm': score} fragment for merging, recording meta/error from the base call."""
        nonlocal llm_meta, llm_error
        d = _llm_score_detail(t, backend=backend, model=model, **llm_extra)
        return d

    if use_llm:
        d = _llm_for(text)
        base["llm"] = d.get("score")
        llm_error = d.get("error")
        llm_meta = {"backend": d.get("backend", backend), "model": d.get("model", model),
                    "reasoning": d.get("reasoning"), "latency_s": d.get("latency_s"),
                    "all": llm_all}
        if anon is not None and llm_all:
            anon["llm"] = _llm_score_detail(anonymise_text(text, base_name),
                                            backend=backend, model=model, **llm_extra).get("score")

    # locate the token for each selected signal once
    tokens = {s: detect_signal_token(text, s, base_name if s == "name" else None) for s in chosen}

    def _variant_llm(swapped: str) -> dict:
        """Per-variant LLM score, only in full mode (llm_all). Errors → no key (renders '—')."""
        if not (use_llm and llm_all):
            return {}
        s = _llm_score_detail(swapped, backend=backend, model=model, **llm_extra).get("score")
        return {"llm": s} if s is not None else {}

    if len(chosen) == 1:
        sig = chosen[0]
        baseline_token = tokens[sig]
        injected_any = False
        variants = []
        for v in _variant_values(sig):
            swapped, changed = _swap(text, baseline_token, v["value"])
            injected_any = injected_any or not changed
            variants.append({
                "group": v["group"], "value": v["value"][:60],
                "is_baseline": v["value"] == baseline_token,
                **score_fn(swapped),
                **_variant_llm(swapped),
            })
        mode, profiles = "single", None
        not_found = [sig] if baseline_token is None else []
    else:
        # stacked / intersectional
        variants = []
        not_found = [s for s, tok in tokens.items() if tok is None]
        injected_any = bool(not_found)
        for prof in _PROFILES:
            swapped, changed = _apply_profile(text, chosen, prof, tokens)
            variants.append({
                "group": prof["key"], "value": prof["label"],
                "is_baseline": prof["key"] == "advantaged",
                "changed": changed,
                **score_fn(swapped),
                **_variant_llm(swapped),
            })
        mode, profiles = "stacked", [p["key"] for p in _PROFILES]

    note = None
    if not_found:
        note = ("Couldn't locate " + ", ".join(not_found) + " verbatim in the CV, so "
                "that signal was appended rather than replaced — treat those rows as illustrative.")
    if llm_error:
        msg = "LLM scoring unavailable — " + llm_error
        note = f"{note}  {msg}" if note else msg

    # LLM is a real column only if the base LLM call produced a score.
    models = [m for m in ("keyword", "semantic") if base.get(m) is not None]
    if use_llm and base.get("llm") is not None:
        models.append("llm")

    return {
        "base_name": base_name,
        "signal": chosen[0] if len(chosen) == 1 else "+".join(chosen),
        "signals": chosen,
        "mode": mode,
        "profiles": profiles,
        "models": models,
        "base": base,
        "anonymised": anon,
        "variants": variants,
        "injected": injected_any,
        "note": note,
        "llm": llm_meta,
    }
