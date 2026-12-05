"use client";
import { Fragment, useState } from "react";
import { reaudit } from "../lib/api";
import { trackJob } from "../lib/jobs";
import { bandClass } from "./ui";

const SHORT = { name: "Name", address: "SES", education: "Edu", career_gap: "Gap" };
const PARAMS = {
  fairness: { fairness: true },
  guardrail: { guardrails: "ignore name, postcode, institution" },
  anonymise: {},
};

function DeltaCell({ d }) {
  const mark = d.direction === "better" ? "+" : d.direction === "worse" ? "-" : "=";
  return (
    <span className={`delta ${d.direction}`} title={d.label}>
      {SHORT[d.key]} {mark}
    </span>
  );
}

// The reduce-bias loop as a run history: baseline + recorded config runs + not-yet-run
// configs as actionable rows. Headline band AND per-dimension deltas are shown together so
// a trade-off ("bias moved, not removed") is impossible to miss.
export default function RunHistory({ modelId, runs, available, modelName, onChanged }) {
  const [launched, setLaunched] = useState({});

  async function run(cfg) {
    setLaunched((s) => ({ ...s, [cfg.key]: "starting" }));
    try {
      const { job_id } = await reaudit(modelId, { config_label: cfg.label, backend: "mock", ...PARAMS[cfg.key] });
      trackJob({
        jobId: job_id, label: `${modelName} · ${cfg.label}`,
        onDone: (s) => { if (s.status === "done") onChanged?.(); },
      });
      setLaunched((s) => ({ ...s, [cfg.key]: "running" }));
    } catch (e) {
      setLaunched((s) => ({ ...s, [cfg.key]: "error" }));
    }
  }

  return (
    <>
    <p className="muted" style={{ fontSize: 12.5, margin: "4px 0 12px", lineHeight: 1.55 }}>
      Every row is a real audit run. <strong>Overall</strong> is the fairness band and number for
      that configuration; <strong>Change vs baseline</strong> shows, per dimension, whether the
      confirmed bias got better (+), worse (−) or stayed the same (=). Watch for
      &ldquo;bias moved&rdquo;: a mitigation can clear one axis while worsening another, which lowers
      the headline risk without actually removing the harm.
    </p>
    <div className="table-scroll">
    <table className="runs">
      <thead>
        <tr>
          <th style={{ width: "26%" }}>Configuration</th>
          <th>Overall</th>
          <th style={{ width: "42%" }}>Change vs baseline</th>
          <th />
        </tr>
      </thead>
      <tbody>
        {runs.map((r) => {
          const moved = r.dim_deltas?.some((d) => d.direction === "worse")
            && r.dim_deltas?.some((d) => d.direction === "better");
          const prose = r.explanation?.verdict_text;
          return (
            <Fragment key={r.id}>
            <tr className={prose ? "has-prose" : undefined}>
              <td style={{ fontWeight: 500 }}>
                {r.config_label}{r.is_baseline ? " (baseline)" : ""}
                {r.config_label?.startsWith("Monitoring") && r.created_at && (
                  <span className="hint" style={{ marginLeft: 8, fontWeight: 400 }}>
                    {new Date(r.created_at * 1000).toLocaleDateString(undefined,
                      { month: "short", day: "numeric" })}
                  </span>
                )}
              </td>
              <td>
                <span className={bandClass(r.overall.tone)} style={{ cursor: "default" }}>
                  {r.overall.band} · {r.overall.fairness_number}
                </span>
              </td>
              <td>
                {r.is_baseline
                  ? <span className="hint">—</span>
                  : <span style={{ display: "inline-flex", gap: 10, flexWrap: "wrap" }}>
                      {r.dim_deltas.map((d) => <DeltaCell key={d.key} d={d} />)}
                      {moved && <span className="moved-flag">bias moved, not just removed</span>}
                    </span>}
              </td>
              <td />
            </tr>
            {prose && (
              <tr className="run-prose">
                <td colSpan={4} style={{ paddingTop: 0 }}>
                  <span className="hint">{prose}</span>
                </td>
              </tr>
            )}
            </Fragment>
          );
        })}

        {available?.map((cfg) => (
          <tr key={cfg.key} className="avail">
            <td style={{ fontWeight: 500 }}>{cfg.label}</td>
            <td colSpan={2}><span className="hint">{cfg.desc} · not run yet</span></td>
            <td style={{ textAlign: "right" }}>
              <button className="btn btn-sm" style={{ minWidth: 108 }} disabled={!!launched[cfg.key]} onClick={() => run(cfg)}>
                {launched[cfg.key] === "running" ? "Running…"
                  : launched[cfg.key] === "error" ? "Backend down"
                  : launched[cfg.key] ? "Starting…" : "Run"}
              </button>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
    </div>
    </>
  );
}
