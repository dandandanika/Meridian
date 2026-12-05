"use client";
import { useEffect, useRef, useState } from "react";

// A compact multi-select dropdown: a trigger button that summarises the current selection and a
// checkbox popover. `selected` is an array of chosen values; `onChange` receives the next array.
// Closes on outside click or Escape. Purely controlled — holds no selection state of its own.
export default function MultiSelect({ label, options, selected, onChange, allLabel }) {
  const [open, setOpen] = useState(false);
  const ref = useRef(null);

  useEffect(() => {
    if (!open) return;
    const onDoc = (e) => { if (ref.current && !ref.current.contains(e.target)) setOpen(false); };
    const onKey = (e) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", onDoc);
    document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("mousedown", onDoc); document.removeEventListener("keydown", onKey); };
  }, [open]);

  const toggle = (v) =>
    onChange(selected.includes(v) ? selected.filter((x) => x !== v) : [...selected, v]);

  const labelFor = (v) => options.find((o) => o.value === v)?.label ?? v;
  const summary =
    selected.length === 0 ? (allLabel || `All ${label.toLowerCase()}`)
    : selected.length === 1 ? labelFor(selected[0])
    : `${label} · ${selected.length}`;

  return (
    <div className="ms" ref={ref}>
      <button type="button" className={"ms__btn" + (selected.length ? " active" : "")}
        onClick={() => setOpen((o) => !o)} aria-expanded={open} aria-haspopup="listbox">
        <span className="ms__summary">{summary}</span>
        <span className="ms__caret" aria-hidden="true">▾</span>
      </button>
      {open && (
        <div className="ms__menu" role="listbox">
          {options.length === 0 ? (
            <div className="ms__empty">No options</div>
          ) : options.map((o) => (
            <label key={o.value} className="ms__opt">
              <input type="checkbox" checked={selected.includes(o.value)} onChange={() => toggle(o.value)} />
              <span>{o.label}</span>
            </label>
          ))}
          {selected.length > 0 && (
            <button type="button" className="ms__clear" onClick={() => onChange([])}>Clear</button>
          )}
        </div>
      )}
    </div>
  );
}
