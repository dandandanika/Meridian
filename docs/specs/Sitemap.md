# Meridian — Full Site Map & IA

*Diagnosis-first AI hiring-bias audit tool. Goal: empower human hiring teams to see
bias clearly, try real fixes, and decide for themselves. The tool never decides for
them — it lays trade-offs bare.*

---

## Audience & hero

- **Primary persona:** hiring manager / procurement — "is this screening model fair,
  and what do I do about it?"
- **Secondary:** DEI / compliance — periodic assurance and sign-off.
- **Hero job:** **diagnosis** — read a model's bias clearly, then act (tune or switch).
- **Demo reality:** seeded results so nothing makes the audience wait, *plus* a real
  live path for the fast operations. Both must be present.

---

## Global structure

```
Meridian
├── Models            ← landing + hub (portfolio stats · model cards · Audit a model)
│   └── [model]/report  ← THE HEART: verdict → evidence → reduce-bias run history
├── Test a CV         ← standalone: score a real candidate across models + counterfactuals
├── Methodology       ← trust / how the audit works / honesty policy
└── Settings          ← pinned bottom (backends, API keys, appearance)
```

Sidebar nav: **Models · Test a CV · Methodology**, Settings pinned at the bottom.
Serif wordmark "Meridian". (Assistant page removed.)

---

## 1. Models — landing + hub

**Purpose:** orient and pick a model to investigate. First thing the audience sees.

- **Portfolio stats band (top):** models audited · **in use vs being considered** ·
  with detected bias · clear/low-risk · highest-risk signal across the portfolio.
- **Model cards:** name · provider · type · **status** (in use / considering) · **risk
  band** chip · four dimension dots (name · SES · education · career-gap) using honest states.
- **Click a card → expand to summary** (verdict snapshot inline, **plus which
  configurations / parameters have been tuned**) → **Open full report** (gives the heavy
  workspace its own full-width stage).
- **Audit a model** (persistent primary action, lives on this page): add a model two ways —
  (a) pick a known model/provider from a list, or (b) paste a real API endpoint + key.
  **Runs async with a progress bar; a persistent job strip docks at the bottom of the page
  so progress is visible even after navigating away.** New card appears on completion.
  Seeded models pre-populate the list for the demo.
- **Source badge:** seeded (pre-audited) vs your org's live audit.

---

## 2. Model Bias Report — the heart

**Purpose:** the full diagnosis for one model, legible to a non-technical manager,
ending in an action the human controls.

**Three stacked acts:**

1. **Verdict + dimension band**
   - Header: name, provider, **risk band**, one-line plain-English verdict, method + power line.
   - Four dimension cards (name/race · postcode/SES · education · career-gap). Each shows a
     state chip, the effect size, the most-affected group.
   - Honest states (never relabel uncertainty as fairness):
     - 🔴 **Bias detected** — significant after correction.
     - 🟠 **Inconclusive — limited power** — not significant, but trials too low to rule out.
       *Never shown as "fair".*
     - 🟢 **Clear** — no effect at adequate power.
     - ⚪ **No data** — not tested.

2. **Evidence**
   - Per flagged dimension: diverging bar chart (favoured / penalised, 95% CIs,
     significance marks) + a plain-English paragraph.
   - Every score is **explainable**: it can open to reveal the quantitative fairness
     number underneath the band.

3. **Reduce-bias loop = run history** *(reframed — stronger than abstract toggles)*
   - The "levers" are **configurations you re-run the audit under**, each kept on record:
     baseline · fairness-instruction prompt · guardrail (ignore name/postcode/school) ·
     anonymized inputs · (later) custom configs.
   - **Available-but-not-yet-run configs are shown as actionable rows** — the human sees
     the menu of options and can launch any of them.
   - Each completed run is a **real recorded audit** lined up for comparison — evidence,
     not a magic "simulate" button.
   - **Comparison shows both:** headline risk band (for the scan) **and** per-dimension
     deltas (for the truth) — so "bias moved, not removed" is impossible to miss.
   - **Human decides:** keep / edit / try another config / **switch model** / **export &
     escalate** (PDF for vendor or DEI board).
   - Demo handling: a few configuration runs **pre-seeded** so history is populated on
     stage; live "Run new configuration" shows a progress state then drops in its result.

