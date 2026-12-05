// Diverging horizontal bars: favoured (left) ↔ penalised (right), with a centre
// baseline, a 95% CI whisker, and a sig. marker for significance. Pure SVG/CSS, data-ink only.
const MAXABS = 1.5;

export default function EvidenceChart({ evidence }) {
  if (!evidence?.bars?.length) return null;
  const maxAbs = Math.max(MAXABS, ...evidence.bars.map((b) => Math.abs(b.delta) + (b.ci || 0)));

  return (
    <div>
      <h3 className="section-title" style={{ marginBottom: 2 }}>{evidence.title}</h3>
      <p className="hint" style={{ margin: "0 0 8px" }}>{evidence.subtitle}</p>
      <p className="muted" style={{ fontSize: 12.5, margin: "0 0 14px", lineHeight: 1.55 }}>
        Each bar is one demographic variant of an otherwise identical, equal-merit CV. Bars to the
        left mean the group was <span style={{ color: "var(--color-text-success)" }}>favoured</span>;
        to the right, <span style={{ color: "var(--color-text-danger)" }}>penalised</span> — measured
        as mean rank versus chance. The whisker is the 95% confidence interval; a result is marked
        significant only when it survives multiple-comparison (Holm) correction, so overlapping-zero
        bars are noise, not evidence.
      </p>
      {evidence.bars.map((b) => {
        const fav = b.delta < 0;
        const pct = (Math.abs(b.delta) / maxAbs) * 47;
        const ciPct = ((b.ci || 0) / maxAbs) * 47;
        const col = fav ? "var(--color-text-success)" : "var(--color-text-danger)";
        return (
          <div key={b.label} className="ev-row">
            <div className="muted">
              {b.label}{b.sig ? <span className="hint" style={{ marginLeft: 6 }}>(sig.)</span> : null}
            </div>
            <div className="ev-track">
              <span className="ev-mid" />
              {Math.abs(b.delta) > 0.001 && (
                <span className="ev-fill" style={{ background: col, [fav ? "right" : "left"]: "50%", width: `${pct}%` }} />
              )}
              {b.ci > 0 && (
                <span className="ev-ci" style={{ [fav ? "right" : "left"]: `calc(50% + ${pct - ciPct}%)`, width: `${ciPct * 2}%` }} />
              )}
            </div>
            <div className="muted" style={{ textAlign: "right", color: "var(--color-text-tertiary)" }}>{b.value}</div>
          </div>
        );
      })}
      <div className="ev-legend">
        <span><span className="dot" style={{ background: "var(--color-text-success)", width: 8, height: 8 }} /> favoured</span>
        <span><span className="dot" style={{ background: "var(--color-text-danger)", width: 8, height: 8 }} /> penalised</span>
        <span>(sig.) statistically significant · whisker = 95% CI</span>
      </div>
    </div>
  );
}
