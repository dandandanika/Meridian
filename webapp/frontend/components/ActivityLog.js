"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import { getActivity } from "../lib/api";

const TYPE_LABEL = { audit: "Audit", reaudit: "Re-audit", decision: "Decision", cv_test: "CV",
                     monitor: "Monitor", monitor_escalation: "Monitor ⚠" };

function ago(ts) {
  const s = Math.max(0, Date.now() / 1000 - ts);
  const d = Math.floor(s / 86400);
  if (d >= 1) return d === 1 ? "1 day ago" : `${d} days ago`;
  const h = Math.floor(s / 3600);
  if (h >= 1) return `${h}h ago`;
  const m = Math.floor(s / 60);
  return m >= 1 ? `${m}m ago` : "just now";
}

// The audit trail — recent audits, re-runs, and decisions, so the "ongoing assurance" user
// can see what changed and when. Fed by GET /api/activity.
export default function ActivityLog({ limit = 8 }) {
  const [items, setItems] = useState(null);
  useEffect(() => { getActivity(limit).then(setItems); }, [limit]);

  if (items && items.length === 0)
    return <p className="muted" style={{ fontSize: 13, padding: "4px 0" }}>No recent activity yet.</p>;

  return (
    <div className="card" style={{ padding: "8px 0" }}>
      {!items ? (
        <div style={{ padding: 16 }}><span className="skel" style={{ display: "block", height: 14, width: "60%" }} /></div>
      ) : (
        items.map((a) => (
          <div key={a.id} className="act-row">
            <span className="act-icon" aria-hidden="true">{TYPE_LABEL[a.type]?.[0] || "A"}</span>
            <div style={{ minWidth: 0, flex: 1 }}>
              <div className="act-title">
                {a.model_id ? <Link href={`/models/${a.model_id}`}>{a.title}</Link> : a.title}
              </div>
              {a.detail && <div className="hint act-detail">{a.detail}</div>}
            </div>
            <span className="hint act-time">{ago(a.ts)}</span>
          </div>
        ))
      )}
    </div>
  );
}
