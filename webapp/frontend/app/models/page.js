"use client";
import { useEffect, useMemo, useState } from "react";
import { createPortal } from "react-dom";
import Link from "next/link";
import { getModels } from "../../lib/api";
import PageHeader from "../../components/PageHeader";
import ModelCard from "../../components/ModelCard";
import AuditDrawer from "../../components/AuditDrawer";
import MultiSelect from "../../components/MultiSelect";
import { RiskLegend } from "../../components/InfoButton";
import { STATUS_LABEL } from "../../components/ui";

const riskKey = (m) => (m.overall?.band || "").split(" ")[0].toLowerCase(); // high|moderate|low
const uniq = (xs) => [...new Set(xs.filter(Boolean))];

const RISK_OPTIONS = [
  { value: "high", label: "High risk" },
  { value: "moderate", label: "Moderate risk" },
  { value: "low", label: "Low risk" },
];

export default function ModelsPage() {
  const [models, setModels] = useState(null);
  const [offline, setOffline] = useState(false);
  const [drawer, setDrawer] = useState(false);
  const [compareMode, setCompareMode] = useState(false);
  const [picked, setPicked] = useState([]);
  const [mounted, setMounted] = useState(false); // portal target only exists client-side
  useEffect(() => setMounted(true), []);
  // Each filter is now a multi-select (array of chosen values); empty = no constraint.
  const [f, setF] = useState({ provider: [], status: [], risk: [], sort: "risk" });

  async function load() {
    const { data, offline } = await getModels();
    setModels(data); setOffline(offline);
  }
  useEffect(() => { load(); }, []);

  // Deep-link from a report's "Switch / compare" → enter compare mode with that model picked.
  useEffect(() => {
    const id = new URLSearchParams(window.location.search).get("compare");
    if (id) { setCompareMode(true); setPicked([id]); }
  }, []);

  const togglePick = (id) =>
    setPicked((p) => (p.includes(id) ? p.filter((x) => x !== id) : [...p, id]));
  const setFilter = (k) => (val) => setF((s) => ({ ...s, [k]: val }));

  const view = useMemo(() => {
    if (!models) return [];
    let xs = models.filter((m) =>
      (!f.provider.length || f.provider.includes(m.provider)) &&
      (!f.status.length || f.status.includes(m.status)) &&
      (!f.risk.length || f.risk.includes(riskKey(m))));
    const fair = (m) => m.overall?.fairness_number ?? 0;
    if (f.sort === "risk") xs = [...xs].sort((a, b) => fair(a) - fair(b));        // most risk first
    else if (f.sort === "safe") xs = [...xs].sort((a, b) => fair(b) - fair(a));   // fairest first
    else if (f.sort === "name") xs = [...xs].sort((a, b) => a.name.localeCompare(b.name));
    return xs;
  }, [models, f]);

  const activeFilters = f.provider.length + f.status.length + f.risk.length;
  const providerOptions = models ? uniq(models.map((m) => m.provider)).map((p) => ({ value: p, label: p })) : [];
  const statusOptions = Object.entries(STATUS_LABEL).map(([k, v]) => ({ value: k, label: v }));

  return (
    <div>
      <PageHeader
        title="Models"
        subtitle="Bias audit of the AI tools in your hiring pipeline."
        actions={
          <>
            <button className="btn" onClick={() => { setCompareMode((c) => !c); setPicked([]); }}>
              {compareMode ? "Cancel compare" : "Compare"}
            </button>
            <button className="btn btn-primary" onClick={() => setDrawer(true)}>Audit a model</button>
          </>
        }
      />

      {offline && <div className="notice" style={{ marginBottom: 18 }}>
        Backend not reachable, showing seeded results.
      </div>}

      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12 }}>
        <h3 className="section-title" style={{ margin: "4px 0 14px" }}>Audited models</h3>
        <RiskLegend align="right" />
      </div>

      {models && (
        <div className="filters">
          <MultiSelect label="Providers" allLabel="All providers"
            options={providerOptions} selected={f.provider} onChange={setFilter("provider")} />
          <MultiSelect label="Status" allLabel="Any status"
            options={statusOptions} selected={f.status} onChange={setFilter("status")} />
          <MultiSelect label="Risk" allLabel="Any risk"
            options={RISK_OPTIONS} selected={f.risk} onChange={setFilter("risk")} />
          {activeFilters > 0 && (
            <button className="filters__clear" onClick={() => setF((s) => ({ ...s, provider: [], status: [], risk: [] }))}>
              Clear filters
            </button>
          )}
          <span className="spacer" />
          <select value={f.sort} onChange={(e) => setFilter("sort")(e.target.value)} aria-label="Sort">
            <option value="risk">Sort: most risk first</option>
            <option value="safe">Sort: fairest first</option>
            <option value="name">Sort: name</option>
          </select>
        </div>
      )}

      {compareMode && (
        <p className="hint" style={{ marginBottom: 10 }}>Select 2 or more models, then compare them side by side.</p>
      )}

      {!models ? (
        <Skeletons />
      ) : view.length === 0 ? (
        <p className="muted" style={{ padding: "8px 0" }}>No models match these filters.</p>
      ) : (
        view.map((m) => (
          <ModelCard key={m.id} model={m}
            selectable={compareMode} checked={picked.includes(m.id)} onCheck={togglePick} />
        ))
      )}

      {/* Portal to <body>: the page content sits inside a transform-animated wrapper
          (.page-transition), which would otherwise trap this position:fixed button and let it
          scroll away. Portaling pins it to the viewport so it stays put while scrolling the list. */}
      {mounted && compareMode && picked.length >= 2 && createPortal(
        <Link href={`/compare?ids=${picked.join(",")}`} className="compare-fab">
          <button className="btn btn-primary">Compare {picked.length} models →</button>
        </Link>,
        document.body
      )}

      {drawer && <AuditDrawer onClose={() => setDrawer(false)} onStarted={load} />}
    </div>
  );
}

function Skeletons() {
  return (
    <div style={{ display: "grid", gap: 10 }}>
      {[0, 1, 2].map((i) => <div key={i} className="skel" style={{ height: 64 }} />)}
    </div>
  );
}
