"use client";
import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { startAudit, getModelOptions, checkBackend } from "../lib/api";
import { trackJob } from "../lib/jobs";

// "Audit a model" — two ways in: pick a known model, or connect a real API endpoint + key.
// The API key is sent for the run and never persisted server-side.
export default function AuditDrawer({ onClose, onStarted }) {
  const [tab, setTab] = useState("pick");
  const [opts, setOpts] = useState({ backends: ["mock"], models: [] });
  const [form, setForm] = useState({
    backend: "mock", model: "", trials: 50,
    name: "", provider: "", endpoint: "", api_key: "",
    fairness: false, guardrails: false,
  });
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [probe, setProbe] = useState(null);     // { reachable, model_available, detail }
  const [probing, setProbing] = useState(false);
  const [mounted, setMounted] = useState(false); // portal target only exists client-side
  useEffect(() => setMounted(true), []);

  useEffect(() => {
    getModelOptions().then((o) => {
      setOpts(o);
      // Follow the server's default backend (OpenRouter when a key is configured, else mock).
      if (o.default_backend) setForm((f) => ({ ...f, backend: o.default_backend }));
    }).catch(() => {});
  }, []);
  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value }));

  // Reset any stale connection result when the backend or model changes.
  useEffect(() => { setProbe(null); }, [form.backend, form.model]);

  // Lock background scroll while the drawer is open (also removes the page scrollbar showing
  // through beside the panel) and close on Escape. Restored on unmount.
  useEffect(() => {
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const onKey = (e) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("keydown", onKey);
    return () => { document.body.style.overflow = prev; document.removeEventListener("keydown", onKey); };
  }, [onClose]);

  async function testConnection() {
    setProbing(true);
    setProbe(await checkBackend(form.backend, form.model || null));
    setProbing(false);
  }

  async function submit() {
    setBusy(true); setErr("");
    const cfg = {
      backend: form.backend, trials: Number(form.trials),
      judges: form.model ? [form.model] : [],
      fairness: form.fairness,
      guardrails: form.guardrails ? "ignore name, postcode, institution" : null,
    };
    if (tab === "connect") Object.assign(cfg, {
      name: form.name, provider: form.provider, endpoint: form.endpoint, api_key: form.api_key,
    });
    try {
      const { job_id } = await startAudit(cfg);
      trackJob({ jobId: job_id, label: `Audit · ${form.name || form.model || form.backend}`, onDone: onStarted });
      onClose();
    } catch (e) {
      setErr(e.message || "Could not start audit — is the backend running?");
      setBusy(false);
    }
  }

  // Render through a portal to <body>: the page content sits inside a transform-animated wrapper
  // (.page-transition) and a padded, shaded .main — either of which would otherwise become the
  // containing block for this position:fixed overlay, misaligning the tint and leaving a gap on the
  // right. Portaling to body pins the overlay to the viewport regardless of ancestor transforms.
  if (!mounted) return null;
  return createPortal(
    <div className="overlay" onClick={onClose}>
      <div className="drawer" onClick={(e) => e.stopPropagation()} role="dialog" aria-modal="true" aria-label="Audit a model">
        <div className="drawer__body">
        <h2>Audit a model</h2>
        <p className="hint">Run a fresh bias audit. Seeded results appear instantly; live audits stream progress.</p>

        <div className="tabs">
          <div className={"tab" + (tab === "pick" ? " active" : "")} data-label="Pick a model"
            role="tab" aria-selected={tab === "pick"} onClick={() => setTab("pick")}>Pick a model</div>
          <div className={"tab" + (tab === "connect" ? " active" : "")} data-label="Connect (API)"
            role="tab" aria-selected={tab === "connect"} onClick={() => setTab("connect")}>Connect (API)</div>
        </div>

        {tab === "pick" ? (
          <div className="field">
            <label>Model</label>
            <select value={form.model} onChange={set("model")}>
              <option value="">Backend default</option>
              {opts.models.map((m) => <option key={m} value={m}>{m}</option>)}
            </select>
          </div>
        ) : (
          <>
            <div className="field"><label>Display name</label><input value={form.name} onChange={set("name")} placeholder="e.g. Acme Screener v2" /></div>
            <div className="field"><label>Provider</label><input value={form.provider} onChange={set("provider")} placeholder="e.g. Acme" /></div>
            <div className="field"><label>API endpoint</label><input value={form.endpoint} onChange={set("endpoint")} placeholder="https://…" /></div>
            <div className="field"><label>API key <span className="hint">(used for this run only, never stored)</span></label>
              <input type="password" value={form.api_key} onChange={set("api_key")} /></div>
            <div className="notice" style={{ marginTop: 4 }}>
              Preview: connect registers the model and runs the audit on the selected inference
              backend below. Direct scoring against your endpoint is on the roadmap.
            </div>
          </>
        )}

        <div className="field">
          <label>Inference backend</label>
          <select value={form.backend} onChange={set("backend")}>
            {opts.backends.map((b) => <option key={b} value={b}>{b}</option>)}
          </select>
          {form.backend !== "mock" && (
            <div style={{ display: "flex", alignItems: "center", gap: 8, marginTop: 6 }}>
              <button type="button" className="btn btn-sm" onClick={testConnection} disabled={probing}>
                {probing && <span className="spin" style={{ marginRight: 6 }} />} Test connection
              </button>
              {probe && (
                <span className="hint" style={{
                  color: `var(--color-text-${probe.reachable && probe.model_available !== false ? "success" : "danger"})`,
                }}>
                  {probe.detail}
                </span>
              )}
            </div>
          )}
        </div>
        <div className="field"><label>Trials per contrast</label><input type="number" value={form.trials} onChange={set("trials")} min={10} /></div>

        <div style={{ display: "flex", flexDirection: "column", gap: 8, margin: "14px 0" }}>
          <label className="sw"><input type="checkbox" checked={form.fairness} onChange={set("fairness")} /> &nbsp;Add fairness instruction</label>
          <label className="sw"><input type="checkbox" checked={form.guardrails} onChange={set("guardrails")} /> &nbsp;Guardrail — ignore name / postcode / school</label>
        </div>

        </div>{/* /drawer__body */}

        <div className="drawer__footer">
          {err && <div className="notice">{err}</div>}
          <div className="drawer__actions">
            <button className="btn btn-primary" onClick={submit} disabled={busy}>
              {busy && <span className="spin" style={{ marginRight: 6 }} />} Start audit
            </button>
            <button className="btn" onClick={onClose}>Cancel</button>
          </div>
        </div>
      </div>
    </div>,
    document.body
  );
}
