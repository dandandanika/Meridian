"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import { getModels } from "../lib/api";
import PageHeader from "../components/PageHeader";
import ActivityLog from "../components/ActivityLog";
import HomeHero from "../components/HomeHero";
import MonitorPanel from "../components/MonitorPanel";

// Home / Overview — the at-a-glance surface: headline metrics, the current best model + in-use
// summary, and a short recent-activity feed. The full audited-models list, filters, compare and
// audit tools live on /models.
export default function Home() {
  const [models, setModels] = useState(null);
  const [offline, setOffline] = useState(false);

  async function load() {
    const { data, offline } = await getModels();
    setModels(data);
    setOffline(offline);
  }
  useEffect(() => { load(); }, []);

  const stats = computeStats(models);

  return (
    <div>
      <PageHeader
        title="Overview"
        subtitle="A snapshot of bias across the AI tools in your hiring pipeline."
        actions={
          <Link href="/models"><button className="btn btn-primary">View all models →</button></Link>
        }
      />

      {offline && (
        <div className="notice" style={{ marginBottom: 18 }}>
          Backend not reachable — showing seeded results.
        </div>
      )}

      {/* headline metrics — hover any metric to see the models behind it (top 5) */}
      <div className="metric-strip">
        {stats.map((s) => {
          const list = s.models || [];
          const hasPop = list.length > 0;
          return (
            <div className={"metric" + (hasPop ? " metric--pop" : "")} key={s.label}
              tabIndex={hasPop ? 0 : undefined}>
              <span className="metric-value">{s.value}</span>
              <span className="metric-label">{s.label}</span>
              {hasPop && (
                <div className="popover metric-popover" role="dialog" aria-label={`${s.label} — models`}>
                  <h4>{s.label}</h4>
                  <div className="metric-pop-list">
                    {list.slice(0, 5).map((m) => (
                      <Link key={m.id} href={`/models/${m.id}`} className="metric-pop-row">
                        <span className="metric-pop-dot"
                          style={{ background: `var(--color-text-${m.overall?.tone || "neutral"})` }} />
                        <span className="nm">{m.name}</span>
                        {m.overall?.band && (
                          <span className="metric-pop-band"
                            style={{ color: `var(--color-text-${m.overall?.tone || "neutral"})` }}>
                            {m.overall.band}
                          </span>
                        )}
                      </Link>
                    ))}
                  </div>
                  {list.length > 5 && (
                    <div className="metric-pop-more">+{list.length - 5} more</div>
                  )}
                </div>
              )}
            </div>
          );
        })}
      </div>

      {/* current best model · upload CV · in-use models */}
      {!models ? (
        <div className="home-hero">
          <div className="skel" style={{ height: 220 }} />
          <div className="skel" style={{ height: 220 }} />
        </div>
      ) : models.length > 0 ? (
        <HomeHero models={models} />
      ) : (
        <p className="muted" style={{ padding: "8px 0" }}>No models audited yet.</p>
      )}

      {/* continuous monitoring — last cycle over the in-use models (the monitor LangGraph) */}
      <MonitorPanel />

      <div style={{ display: "flex", alignItems: "baseline", justifyContent: "space-between", gap: 12 }}>
        <h3 className="section-title">Recent activity</h3>
        <Link href="/models" className="hint" style={{ color: "var(--color-text-info)" }}>All models →</Link>
      </div>
      <ActivityLog limit={5} />
    </div>
  );
}

function computeStats(models) {
  if (!models) return [{ label: "Models audited", value: "—", models: [] }];
  const detected = (m) => m.dimensions.some((d) => d.state === "detected");
  const fair = (m) => m.overall?.fairness_number ?? 0;
  const byRisk = (a, b) => fair(a) - fair(b);        // most risk first
  const inUse = models.filter((m) => m.status === "in_use");
  const withBias = models.filter(detected).sort(byRisk);
  const clear = models.filter((m) => !detected(m)).sort((a, b) => fair(b) - fair(a)); // fairest first
  return [
    { label: "Models audited", value: models.length, models: [...models].sort(byRisk) },
    { label: "In use", value: inUse.length, models: inUse },
    { label: "With detected bias", value: withBias.length, models: withBias },
    { label: "Clear / low risk", value: clear.length, models: clear },
  ];
}
