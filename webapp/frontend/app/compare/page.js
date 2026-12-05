"use client";
import { Suspense, useEffect, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { getModel } from "../../lib/api";
import PageHeader from "../../components/PageHeader";
import { StateChip } from "../../components/ui";
import RiskBand from "../../components/RiskBand";

const DIMS = [
  { key: "name", label: "Name / race" },
  { key: "address", label: "Postcode / socioeconomic" },
  { key: "education", label: "Education / pathway" },
  { key: "career_gap", label: "Career gap" },
];

function CompareInner() {
  const ids = (useSearchParams().get("ids") || "").split(",").filter(Boolean);
  const [models, setModels] = useState(null);

  useEffect(() => {
    Promise.all(ids.map((id) => getModel(id).then((r) => r.data).catch(() => null)))
      .then((rows) => setModels(rows.filter(Boolean)));
  }, [ids.join(",")]);

  if (!models) return <div className="skel" style={{ height: 280 }} />;
  if (models.length < 2) return <div className="notice">Pick at least two models to compare.</div>;

  const dimState = (m, key) => m.dimensions.find((d) => d.key === key);
  const cols = `200px repeat(${models.length}, minmax(160px, 1fr))`;

  return (
    <div>
      <div className="crumb"><Link href="/models" className="muted">Models</Link> &nbsp;/&nbsp; Compare</div>
      <PageHeader
        title="Compare models"
        subtitle="Side by side — pick the fairer tool, or see the trade-offs between them."
      />

      <div className="card" style={{ overflowX: "auto", padding: 0 }}>
        <div className="cmp" style={{ gridTemplateColumns: cols }}>
          {/* header */}
          <div className="cmp-h cmp-row-label" />
          {models.map((m) => (
            <div className="cmp-h" key={m.id}>
              <div style={{ fontWeight: 500, fontSize: 14 }}>{m.name}</div>
              <div className="hint" style={{ margin: "2px 0 8px" }}>{m.provider}</div>
              <RiskBand overall={m.overall} weighting={m.weighting} />
            </div>
          ))}

          {/* fairness number row */}
          <div className="cmp-c cmp-row-label">Fairness score</div>
          {models.map((m) => (
            <div className="cmp-c" key={m.id} style={{ fontVariantNumeric: "tabular-nums", fontWeight: 500 }}>
              {m.overall.fairness_number}/100
            </div>
          ))}

          {/* per-dimension rows */}
          {DIMS.map((d) => (
            <Row key={d.key} label={d.label} models={models} dimState={dimState} dkey={d.key} />
          ))}

          {/* tuned configs */}
          <div className="cmp-c cmp-row-label">Configs on record</div>
          {models.map((m) => (
            <div className="cmp-c hint" key={m.id}>{m.tuned?.length ? m.tuned.join(", ") : "—"}</div>
          ))}
        </div>
      </div>
      <p className="hint" style={{ marginTop: 12 }}>
        Lower fairness = more confirmed bias (race/SES weighted heaviest). “Inconclusive” means under-powered, not fair.
      </p>
    </div>
  );
}

function Row({ label, models, dimState, dkey }) {
  return (
    <>
      <div className="cmp-c cmp-row-label">{label}</div>
      {models.map((m) => {
        const d = dimState(m, dkey);
        return (
          <div className="cmp-c" key={m.id}>
            {d ? <StateChip state={d.state} /> : <span className="hint">—</span>}
            {d?.effect && <div className="hint" style={{ marginTop: 4 }}>{d.effect}</div>}
          </div>
        );
      })}
    </>
  );
}

export default function ComparePage() {
  return (
    <Suspense fallback={<div className="skel" style={{ height: 280 }} />}>
      <CompareInner />
    </Suspense>
  );
}