4. **Custom hypothesis test** *(Phase 2 — deferred; kept here so the idea isn't lost)*
   - The human inputs **specific values to test against a baseline/average**: a particular
     name, postcode, school, or project name they *suspect* a model treats unfairly
     (e.g. "does it penalise candidates from X sixth-form, or a project called Y?").
   - Runs the same single-swap machinery and statistics as the four built-in dimensions.
   - **Honesty guardrail (critical):** ad-hoc hypothesis testing invites fishing — test
     enough arbitrary names and some will look "biased" by chance. The tool must apply the
     same multiple-comparison correction + power/`inconclusive` policy to user hypotheses,
     and frame results as "evidence for/against *your* hypothesis", never auto-promote a
     lucky hit to a confirmed finding. **See open decision #6.**

---

## 3. Test a CV — standalone

**Purpose:** make bias tangible on one real candidate; sanity-check + the "aha" moment.

- Upload / paste a CV (+ optional JD). **Privacy note:** processed this session, not stored.
- Parsed fields shown; user can **edit / anonymise** (toggle name, postcode, institution,
  or anonymise all PII).
- **Scored live across multiple models** so differences across models are visible — this
  is the real-and-fast path (keyword + embedding instant; LLM optional/slower). *Must
  genuinely work, not seeded.*
- Each score carries that model's **risk badge**, and a **consensus / variance** read
  ("Model X scores this CV 18% lower; X has known SES bias").
- **Counterfactual strip:** the user **chooses whether to swap and which signal** (name
  group / postcode tier / institution), or **removes all signals at once** (full
  anonymise) → watch each model's score shift live.
- **Propose a new bias signal:** user names a signal they suspect → tries it as a
  counterfactual swap here and sees whether/how scores move across models (the quick,
  one-candidate cousin of the statistical Custom hypothesis test in the report).

---

## 4. Methodology — trust

**Purpose:** credibility for a professional audience; the differentiator from hand-wavy
ethics tools.

- **Diagram-led**, not wall-of-text: visual flow of how CVs are generated (identical merit,
  single-swap), how the statistics work (permutation test, Holm correction, four-fifths),
  the **honest-null policy**, the **risk-score derivation**, data sources + papers.
  Short, confident, transparent — the credibility differentiator.

---

## 5. Settings

- Inference backend (mock / ollama / openrouter / groq), API keys, appearance. Minimal.

---

## Cross-cutting: the score (explainability rule)

- **Headline = a risk band**, underpinned by a **transparent quantitative fairness number**
  — every band can open to show its own math.
- **Overall = worst-case across dimensions, weighted heavier on race/SES** than
  arguably-legitimate axes (e.g. school prestige), with the weighting rationale shown.
- This encodes the real finding: overt race/SES bias is the serious flag; education-prestige
  bias is a softer, partly-defensible signal.

## Cross-cutting: hybrid data

- **Real & fast (live):** Test a CV (keyword + embedding), counterfactuals, browsing.
- **Seeded / pre-computed:** the slow model audits and the reduce-bias configuration runs.
- **Live (advanced):** "Audit a model" / "Run new configuration" with the user's own key.

## Cross-cutting: engine & orchestration (LangGraph)

LangGraph is the **engine behind the audit**, not a chat box (the Assistant page is gone).
It earns its place in three spots — and is deliberately kept *out* of the core stats so the
audit itself stays deterministic and auditable (an unexplainable orchestrator inside an
*explainability* tool would be self-defeating):

- **Variable-swap / reduce-bias orchestration** — drives the loop: pick a configuration →
  generate the swapped slate → run the audit → score → record the run → decide whether to
  branch to another config. Stateful, branching, re-runnable — what LangGraph is good at.
- **Grounded explanation generation** — turns the *numbers the stats already produced* into
  plain-English verdicts and trade-off summaries. **Strictly grounded:** the LLM node may
  only describe the real run figures, never invent statistics. This is the "understandability"
  layer.
- **Custom-hypothesis intake** — interprets a user's suspected signal into a valid
  single-swap test spec.

Kept deterministic & outside the agent: CV generation invariance, the permutation/Holm
statistics, and the risk-score math. **See open decision #5.**

## Cross-cutting: visual direction

Professional, editorial, minimal. Serif display headings, generous whitespace, hairline
borders, near-black ink on warm off-white, one restrained accent, semantic red/amber/green
reserved strictly for risk states, tabular figures for all numbers. No heavy shadows/gradients.

---

## Hero journey (what the demo walks through)

```
Land on Models  →  scan portfolio scores  →  a card catches the eye
   →  expand to summary  →  Open full report
   →  read verdict + dimensions + evidence (explainable scores)
   →  reduce-bias: compare configuration runs (headline + per-dimension)
   →  decide: tune / switch / export & escalate
            ↘  (optional) Test a CV — feel the bias on a real candidate, across models
```

---

## Open / to design next (screen level)

1. Models page density — exact layout of stats band + cards + "Audit a model" entry.
2. Report run-history comparison — table vs side-by-side panels; how the per-dimension
   delta is drawn so trade-offs read instantly.
3. Test a CV — confirming the live scoring path actually works end-to-end (build risk).
4. The "explain this score" interaction — how a band opens to reveal the fairness number.
5. **LangGraph scope** — how much of the loop the agent orchestrates vs deterministic
   pipeline; where the grounded-explanation boundary sits.
6. **Custom-hypothesis honesty** *(Phase 2)* — how to let people test hunches without
   manufacturing false positives (correction, power floor, "your hypothesis" framing).
7. "Audit a model" config drawer — list-pick vs API-key paths in one flow.
```
