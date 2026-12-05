"use client";
import { useEffect, useState } from "react";
import { reduceBias, checkBackend, getModelOptions } from "../lib/api";
import { trackJob } from "../lib/jobs";

// The model/parameter selection UI for the LangGraph reduce-bias loop. Pick one or more
// configurations to run as a PLAN, choose the model that writes the (grounded, validated)
// explanation, and launch — progress streams in the bottom job strip; new runs drop into the
// history below on completion.
const EXPLAIN_BACKENDS = ["openrouter", "mock", "ollama", "groq"];

export default function ReduceBiasPanel({ modelId, modelName, available, onChanged }) {
  const [picked, setPicked] = useState([]);
  const [backend, setBackend] = useState("mock");
  const [model, setModel] = useState("");
  const [probe, setProbe] = useState(null);
  const [probing, setProbing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  // Default to the server's configured default backend (OpenRouter when a key is present,
  // otherwise the offline mock) and its default analysis model.
  useEffect(() => {
    getModelOptions().then((o) => {
      if (o.default_backend) setBackend(o.default_backend);
      if (o.default_model) setModel(o.default_model);
    }).catch(() => {});
  }, []);

  if (!available?.length) return null;

  const toggle = (label) =>
    setPicked((p) => (p.includes(label) ? p.filter((x) => x !== label) : [...p, label]));

  async function test() {
    setProbing(true);
    setProbe(await checkBackend(backend, model || null));
    setProbing(false);
  }

  async function run() {
    setBusy(true); setErr("");
    try {
      const { job_id, n_configs } = await reduceBias(modelId, {
        configs: picked, explain_backend: backend, explain_model: model || null,
      });
      trackJob({
        jobId: job_id,
        label: `Reduce bias · ${modelName} (${n_configs} config${n_configs > 1 ? "s" : ""})`,
        onDone: (s) => { if (s.status === "done") onChanged?.(); },
      });
      setPicked([]);
    } catch (e) {
      setErr(e.message || "Could not start the reduce-bias plan.");
    }
    setBusy(false);
  }

  return (
    <div className="card">
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", gap: 12, flexWrap: "wrap" }}>
        <h3 style={{ fontSize: 15 }}>Run a reduce-bias plan</h3>
        <span className="hint">each config is audited, scored, explained and recorded</span>
      </div>

      <div className="rb-step">
        <div className="rb-label">1 · Configurations to run</div>
        <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
          {available.map((c) => (
            <label key={c.key} className={"chip-toggle" + (picked.includes(c.label) ? " on" : "")}
              title={c.desc}>
              <input type="checkbox" checked={picked.includes(c.label)}
                onChange={() => toggle(c.label)} style={{ marginRight: 6 }} />
              {c.label}
            </label>
          ))}
        </div>
        {picked.length === 0 && (
          <p className="hint" style={{ margin: "8px 0 0" }}>Pick at least one configuration to enable the run.</p>
        )}
      </div>

      <div className="rb-step">
        <div className="rb-label">2 · Explanation model</div>
        <div className="rb-controls">
          <select value={backend} onChange={(e) => { setBackend(e.target.value); setProbe(null); }}
            style={{ minWidth: 130 }} aria-label="Explanation backend">
            {EXPLAIN_BACKENDS.map((b) => <option key={b} value={b}>{b}</option>)}
          </select>
          {backend !== "mock" && (
            <>
              <input placeholder="model (optional)" value={model}
                onChange={(e) => { setModel(e.target.value); setProbe(null); }} style={{ flex: 1, minWidth: 180 }} />
              <button type="button" className="btn btn-sm" style={{ minWidth: 132 }}
                onClick={test} disabled={probing}>
                {probing && <span className="spin" style={{ marginRight: 6 }} />} Test connection
              </button>
            </>
          )}
        </div>
        {probe && (
          <p className="hint" style={{ marginTop: 8,
            color: `var(--color-text-${probe.reachable && probe.model_available !== false ? "success" : "danger"})` }}>
            {probe.detail}
          </p>
        )}
      </div>

      {err && <div className="notice" style={{ marginTop: 14 }}>{err}</div>}

      <div className="rb-footer">
        <span className="hint">
          {backend === "mock"
            ? "Mock uses the deterministic, grounded-by-construction explanation — no LLM, fully offline."
            : "The LLM writes the prose, but every number it cites is validated against the computed figures; if it invents a statistic, Meridian falls back to the deterministic explanation."}
        </span>
        <button className="btn btn-primary btn-sm" style={{ minWidth: 118 }}
          onClick={run} disabled={busy || picked.length === 0}>
          {busy && <span className="spin" style={{ marginRight: 6 }} />}
          Run plan{picked.length ? ` (${picked.length})` : ""}
        </button>
      </div>
    </div>
  );
}
