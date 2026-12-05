"use client";
import { useEffect, useRef, useState } from "react";
import { STATE_LABEL } from "../lib/seed";

// A small info button that opens a popover. Used for the risk legend and inline term definitions
// so the comprehension help is one click away, never cluttering the page.
export function InfoButton({ title, children, label, align = "left", width = 280 }) {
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

  return (
    <span className="pop-wrap" ref={wrap}>
      <button type="button" className="infobtn" aria-expanded={open}
        aria-label={title ? `Info: ${title}` : "More information"} onClick={() => setOpen((o) => !o)}>
        <span aria-hidden="true">i</span>{label ? <span className="infobtn-label">{label}</span> : null}
      </button>
      {open && (
        <div className="popover" role="dialog" aria-label={title || "Information"}
          style={{ width, [align === "right" ? "right" : "left"]: 0 }}>
          {title && <h4>{title}</h4>}
          {children}
        </div>
      )}
    </span>
  );
}

const LEGEND = [
  ["detected", "Statistically significant bias after multiple-comparison correction."],
  ["inconclusive", "No significant effect, but too few trials to rule bias out — not the same as fair."],
  ["clear", "No effect at adequate statistical power."],
  ["no_data", "Not tested on this model."],
];

// The risk-state key — explains the four dots/states wherever they appear.
export function RiskLegend({ label = "What do these mean?", align = "left" }) {
  return (
    <InfoButton title="Risk states" label={label} align={align} width={300}>
      <div style={{ display: "flex", flexDirection: "column", gap: 9 }}>
        {LEGEND.map(([state, desc]) => (
          <div key={state} style={{ display: "flex", gap: 9, alignItems: "flex-start" }}>
            <span className={`dot s-${state}`} style={{ marginTop: 5, flexShrink: 0 }} />
            <div>
              <div style={{ fontSize: 12.5, fontWeight: 500, color: "var(--color-text-primary)" }}>
                {STATE_LABEL[state]}
              </div>
              <div className="hint" style={{ lineHeight: 1.45 }}>{desc}</div>
            </div>
          </div>
        ))}
      </div>
    </InfoButton>
  );
}
