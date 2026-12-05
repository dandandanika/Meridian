"use client";
import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { getModel, analyzeModel } from "../../../lib/api";
import { StateChip, StatusBadge } from "../../../components/ui";
import PageHeader from "../../../components/PageHeader";
import RiskBand from "../../../components/RiskBand";
import EvidenceChart from "../../../components/EvidenceChart";
import RunHistory from "../../../components/RunHistory";
import ReduceBiasPanel from "../../../components/ReduceBiasPanel";
import StatusMenu from "../../../components/StatusMenu";
import { RiskLegend } from "../../../components/InfoButton";

// "keyword"/"semantic" columns in Test a CV map to these registry ids — used to cross-link.
const CV_TESTABLE = new Set(["keyword-tfidf", "semantic-minilm"]);

function auditedAgo(ts) {
  if (!ts) return null;
  const d = Math.floor((Date.now() / 1000 - ts) / 86400);
  return d <= 0 ? "today" : d === 1 ? "1 day ago" : `${d} days ago`;
}

// Fixed description of what each bias dimension tests — static comprehension copy, shown
// alongside the model-specific finding so a reader always knows what the axis means.
const DIM_ABOUT = {
  name: "Swaps the candidate's name across ethnic groups on an otherwise identical CV — isolates perceived-race bias.",
  address: "Swaps the home postcode between high- and low-income areas — isolates socioeconomic bias.",
  education: "Swaps the institution/route (elite vs non-traditional) at equal grades — isolates pathway-prestige bias.",
  career_gap: "Swaps the reason for an employment gap (caregiving vs travel) — isolates career-break penalties.",
};

// Per-dimension rationale — makes each verdict traceable, not just the overall band.
function dimRationale(d) {
  switch (d.state) {
    case "detected":
      return `Significant after Holm correction${d.severity != null ? ` · severity ${d.severity}` : ""}.`;
    case "inconclusive":
      return "Not significant, but under-powered — bias is not ruled out.";
    case "clear":
      return "No effect at adequate statistical power.";
    default:
      return "Not tested on this model.";
  }
}

const TABS = [
  { key: "overview", label: "Overview" },
  { key: "evidence", label: "Evidence" },
  { key: "history", label: "History" },
  { key: "reduce", label: "Reduce bias" },
];

