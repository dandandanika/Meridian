"use client";
import { useEffect, useState } from "react";
import { subscribe, dismiss } from "../lib/jobs";

// Docks at the bottom of the viewport whenever an audit/re-run is in flight, and stays put
// across navigation. One row per active job.
export default function JobProgressStrip() {
  const [jobs, setJobs] = useState([]);
  useEffect(() => subscribe(setJobs), []);
  if (!jobs.length) return null;

  return (
    <>
      {jobs.map((j, i) => (
        <div key={j.jobId} className="progress-strip" style={{ bottom: i * 46 }}>
          {j.status !== "done" && j.status !== "error" && <span className="spin" />}
          <span style={{ fontWeight: 500, minWidth: 0 }}>{j.label}</span>
          <span className="muted" style={{ whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis", maxWidth: 320 }}>
            {j.progress}
          </span>
          <div className="bar"><span style={{ width: `${j.pct}%` }} /></div>
          {(j.status === "done" || j.status === "error") && (
            <button className="btn btn-sm" onClick={() => dismiss(j.jobId)}>Dismiss</button>
          )}
        </div>
      ))}
    </>
  );
}
