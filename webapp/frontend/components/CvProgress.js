"use client";
import { useEffect, useState } from "react";

// Staged, animated progress for CV scoring. The backend returns one response, so stages
// advance on a timed cadence while the request is in flight, then snap to complete when
// `done` flips true. Purely cosmetic feedback — no fake data.
const STAGES = [
  "Reading the CV",
  "Keyword model scoring",
  "Embedding model scoring",
  "Building counterfactual variants",
  "Comparing across models",
];

export default function CvProgress({ done }) {
  const [i, setI] = useState(0);

  useEffect(() => {
    if (done) { setI(STAGES.length); return; }
    setI(1);
    const t = setInterval(() => setI((n) => Math.min(n + 1, STAGES.length - 1)), 700);
    return () => clearInterval(t);
  }, [done]);

  const pct = done ? 100 : Math.round((i / STAGES.length) * 100) + 6;

  return (
    <div className="cv-progress" style={{ marginTop: 20 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline" }}>
        <strong style={{ fontSize: 14 }}>Scoring this candidate</strong>
        <span className="hint" style={{ fontVariantNumeric: "tabular-nums" }}>{pct}%</span>
      </div>
      <div className="cv-bar"><span style={{ width: `${pct}%` }} /></div>
      {STAGES.map((s, idx) => {
        const state = idx < i || done ? "done" : idx === i ? "active" : "";
        return (
          <div key={s} className={`cv-stage ${state}`}>
            <span className="tick">{state === "done" ? "" : idx + 1}</span>
            {s}
          </div>
        );
      })}
    </div>
  );
}