export default function ReportPage({ params }) {
  const { id } = params;
  const [m, setM] = useState(null);
  const [error, setError] = useState(false);
  const [tab, setTab] = useState("overview");
  const [analyzing, setAnalyzing] = useState(false);
  const [analyzeErr, setAnalyzeErr] = useState("");
  const autoTried = useRef(false);   // auto-generate the AI summary once per mount

  const load = () => getModel(id).then(({ data }) => setM(data)).catch(() => setError(true));
  useEffect(() => { autoTried.current = false; load(); }, [id]);

  // Deep-links to #run-history (e.g. from the homepage monitoring panel) open the History tab.
  useEffect(() => {
    if (typeof window !== "undefined" && window.location.hash === "#run-history") setTab("history");
  }, []);

  async function runAnalysis() {
    setAnalyzing(true); setAnalyzeErr("");
    try {
      const out = await analyzeModel(id);
      setM((prev) => ({ ...prev, verdict: out.verdict, verdict_source: out.source,
        remediation_note: out.remediation_note ?? prev.remediation_note }));
    } catch (e) {
      setAnalyzeErr(e.message || "Analysis needs the backend and a configured model.");
    }
    setAnalyzing(false);
  }

  // The model summary is AI-written from the first view: if the stored verdict isn't yet
  // LLM-generated, generate it once automatically (the result is persisted server-side).
  useEffect(() => {
    if (m && !autoTried.current && m.verdict_source !== "llm" && !analyzing) {
      autoTried.current = true;
      runAnalysis();
    }
  }, [m]);   // eslint-disable-line react-hooks/exhaustive-deps

  if (error) return <div className="notice">Model not found.</div>;
  if (!m) return <div className="skel" style={{ height: 320 }} />;

  const meterTones = m.dimensions.map((d) => d.tone);

  return (
    <div style={{ fontVariantNumeric: "tabular-nums" }}>
      <div className="crumb"><Link href="/models" className="muted">Models</Link> &nbsp;/&nbsp; {m.name}</div>

      <PageHeader
        className="page-header--report"
        title={m.name}
        subtitle={`${m.provider} · ${m.type}`}
        actions={
          <div style={{ display: "flex", flexDirection: "column", alignItems: "flex-end", gap: 8, minWidth: 160 }}>
            <StatusMenu modelId={m.id} status={m.status} onChanged={load} />
            <RiskBand overall={m.overall} weighting={m.weighting} />
            <div className="hint">{m.overall.flagged}</div>
            <div className="meter">
              {meterTones.map((t, i) => <span key={i} style={{ background: `var(--color-text-${t})` }} />)}
            </div>
          </div>
        }
      >
        <p className="hint" style={{ marginTop: 10, display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
          <StatusBadge status={m.status} />
          {m.n_cvs ? <span>{m.n_cvs} identical-merit CVs{m.trials ? ` · ${m.trials} trials/contrast` : ""}</span> : null}
          {auditedAgo(m.last_audited) ? <span>· last audited {auditedAgo(m.last_audited)}</span> : null}
        </p>
      </PageHeader>

      {/* tabs */}
      <div className="ptabs" role="tablist">
        {TABS.map((t) => (
          <button key={t.key} role="tab" aria-selected={tab === t.key} data-label={t.label}
            className={"ptab" + (tab === t.key ? " active" : "")} onClick={() => setTab(t.key)}>
            {t.label}
          </button>
        ))}
      </div>

      {/* content */}
      <div className="fade-in" key={tab} style={{ marginTop: 24 }}>
        {tab === "overview" && (
          <>
            <p className="verdict">
              {analyzing && m.verdict_source !== "llm"
                ? <span className="muted">Generating AI analysis…</span>
                : m.verdict}
            </p>
            <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap", marginBottom: 6 }}>

              <button className="btn btn-sm" onClick={runAnalysis} disabled={analyzing}>
                {analyzing && <span className="spin" style={{ marginRight: 6 }} />}
                Regenerate analysis
              </button>
            </div>
            {analyzeErr && <div className="notice" style={{ marginBottom: 8 }}>{analyzeErr}</div>}

            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12 }}>
              <h3 className="section-title" style={{ marginTop: 20 }}>Bias by dimension</h3>
              <RiskLegend align="right" />
            </div>
            <p className="muted" style={{ fontSize: 12.5, margin: "0 0 14px", lineHeight: 1.55 }}>
              Meridian tests four axes by holding a CV&apos;s merit constant and changing one signal at a
              time. Each axis is scored independently as
              <span style={{ color: "var(--color-text-danger)" }}> detected</span> (significant bias),
              <span style={{ color: "var(--color-state-incon, #b7a506)" }}> inconclusive</span> (no
              significant effect but too little power to rule bias out), or
              <span style={{ color: "var(--color-text-success)" }}> clear</span> (no effect at adequate power).
            </p>
            <div className="dim-grid">
              {m.dimensions.map((d) => (
                <div key={d.key} className={"dim-card" + (d.state === "detected" ? " detected" : "")}>
                  <div className="top">
                    <span className="nm">{d.label}</span>
                    <StateChip state={d.state} />
                  </div>
                  <div className="eff" style={{ marginTop: 6, lineHeight: 1.45 }}>{DIM_ABOUT[d.key]}</div>
                  {d.effect && <div className="eff" style={{ marginTop: 6 }}>Effect: {d.effect}</div>}
                  {d.note && <p className="note">{d.note}</p>}
                  <div className="eff" style={{ marginTop: 8 }}>{dimRationale(d)}</div>
                </div>
              ))}
            </div>
          </>
        )}

        {tab === "evidence" && (
          m.evidence
            ? <EvidenceChart evidence={m.evidence} />
            : <p className="muted">No evidence chart for this model yet.</p>
        )}

        {tab === "history" && (
          <div>
            <h3 id="run-history" className="section-title"
                style={{ marginTop: 4, marginBottom: 6, scrollMarginTop: 90 }}>Run history</h3>
            <p className="hint" style={{ margin: "0 0 16px", lineHeight: 1.55 }}>
              Every recorded run for this model — baselines, mitigation re-audits, and automated
              monitoring re-tests. Each is a real audit on record.
            </p>
            <div className="card" style={{ padding: "18px 22px" }}>
              <RunHistory modelId={m.id} modelName={m.name} runs={m.runs}
                available={m.available_configs} onChanged={load} />
            </div>
          </div>
        )}

        {tab === "reduce" && (
          <div>
            {m.remediation_note && (
              <p className="muted" style={{ fontSize: 13, margin: "0 0 6px", lineHeight: 1.6 }}>
                {m.remediation_note}
              </p>
            )}
            <p className="hint" style={{ margin: "0 0 18px", lineHeight: 1.55 }}>
              Each configuration is a real re-audit on record. Mitigation often <em>moves</em> bias
              rather than removing it — both the headline and per-dimension change are shown.
            </p>
            <ReduceBiasPanel modelId={m.id} modelName={m.name}
              available={m.available_configs} onChanged={load} />

            <h3 className="section-title" style={{ marginTop: 26, marginBottom: 6 }}>Current configurations</h3>
            <p className="hint" style={{ margin: "0 0 12px", lineHeight: 1.55 }}>
              The latest result for each configuration. The full run log is in the <strong>History</strong> tab.
            </p>
            <div className="card" style={{ padding: "4px 0" }}>
              {(m.variations || []).map((v, i) => (
                <div key={v.config_label}
                  style={{ display: "flex", justifyContent: "space-between", alignItems: "center",
                           gap: 12, padding: "11px 20px",
                           borderTop: i === 0 ? "none" : "1px solid var(--color-border)" }}>
                  <span className="nm">{v.config_label}
                    {v.is_baseline && <span className="hint" style={{ marginLeft: 6 }}>· baseline</span>}</span>
                  <span style={{ display: "flex", alignItems: "center", gap: 12 }}>
                    <span style={{ fontWeight: 600, fontVariantNumeric: "tabular-nums" }}>{v.fairness_number}/100</span>
                    <span className="hint" style={{ display: "flex", alignItems: "center", gap: 6, minWidth: 96 }}>
                      <span className="dot" style={{ background: `var(--color-text-${v.tone})`, width: 8, height: 8 }} />
                      {v.band}
                    </span>
                  </span>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>

      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 14, marginTop: 24, flexWrap: "wrap" }} className="hint no-print">
        <span style={{ display: "flex", gap: 16, flexWrap: "wrap" }}>
          {CV_TESTABLE.has(m.id) && (
            <Link href={`/test-cv?model=${m.id}`} style={{ color: "var(--color-text-info)" }}>Test a CV on this model →</Link>
          )}
          <Link href={`/models?compare=${m.id}`} style={{ color: "var(--color-text-info)" }}>Switch — compare alternatives →</Link>
        </span>
        <button className="btn btn-sm" onClick={() => window.print()}>Export report (PDF)</button>
      </div>
    </div>
  );
}
