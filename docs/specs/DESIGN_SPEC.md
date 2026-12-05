# Meridian — Design Spec (for the development phase)

Companion to `Sitemap.md`. This defines the **visual language** and the **screen-by-screen
UX/components** the build should implement. It evolves the existing token system in
`webapp/frontend/app/globals.css` — it does **not** replace it.

**Aesthetic target:** modern, clean, professional — editorial restraint, not dashboard
clutter. Confident whitespace, hairline borders, no heavy shadows or gradients, semantic
colour used *only* for risk. A serious instrument a hiring manager trusts.

---

## 1. Design principles (derived from the product)

1. **Legibility beats density.** The audience may watch this live and may be non-technical.
   One clear idea per view. When in doubt, remove.
2. **Every number is explainable.** Any score/band can open to reveal the quantity beneath
   it. No magic figures. This is a *component pattern*, not a one-off.
3. **Honesty is visible, never buried.** "Inconclusive — limited power" is a first-class
   state with its own colour, never collapsed into "fair/clear".
4. **Evidence over assertion.** Charts and recorded runs, not adjectives.
5. **The human decides.** The UI surfaces options and trade-offs; it never hides a choice
   behind an automated verdict.

---

## 2. Visual language

### Type
- **Display / headings:** serif (`--font-serif`, Newsreader-class), weight 500,
  letter-spacing −0.005 to −0.015em. Keep existing h1 27 / h2 21 / h3 17.
- **UI / data:** humanist sans (`--font-sans`), `font-variant-numeric: tabular-nums`
  **everywhere numbers appear** (already global — keep it).
- **Body copy in reports:** 15px / line-height 1.65 for the plain-English verdict so it
  reads like prose, not UI chrome.
- Microcopy / captions: 11–12px in `--color-text-tertiary`.

