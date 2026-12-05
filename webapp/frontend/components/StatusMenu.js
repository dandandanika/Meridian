"use client";
import { useEffect, useRef, useState } from "react";
import { setModelStatus } from "../lib/api";
import { STATUS_LABEL } from "./ui";

// The decision tracker: set how the company is treating this model. Persists via PATCH and
// shows up in the activity log, closing the "diagnose → decide → record" loop.
const ORDER = ["in_use", "considering", "flagged", "approved", "rejected", "retired"];

export default function StatusMenu({ modelId, status, onChanged }) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const wrap = useRef(null);

  useEffect(() => {
    if (!open) return;
    const onDoc = (e) => { if (wrap.current && !wrap.current.contains(e.target)) setOpen(false); };
    const onKey = (e) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", onDoc);
    document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("mousedown", onDoc); document.removeEventListener("keydown", onKey); };
  }, [open]);

  async function choose(s) {
    setOpen(false);
    if (s === status) return;
    setBusy(true);
    try { await setModelStatus(modelId, s); onChanged?.(); }
    catch { /* offline / no backend — leave as-is */ }
    setBusy(false);
  }

  return (
    <span className="menu-wrap" ref={wrap}>
      <button className="btn btn-sm" aria-haspopup="menu" aria-expanded={open}
        disabled={busy} onClick={() => setOpen((o) => !o)}>
        {busy && <span className="spin" style={{ marginRight: 6 }} />}
        Status: {STATUS_LABEL[status] || "Considering"}
      </button>
      {open && (
        <div className="menu" role="menu">
          {ORDER.map((s) => (
            <button key={s} role="menuitemradio" aria-checked={s === status}
              className={s === status ? "active" : ""} onClick={() => choose(s)}>
              {STATUS_LABEL[s]}
            </button>
          ))}
        </div>
      )}
    </span>
  );
}
