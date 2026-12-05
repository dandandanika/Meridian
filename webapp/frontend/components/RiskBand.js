"use client";
import { useEffect, useRef, useState } from "react";
import { bandClass } from "./ui";

// The explainability pattern: a risk band that opens to reveal the fairness number it was
// derived from, and the weighting used. No score is shown without its math one click away.
const DIM_LABEL = {
  name: "Name / race", address: "Postcode / SES",
  education: "Education", career_gap: "Career gap",
};

export default function RiskBand({ overall, weighting }) {
  const [open, setOpen] = useState(false);
  const wrap = useRef(null);

  useEffect(() => {
    if (!open) return;
    const onDoc = (e) => { if (wrap.current && !wrap.current.contains(e.target)) setOpen(false); };
    const onKey = (e) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", onDoc);
    document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("mousedown", onDoc); document.removeEventListener("keydown", onKey); };
  }, [open]);

  if (!overall?.band) return null;
  return (
    <span className="pop-wrap" ref={wrap}>
      <button type="button" className={bandClass(overall.tone)} aria-expanded={open}
        aria-label={`${overall.band}. Open score breakdown.`} onClick={() => setOpen((o) => !o)}>
        {overall.band}
      </button>
      {open && (
        <div className="popover" role="dialog" aria-label="How this score is derived">
          <h4>How this score is derived</h4>
          <div className="num" style={{ color: `var(--color-text-${overall.tone})` }}>
            {overall.fairness_number}<span style={{ fontSize: 15, color: "var(--color-text-tertiary)" }}>/100</span>
          </div>
          <p className="hint" style={{ margin: "2px 0 8px" }}>
            Fairness number — 100 minus the weighted severity of every <em>confirmed</em> bias.
            Inconclusive axes don&apos;t subtract (we don&apos;t penalise uncertainty) but are flagged separately.
          </p>
          <div className="hint" style={{ display: "flex", gap: 12, margin: "0 0 10px", flexWrap: "wrap" }}>
            <span><span className="dot s-clear" style={{ marginRight: 5 }} />≥ 80 Low</span>
            <span><span className="dot s-inconclusive" style={{ marginRight: 5 }} />60–79 Moderate</span>
            <span><span className="dot s-detected" style={{ marginRight: 5 }} />&lt; 60 High</span>
          </div>
          {weighting && (
            <>
              <div className="hint" style={{ marginBottom: 4 }}>Dimension weighting</div>
              {Object.entries(weighting).map(([k, w]) => (
                <div key={k} className="wt-row"><span>{DIM_LABEL[k] || k}</span><span>×{w}</span></div>
              ))}
              <p className="hint" style={{ marginTop: 8 }}>
                Race and socioeconomic signals are weighted heaviest — the most serious flags.
              </p>
            </>
          )}
        </div>
      )}
    </span>
  );
}
