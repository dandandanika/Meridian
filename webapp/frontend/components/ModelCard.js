"use client";
import { useState } from "react";
import Link from "next/link";
import { Dot, StateChip, StatusBadge } from "./ui";
import RiskBand from "./RiskBand";

function auditedAgo(ts) {
  if (!ts) return null;
  const d = Math.floor((Date.now() / 1000 - ts) / 86400);
  return d <= 0 ? "today" : d === 1 ? "1 day ago" : `${d} days ago`;
}

// Collapsed card → click to expand to an inline summary (verdict + dimension chips + tuned
// configs). The heavy report workspace lives behind "Open full report".
export default function ModelCard({ model, selectable = false, checked = false, onCheck }) {
  const [open, setOpen] = useState(false);
  const toggle = () => setOpen((o) => !o);
  return (
    <div className="model-card">
      <div className="head" role="button" tabIndex={0} aria-expanded={open}
        onClick={toggle}
        onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); toggle(); } }}>
        <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
          {selectable && (
            <input type="checkbox" checked={checked} onClick={(e) => e.stopPropagation()}
              onChange={() => onCheck?.(model.id)} aria-label={`Select ${model.name} to compare`}
              style={{ width: 16, height: 16 }} />
          )}
          <div>
          <div className="nm">{model.name}</div>
          <div className="meta">
            {model.provider} · {model.type}
            {auditedAgo(model.last_audited) ? <>&nbsp;· last audited {auditedAgo(model.last_audited)}</> : null}
          </div>
          <div style={{ marginTop: 6 }}>
            <StatusBadge status={model.status} />
          </div>
          </div>
        </div>
        <div className="dots">
          {model.dimensions.map((d) => <Dot key={d.key} state={d.state} />)}
        </div>
        <div onClick={(e) => e.stopPropagation()}>
          <RiskBand overall={model.overall} weighting={model.weighting} />
        </div>
      </div>

      <div className={"collapsible" + (open ? " open" : "")}>
        <div className="inner">
          <div className="summary">
            <div className="dim-grid" style={{ marginBottom: 12 }}>
              {model.dimensions.map((d) => (
                <div key={d.key} className={"dim-card" + (d.state === "detected" ? " detected" : "")}>
                  <div className="top">
                    <span className="nm">{d.label}</span>
                    <StateChip state={d.state} />
                  </div>
                  {d.effect && <div className="eff">{d.effect}</div>}
                </div>
              ))}
            </div>
            {model.tuned?.length > 0 && (
              <p className="hint" style={{ marginBottom: 12 }}>
                Tuned configurations on record: {model.tuned.join(" · ")}
              </p>
            )}
            <Link href={`/models/${model.id}`}><button className="btn btn-primary btn-sm">Open full report →</button></Link>
          </div>
        </div>
      </div>
    </div>
  );
}