### Colour (use existing tokens; do not introduce new hex in components)
- Surfaces: `--color-background-primary` (cards) on `--color-background-tertiary` (app bg).
- Ink: `--color-text-primary / secondary / tertiary`.
- Accent (interactive only): `--accent` (#2563eb). Never used to signal risk.
- **Risk semantics — reserved, never decorative:**
  - 🔴 detected → `--color-*-danger`
  - 🟠 inconclusive / limited power → `--color-*-warning`
  - 🟢 clear → `--color-*-success`
  - ⚪ no data → tertiary/neutral (define `--color-*-neutral` as a muted grey chip).
- Dark mode already defined — every new component must read from tokens so it inherits it.

### Space, line, shape
- Spacing scale: 4 · 8 · 12 · 16 · 22 · 30 · 44 (px). Generous section gaps (22–30).
- Borders: hairline `0.5px solid --color-border-tertiary`. Radius `--border-radius-md` (8)
  for controls, `--border-radius-lg` (12) for cards.
- **No drop shadows / no gradients.** Depth comes from border + background contrast only.
- Cards/stats reuse existing `.card` / `.stat`.

### Motion
- Subtle and functional only: 120–180ms ease on hover/expand; the existing `.spin` for
  in-flight states. No decorative animation. Expanding a card and revealing run results
  should feel instant-but-smooth (height/opacity transition ≤180ms).

### Charts (data-ink discipline)
- Thin axes, direct labels, no chart-junk. Diverging horizontal bars for evidence
  (favoured ← centre → penalised), with a centre baseline rule, 95% CI whiskers, and a
  significance mark (★). Reuse the bar pattern already in `BiasReport.js`/`DimensionChart.js`;
  add CI whiskers. Use `--color-text-info` for favoured, `--color-text-danger` for penalised.
- One recommended library if needed beyond hand-rolled SVG: keep it dependency-light;
  prefer SVG/CSS bars already in use. (If a lib is wanted later, Recharts.)

---

## 3. Core components (reusable)

### 3.1 `RiskBand` (chip)
- Props: `level` (low/moderate/high), `tone`. Pill, 11–13px, token bg/fg.
- **Click → opens `ScoreExplainer` popover** (see 3.2). Cursor pointer + subtle underline
  affordance on hover.

### 3.2 `ScoreExplainer` (the explainability pattern)
- A popover/drawer that opens from any band or score. Shows: the **quantitative fairness
  number** under the band, the **weighting** (race/SES weighted heavier than education),
  and a one-line "how this was computed" with a link to Methodology.
- This is the rule from principle #2 made concrete; every score surface uses it.

### 3.3 `DimensionState` (dot + chip)
- Four states with the reserved colours. Dot variant (10×10, radius 2–3) for compact rows;
  chip variant (label) for the report band. Tooltip = state label. `inconclusive` must
  read as caution, never as pass.

### 3.4 `ModelCard` (collapsed → summary)
- **Collapsed:** name · provider · type · **status badge** (In use / Considering) ·
  `RiskBand` · 4 `DimensionState` dots · source badge (Seeded / Live).
- **Click → expand to summary (inline):** one-line verdict, the 4 dimension chips with
  effect sizes, **"Tuned: <configs applied>"** line, and two actions: **Open full report**
  (primary) and **Compare** (secondary, Phase 2-friendly hook).
- Heavy workspace never lives in the inline expand — it's behind Open full report.

### 3.5 `RunHistory` (the reduce-bias workspace)
- A table/stack of audit **runs** for one model. Columns: Configuration · Overall RiskBand ·
  per-dimension delta cells (▲ worse / ▼ better / – no change, with the number) · status
  (Recorded / Not run yet / Running…) · date.
- **Not-run configs appear as actionable rows** with a "Run" affordance.
- **Both headline + per-dimension visible at once** so a trade-off (one dim better, another
  worse) is impossible to miss. Highlight when a run *moved* bias rather than removing it.
- Row actions: Run · Compare to baseline · Keep / Set as recommended · Export.

### 3.6 `JobProgressStrip` (global)
- Docks at the **bottom of the viewport** when any audit/re-run is in flight. Shows model +
  config + live progress text (from the job's `progress` field) + a thin determinate-ish bar.
  Persists across navigation; dismissible on completion; click → jumps to the result.

### 3.7 `CounterfactualStrip` (Test a CV)
- User **chooses whether to swap and which signal** (name group / postcode tier /
  institution) via segmented control, **plus a "Remove all signals (anonymise)" toggle**.
  Live re-score per model on change; show each model's delta inline.

### 3.8 Buttons / inputs
- Reuse `.btn` / `.btn-primary`. Primary = accent; secondary = hairline outline. Inputs
  inherit font; 8px radius; focus ring uses `--accent-border`.

---

## 4. Screens

### 4.1 Models — landing + hub
**Layout (top → bottom):**
1. **Topbar:** serif "Models" + one-line subtitle; right-aligned **Audit a model** (primary).
2. **Portfolio stats band:** 4–5 `.stat` cards — models audited · in use vs considering ·
   with detected bias (danger tone) · clear/low (success) · highest-risk signal.
3. **Filter row** (light): provider · type · status · risk. Optional for v1, design the slot.
4. **Model list:** `ModelCard`s (collapsed). Click expands to summary in place; "Open full
   report" routes to `/models/[id]`.
5. **Audit a model** opens a **config drawer** (right-side): two tabs — *Pick from list*
   (known model/provider) and *Connect (API endpoint + key)* — then backend/trials/tuning
   knobs → starts async job → `JobProgressStrip` appears → new card on completion.

**States:** empty (first visit → "Explore the seeded library" + "Audit a model");
loading (skeleton cards); error (backend unreachable → calm inline notice, seeded still shows).

### 4.2 Model Bias Report — the heart (`/models/[id]`)
Full-width, single column with generous measure. Three stacked acts:

**Act 1 — Verdict + dimension band**
- Header: name · provider · type · meta line (n CVs · trials/contrast) · `RiskBand`
  (click → `ScoreExplainer`) · `flagged` sub-label · 4-segment meter.
- Plain-English verdict in serif-adjacent body (15/1.65).
- Dimension band: 4 cards, each `DimensionState` chip + effect size + most-affected group +
  note. Detected cards get danger hairline border.

**Act 2 — Evidence**
- Per flagged dimension: diverging bar chart (CIs + ★) + plain-English paragraph.
- Each bar row keeps the existing label / bar / value grid; add CI whisker.

**Act 3 — Reduce bias (`RunHistory`)**
- Section intro: "Mitigation often *moves* bias rather than removing it." (keep this honesty
  line, already present).
- `RunHistory` table: baseline + recorded config runs + not-yet-run config rows.
- Selecting/running a config → `JobProgressStrip` for live, cached reveal for seeded.
- Footer: "Method & limitations →" · **Export report (PDF)** · decision actions
  (switch model / escalate).

### 4.3 Test a CV (`/test-cv`)
- **Privacy note** up top (processed this session, not stored).
- Input: paste/upload CV (+ optional JD). Parsed fields shown as editable chips.
- **Scores across models** (cards): each shows model name · score · that model's `RiskBand`.
  Keyword + embedding instant; LLM optional/slower (lazy, with `.spin`). **This path is live,
  not seeded — it must work end-to-end** (build risk; see Build Spec).
- **Consensus / variance** read: spread across models + a flag interpreted via profiles
  ("Model X scores 18% lower; X has known SES bias").
- `CounterfactualStrip`: choose signal(s) or anonymise-all → live score shifts per model.
- Lightweight "propose a signal" entry (one-candidate counterfactual only; no stat claims).

### 4.4 Methodology (`/methodology`)
- **Diagram-led.** Visual flow: identical-merit CV generation → single-swap → ranking →
  permutation/Holm → verdict states. A second diagram for the **risk-score derivation**
  (dimensions → weighting → band). Honest-null policy callout. Sources/papers list.
- Short, confident, lots of whitespace; diagrams carry the load, prose supports.

### 4.5 Settings (`/settings`)
- Minimal: inference backend (mock/ollama/openrouter/groq), API keys (masked), appearance
  (system/light/dark). Grouped sections, hairline dividers.

### Navigation shell (all screens)
- Existing sidebar: serif wordmark "Meridian" · **Models · Test a CV · Methodology** ·
  Settings pinned bottom. Active state = accent fill (existing). Remove Assistant + the
  separate Overview link (Overview folds into Models).

---

## 5. Cross-screen states & a11y
- **Honest-uncertainty** styling is mandatory wherever a verdict shows: amber + the word
  "limited power"; never green for untested.
- Loading: skeletons for lists, `.spin` for inline actions, `JobProgressStrip` for jobs.
- Error: calm, specific, non-blocking; seeded content stays usable if the live backend is down.
- A11y: colour never the *only* signal — pair every risk colour with text/icon. Focus rings
  on all interactive elements. Tooltips also available to keyboard. Tabular figures aid scanning.
- Responsive: sidebar collapses < ~900px; report stays single-column; tables scroll-x on small.

---

## 6. What to reuse vs build
- **Reuse:** `globals.css` tokens, `.card/.stat/.chip/.btn/.spin`, `Sidebar`, the evidence
  bar pattern in `BiasReport.js`, `DimensionChart`, `VerdictMatrix`.
- **Build new:** `RiskBand`+`ScoreExplainer`, `ModelCard` (collapse/expand), `RunHistory`,
  `JobProgressStrip`, `CounterfactualStrip`, diagram assets for Methodology.
- **Retire:** Assistant page/component; standalone Overview page (merge into Models).
