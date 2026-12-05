# Meridian — User Journey & CX Summary

Companion to [`feature-summary.md`](feature-summary.md). Where that doc lists *what* each page does, this one
describes *who it's for*, the *journey* they take through it, and the *experience* that holds
it together. Grounded in `specs/Sitemap.md`, `design-brief.md`, and `specs/DESIGN_SPEC.md`.

---

## Who it's for

- **Hiring manager / procurement (primary).** The buyer-operator asking "is this screening
  tool fair, and what do I do about it?" They select tools and need to diagnose them.
- **DEI / compliance (secondary).** Periodic assurance and sign-off; they need evidence and
  a defensible method, and something they can export.

Both are assumed **non-technical** and may be **watching the product live**, which sets the
whole CX bar: one clear idea per view, plain language over jargon, and nothing that makes the
audience wait.

## The experience in one line

**Diagnosis-first, not a gatekeeper.** Meridian shows a model's bias clearly, lets the user
try real fixes, and hands the decision back. It lays the trade-offs bare and never hides a
choice behind an automated verdict.

---

## The journey (the diagnostic spine)

Each step pairs the user's intent with what the experience does for them.

1. **Land on Models — orient.** The hub opens on a portfolio: stats band (models audited, in
   use vs considering, with detected bias, clear/low risk) and a list of model cards. If the
   backend is down, a calm inline notice appears and seeded results still render — the page
   never breaks.
2. **Scan & triage.** Risk bands and four per-dimension dots read at a glance. Filter by
   provider / status / risk; sort most-risk-first (or fairest-first). A card catches the eye.
3. **Expand, then commit.** Clicking a card expands an inline summary (verdict snapshot +
   which configs have been tuned); "Open full report" routes to the heavy workspace so it
   gets its own full-width stage.
4. **Read the verdict — Overview tab.** A plain-English verdict in real prose, then the
   dimension band: four cards (name/race, postcode/SES, education, career-gap), each with an
   honest state chip, effect size, and a per-dimension rationale. Uncertainty is labelled, not
   hidden (see "honest states" below).
5. **Interrogate the evidence — Evidence tab.** Diverging bar charts (favoured ← centre →
   penalised) with confidence intervals and significance marks — evidence over adjectives.
   Any score or band can be **opened to reveal the fairness number and its weighting**, with a
   link to Methodology. No magic figures.
6. **Reduce the bias — Reduce bias tab.** Launch configuration runs (Baseline · Fairness
   instruction · Guardrail · Anonymise inputs). Each completed run is a recorded re-audit in
   a run history, compared on **both** the headline band **and** per-dimension deltas — so a
   trade-off ("one dimension better, another worse") is impossible to miss. Not-yet-run
   configs sit there as actionable rows.
7. **Decide — the human's call.** Switch / compare alternatives, set a model as recommended
   with a decision note, export the report (PDF), or escalate. The UI surfaces options; it
   never decides.

**The "aha" branch — Test a CV.** At any point the user can make bias tangible on one real
candidate: paste a CV, score it live across models, then flip a single signal (name / postcode
/ institution) or anonymise all PII and watch each model's score move in real time.

---

## The CX moments that land

- **Flip a signal, watch the divergence.** A keyword matcher stays flat while an embedding
  model shifts — bias becomes something you *see*, not something asserted.
- **Open any score.** The explainability popover turns a risk band into a transparent number
  plus the weighting behind it. Trust is earned by showing the math.
- **"Bias moved, not removed."** Running a mitigation and seeing the headline improve while a
  dimension delta worsens is the honest, memorable beat the run history is built around.
- **It works with the backend off.** Seeded fallback means a demo or a quick browse never
  stalls on infrastructure — only the genuinely-live CV path needs the API.

---

## Principles that shape the feel

1. **Legibility beats density.** One clear idea per view; when in doubt, remove.
2. **Every number is explainable.** Any score/band opens to the quantity beneath it — a
   reusable pattern, not a one-off.
3. **Honesty is visible, never buried.** "Inconclusive — limited power" is a first-class
   state with its own colour; never collapsed into "fair".
4. **Evidence over assertion.** Charts and recorded runs, not adjectives.
5. **The human decides.** Trade-offs are surfaced; choices are never hidden behind a verdict.

---

## The texture — how it feels

**Visual language.** Editorial fintech: a white canvas, hairline grey dividers, serif
(Newsreader) headings over humanist sans (Inter) body, and a single restrained accent
(burgundy) used **only** for interaction. Risk colour appears only as small dots on tags and
bands and in the evidence chart — a near-monochrome, calm, "serious instrument" feel. Flat
depth (thin lines + a faint shaded body fill, no heavy shadows), generous whitespace, soft
6–10px corners.

**A consistent shell.** Left nav (Meridian wordmark · Models · Test a CV · Methodology, with
Settings pinned bottom), page title top-left, primary action top-right, and a thin divider
into content. The Model Report adds tabs (Overview · Evidence · Reduce bias). Same skeleton
everywhere, so the product is predictable to move through.

**Motion.** Subtle and functional only — 120–180ms ease on hover/expand, a spinner for
in-flight actions, and a persistent bottom **job strip** for long audits that survives
navigation and jumps you to the result.

**States are designed, not afterthoughts.** Skeleton loaders for lists; calm, specific,
non-blocking errors; the offline notice with seeded content still usable; live progress text
streamed into the job strip.

**Trust & honesty cues.** Every figure is openable; uncertainty is never shown as green; a
privacy note on Test a CV ("processed this session, not stored"); source badges distinguish
seeded (pre-audited) from your org's live audits.

**Accessibility.** Colour is never the only signal — every risk colour is paired with text or
an icon. Focus rings on all interactive elements, tabular numerals for scannable figures,
keyboard-reachable tooltips, a sidebar that collapses on narrow screens, and tables that
scroll horizontally on small viewports.

---

## Journey at a glance, by persona

- **Hiring manager / procurement:** scan portfolio → diagnose a model → try mitigations or
  feel it on a real CV → switch / tune → decide and record.
- **DEI / compliance:** review the portfolio for assurance → drill into evidence and method →
  export the report for sign-off and escalation.
