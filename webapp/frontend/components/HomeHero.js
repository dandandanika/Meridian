"use client";
import { useState } from "react";
import Link from "next/link";
import { bandClass } from "./ui";
import { InfoButton } from "./InfoButton";

// The home top row: the current best model (headlining its best-performing variation, expandable
// to the rest), an Upload-CV call to action, and a summary of the models currently in use with
// their risk scores. Everything is derived from the live registry, so the "best" surfaces update
// automatically as new configurations are recorded.

const fair = (v) => v?.fairness_number ?? 0;

// The single best model = the highest fairness across each model's BEST variation.
function pickBestModel(models) {
  const scored = models
    .map((m) => ({ m, best: m.best || bestOf(m) }))
    .filter((x) => x.best);
  if (!scored.length) return null;
  return scored.reduce((a, b) => (fair(b.best) > fair(a.best) ? b : a));
}

// Fallback if a card has no precomputed `best` (older/offline shapes): derive from variations.
function bestOf(m) {
  const vars = m.variations || [];
  if (!vars.length) return m.overall ? { config_label: "Baseline", is_baseline: true, ...m.overall } : null;
  return vars.reduce((best, v) =>
    fair(v) > fair(best) || (fair(v) === fair(best) && !v.is_baseline) ? v : best);
}

function ScorePill({ v }) {
  if (!v) return null;
  return (
    <span className={bandClass(v.tone)} style={{ cursor: "default" }}>
      {v.band} · {v.fairness_number}
    </span>
  );
}

// ── current best model ────────────────────────────────────────────────────────
function BestModelPanel({ entry }) {
  const [open, setOpen] = useState(false);
  if (!entry) return null;
  const { m, best } = entry;
  const variations = (m.variations || []).slice().sort((a, b) => fair(b) - fair(a));
  const rest = variations.filter((v) => v.config_label !== best.config_label);
  const bestLabel = best.is_baseline ? "As shipped (baseline)" : `Best with: ${best.config_label}`;

  return (
    <div className="best-panel">
      <div className="best-panel__label">
        Current best model
        <InfoButton title="How is “best” chosen?" align="left" width={288}>
          <p className="hint" style={{ lineHeight: 1.5, margin: 0 }}>
            The model whose strongest configuration reaches the highest fairness number — the
            best performance with the lowest confirmed bias. This updates automatically as new
            mitigation runs are recorded.
          </p>
        </InfoButton>
      </div>

      <Link href={`/models/${m.id}`} className="best-panel__name">{m.name}</Link>
      <div className="best-panel__type">{m.provider} · {m.type}</div>

      <div className="best-panel__headline">
        <div>
          <div className="best-panel__score" style={{ color: `var(--color-text-${best.tone})` }}>
            {best.fairness_number}<span className="best-panel__score-max">/100</span>
          </div>
          <div className="hint">{bestLabel}</div>
        </div>
        <ScorePill v={best} />
      </div>

      {rest.length > 0 && (
        <>
          <button className="best-panel__toggle" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
            {open ? "Hide" : `Show all ${variations.length} configurations`}
          </button>
          <div className={"collapsible" + (open ? " open" : "")}>
            <div className="inner">
              <div className="best-panel__vars">
                {variations.map((v) => (
                  <div key={v.config_label} className={"var-row" + (v.config_label === best.config_label ? " is-best" : "")}>
                    <span className="var-row__name">
                      {v.config_label}{v.is_baseline ? " (baseline)" : ""}
                      {v.config_label === best.config_label && <span className="var-row__tag">best</span>}
                    </span>
                    <ScorePill v={v} />
                  </div>
                ))}
              </div>
            </div>
          </div>
        </>
      )}

      <Link href={`/models/${m.id}`} className="best-panel__link">Open full report →</Link>
    </div>
  );
}

// ── upload-CV call to action ──────────────────────────────────────────────────
function UploadCvCta() {
  return (
    <Link href="/test-cv?upload=1" className="cta-card">
      <div className="cta-card__icon" aria-hidden="true">↥</div>
      <div>
        <div className="cta-card__title">Upload a CV to test</div>
        <div className="hint">Score a real CV across your models and see how it moves when one signal changes. PDF, Word or text.</div>
      </div>
    </Link>
  );
}

// ── in-use models summary ─────────────────────────────────────────────────────
function InUseList({ models }) {
  const inUse = models.filter((m) => m.status === "in_use");
  return (
    <div className="inuse">
      <div className="inuse__head">
        In use now
        <span className="hint">{inUse.length} model{inUse.length === 1 ? "" : "s"}</span>
      </div>
      {inUse.length === 0 ? (
        <p className="hint" style={{ padding: "6px 0" }}>No models marked in use yet.</p>
      ) : (
        inUse.map((m) => {
          const best = m.best || bestOf(m);
          return (
            <Link key={m.id} href={`/models/${m.id}`} className="inuse__row">
              <span className="inuse__name">{m.name}</span>
              <ScorePill v={best || m.overall} />
            </Link>
          );
        })
      )}
    </div>
  );
}

export default function HomeHero({ models }) {
  const bestEntry = pickBestModel(models);
  return (
    <div className="home-hero">
      <BestModelPanel entry={bestEntry} />
      <div className="home-hero__side">
        <UploadCvCta />
        <InUseList models={models} />
      </div>
    </div>
  );
}
