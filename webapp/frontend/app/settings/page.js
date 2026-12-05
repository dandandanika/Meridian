"use client";
import { useEffect, useState } from "react";
import { getModelOptions, getConfig } from "../../lib/api";

import PageHeader from "../../components/PageHeader";

export default function Settings() {
  const [backends, setBackends] = useState(["mock"]);
  const [backend, setBackend] = useState("mock");
  const [cfg, setCfg] = useState(null);

  useEffect(() => {
    getModelOptions().then((o) => {
      setBackends(o.backends || ["mock"]);
      if (o.default_backend) setBackend(o.default_backend);
    }).catch(() => {});
    getConfig().then(setCfg).catch(() => {});
  }, []);

  const connected = cfg?.openrouter_configured;

  return (
    <div style={{ maxWidth: 600 }}>
      <PageHeader title="Settings" subtitle="Inference and appearance." />

      <div className="card" style={{ marginBottom: 14 }}>
        <h3 style={{ fontSize: 15, marginBottom: 12 }}>Inference</h3>

        <div className="notice" style={{ marginBottom: 14,
          borderColor: `var(--color-border-${connected ? "success" : "warning"})`,
          background: `var(--color-background-${connected ? "success" : "warning"})` }}>
          <strong style={{ color: `var(--color-text-${connected ? "success" : "warning"})` }}>
            OpenRouter {connected ? "connected" : "not configured"}
          </strong>
          {" · "}
          {connected
            ? <>Live audits and the LangGraph LLM analysis default to OpenRouter{cfg?.default_explain_model ? <> ({cfg.default_explain_model})</> : null}.</>
            : <>Add <code>OPENROUTER_API_KEY</code> to a <code>.env</code> file at the project root (see <code>.env.example</code>) and restart the backend. Until then everything runs on the offline <strong>mock</strong> backend with the seeded demo data.</>}
        </div>

        <div className="field">
          <label>Default backend <span className="hint">(auto-selected from your configuration)</span></label>
          <select value={backend} onChange={(e) => setBackend(e.target.value)}>
            {backends.map((b) => <option key={b} value={b}>{b}</option>)}
          </select>
        </div>
        <p className="hint">
          The API key is read from the server&apos;s <code>.env</code> (never entered here, never
          logged). <strong>mock</strong> exercises the full flow offline; <strong>openrouter</strong>
          runs real inference for audits and the grounded LLM analysis.
        </p>
      </div>

      <div className="card">
        <h3 style={{ fontSize: 15, marginBottom: 12 }}>Appearance</h3>
        <p className="hint">Meridian follows your system light/dark preference automatically.</p>
      </div>
    </div>
  );
}
