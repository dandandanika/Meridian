"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { getMonitorStatus, runMonitorCycle, setMonitorSchedule } from "../lib/api";

// Continuous monitoring — the homepage surface for the monitor LangGraph.
// Shows the LAST cycle's outcome per in-use model (screened → suspected/detected →
// deep re-tested), when it last ran, and the schedule state; fires a cycle on demand.
// Polls while a cycle is running so escalations appear live during a demo.

const STATUS_META = {
  clear: { label: "Clear at screen", tone: "success" },
  suspected: { label: "Suspected · re-tested", tone: "warning" },
  detected: { label: "Detected · re-tested", tone: "danger" },
};

// Cadence presets (mirror the backend's MONITOR_CADENCES). Models rarely change, so weekly
// is the default; peak hiring season steps monitoring up to daily.
const CADENCES = [
  { value: "off", label: "Off — run on demand" },
  { value: "weekly", label: "Weekly" },
  { value: "peak", label: "Daily — peak hiring season" },
];
const CADENCE_HINT = { weekly: "re-checks in-use models weekly",
                       peak: "daily — peak hiring season" };

function timeAgo(ts) {
  if (!ts) return null;
  const s = Math.max(0, Math.floor(Date.now() / 1000 - ts));
  if (s < 45) return "just now";
  const m = Math.floor(s / 60);
  if (m < 1) return `${s}s ago`;
  if (m < 60) return `${m} min ago`;
  const h = Math.floor(m / 60);
  if (h < 24) return `${h}h ago`;
  return `${Math.floor(h / 24)}d ago`;
}

export default function MonitorPanel() {
  const [status, setStatus] = useState(null);
  const [offline, setOffline] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [, forceTick] = useState(0);           // re-render so "last ran" stays fresh
  const timer = useRef(null);

  const load = useCallback(async () => {
    const { data, offline } = await getMonitorStatus();
    setStatus(data);
    setOffline(offline);
    return data;
  }, []);

  // Poll every 2s while a cycle is running, so the screen→escalate progress is visible.
  const poll = useCallback(() => {
    clearInterval(timer.current);
    timer.current = setInterval(async () => {
      const data = await load();
      const st = data?.last_job?.status;
      if (st !== "running" && st !== "queued") { clearInterval(timer.current); setBusy(false); }
    }, 2000);
  }, [load]);

  useEffect(() => {
    load().then((d) => {
      const st = d?.last_job?.status;
      if (st === "running" || st === "queued") { setBusy(true); poll(); }
    });
    return () => clearInterval(timer.current);
  }, [load, poll]);

  // Keep the relative "last ran" label current without refetching.
  useEffect(() => {
    const t = setInterval(() => forceTick((n) => n + 1), 30000);
    return () => clearInterval(t);
  }, []);

  async function runNow() {
    setError(null); setBusy(true);
    try { await runMonitorCycle({}); poll(); }
    catch (e) { setError(e.message); setBusy(false); }
  }

  async function changeCadence(value) {
    setError(null);
    try {
      if (value === "off") await setMonitorSchedule({ enabled: false });
      else await setMonitorSchedule({ enabled: true, cadence: value });
      await load();
    } catch (e) { setError(e.message); }
  }

  const job = status?.last_job;
  const result = job?.result;
  const ran = timeAgo(job?.updated_at || job?.created_at);

  return (
    <section style={{ marginBottom: 26 }}>
      <div className="monitor-head">
        <h3 className="section-title" style={{ margin: 0 }}>Continuous monitoring</h3>
        <span className="monitor-meta">
          <span className={"monitor-dotpulse" + (busy ? " live" : "")} />
          {busy ? "cycle running…" : ran ? <>last ran {ran}</> : "not run yet"}
          <span className="sep">·</span>
          {status?.enabled
            ? (CADENCE_HINT[status.cadence] || `every ${status.interval_minutes} min`)
            : "run on demand"}
          <span className="sep">·</span>
          <select
            aria-label="Monitoring cadence"
            value={status?.enabled ? (CADENCE_HINT[status.cadence] ? status.cadence : "weekly") : "off"}
            onChange={(e) => changeCadence(e.target.value)}
            disabled={offline || !status}
            style={{ font: "inherit", color: "inherit", background: "transparent",
                     border: "1px solid var(--color-border, #ccc)", borderRadius: 6,
                     padding: "1px 4px", cursor: "pointer" }}>
            {CADENCES.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}
          </select>
        </span>
      </div>

      <div className="card" style={{ padding: 16 }}>
        {!status ? (
          <span className="skel" style={{ display: "block", height: 44 }} />
        ) : (
          <>
            <div className="monitor-top">
              {result ? (
                <div className="monitor-stats">
                  <div className="monitor-stat"><div className="v">{result.checked}</div><span className="l">in-use models screened</span></div>
                  <div className="monitor-stat"><div className="v">{result.escalated}</div><span className="l">suspected · deep re-test</span></div>
                  <div className="monitor-stat"><div className="v">{result.confirmed}</div><span className="l">bias confirmed at full power</span></div>
                </div>
              ) : (
                <span className="muted" style={{ fontSize: 13, flex: "1 1 auto" }}>
                  {busy ? (job?.progress || "monitoring cycle running…") : "No monitoring cycle has run yet."}
                </span>
              )}
              <button className="btn" onClick={runNow} disabled={busy || offline} style={{ flexShrink: 0 }}>
                {busy ? "Cycle running…" : "Run cycle now"}
              </button>
            </div>

            {busy && job?.progress && <div className="hint" style={{ marginTop: 10 }}>{job.progress}</div>}
            {error && <div className="notice" style={{ marginTop: 10 }}>{error}</div>}
            {offline && (
              <div className="hint" style={{ marginTop: 10 }}>
                Backend offline — showing a seeded snapshot of the last cycle.
              </div>
            )}

            {result?.models?.length > 0 && (
              <div className="monitor-list">
                {result.models.map((m) => {
                  const meta = STATUS_META[m.status] || STATUS_META.clear;
                  const c = `var(--color-text-${meta.tone})`;
                  return (
                    <div key={m.id} className="monitor-row">
                      <span className="monitor-dot" style={{ background: c }} />
                      <Link href={`/models/${m.id}`} className="nm">{m.id}</Link>
                      <span className="monitor-pill" style={{
                        color: c, background: `var(--color-background-${meta.tone})`,
                        borderColor: `var(--color-border-${meta.tone})`,
                      }}>{meta.label}</span>
                      {m.escalated && (
                        <span className="hint">{m.confirmed ? "confirmed" : "not confirmed at full power"}</span>
                      )}
                      <span className="monitor-fair">fairness {m.fairness}</span>
                      <Link href={`/models/${m.id}#run-history`} className="hint"
                            style={{ color: "var(--color-text-info)", whiteSpace: "nowrap" }}>
                        {m.escalated ? "view re-test →" : "view report →"}
                      </Link>
                    </div>
                  );
                })}
              </div>
            )}
          </>
        )}
      </div>
    </section>
  );
}
