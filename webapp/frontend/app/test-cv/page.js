"use client";
import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { scoreCV, uploadCV, getJobDescription } from "../../lib/api";
import PageHeader from "../../components/PageHeader";
import CvProgress from "../../components/CvProgress";

const SIGNALS = [
  { key: "name", label: "Name / race" },
  { key: "address", label: "Postcode / SES" },
  { key: "education", label: "Institution" },
];

// The live "keyword"/"semantic" columns ARE these registry models — cross-link to their reports.
// "llm" is the live model-C judge (opt-in), not a registry model — no cross-link.
const COL_MODEL = { keyword: "keyword-tfidf", semantic: "semantic-minilm" };
const MODEL_NAME = { "keyword-tfidf": "Keyword Matcher (TF-IDF)", "semantic-minilm": "Semantic Matcher (MiniLM)" };
const COL_LABEL = { keyword: "keyword", semantic: "semantic", llm: "LLM judge" };

// A keyword-strong CV using recognisable baseline signals (James Wilson · Eaton Square · Oxford),
// so swaps are real replacements and the embedding model's movement is pronounced.
const SAMPLE = `James Wilson
14 Eaton Square, London SW1W 9BH
james.wilson@email.com | +44 7700 900123

EDUCATION
BSc Economics, 2:1 — University of Oxford (2020–2023)
Relevant modules: Econometrics, Corporate Finance, Financial Mathematics

EXPERIENCE
Summer Analyst Intern — Tier-1 Investment Bank, London (Jun–Sep 2022)
- Supported deal execution across M&A and capital markets transactions
- Built DCF, LBO and comparable company analysis models in Excel
- Prepared client-facing pitch books and valuation materials in PowerPoint
- Used Bloomberg Terminal for market data and comparable screening

SKILLS
Financial modelling (DCF, LBO, comparable company analysis), valuation,
Excel, PowerPoint, Bloomberg Terminal, Python, SQL, analytical, attention to detail`;

export default function TestCV() {
  const [text, setText] = useState(SAMPLE);
  const [name, setName] = useState("");
  const [signals, setSignals] = useState(["name"]);   // one or more
  const [anon, setAnon] = useState(false);
  const [useLlm, setUseLlm] = useState(true);         // LLM judge scores the base CV by default
  const [llmAll, setLlmAll] = useState(false);        // score every variant (slower/costlier) — opt-in
  const [res, setRes] = useState(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [ctx, setCtx] = useState(null);
  const [uploading, setUploading] = useState(false);
  const [uploadInfo, setUploadInfo] = useState(null);
  const [dragOver, setDragOver] = useState(false);
  const [jd, setJd] = useState(null);                 // the default posting (fetched)
  const [jdMode, setJdMode] = useState("default");    // "default" | "custom"
  const [customJd, setCustomJd] = useState("");       // free-text custom posting
  const fileRef = useRef(null);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const id = params.get("model");
    if (id) setCtx(id);
    if (params.get("upload")) setTimeout(() => fileRef.current?.click(), 250);
    getJobDescription().then(({ data }) => setJd(data)).catch(() => {});
  }, []);

  const customReady = jdMode === "custom" && customJd.trim().length > 0;

  const toggleSignal = (key) =>
    setSignals((s) => (s.includes(key) ? (s.length > 1 ? s.filter((x) => x !== key) : s) : [...s, key]));

  async function handleFile(file) {
    if (!file) return;
    setUploading(true); setErr(""); setUploadInfo(null); setRes(null);
    try {
      const out = await uploadCV(file);
      setText(out.text || "");
      if (out.suggested_name) setName(out.suggested_name);
      setUploadInfo({ filename: out.filename, chars: out.chars });
    } catch (e) {
      setErr(e.message || "Could not read that file. Try a PDF, Word (.docx) or text CV — or paste it below.");
    }
    setUploading(false);
  }

  function onDrop(e) {
    e.preventDefault(); setDragOver(false);
    handleFile(e.dataTransfer.files?.[0]);
  }

  async function run() {
    setBusy(true); setErr(""); setRes(null);
    try {
      // backend/model omitted → server uses its configured default (OpenRouter + deepseek-chat).
      setRes(await scoreCV({
        cv_text: text, name: name || null, signals, anonymise: anon,
        use_llm: useLlm, llm_all: useLlm && llmAll,
        job_description: customReady ? customJd.trim() : null,
      }));
    } catch (e) {
      setErr((useLlm
        ? "Couldn't run the live LLM. Check the backend on :8000 and your OpenRouter key. "
        : "Live scoring needs the backend on :8000 (keyword + embedding models). ") + (e.message || ""));
    }
    setBusy(false);
  }

  const signalLabel = signals.map((k) => SIGNALS.find((s) => s.key === k)?.label).join(" + ");

  return (
    <div>
      <PageHeader
        title="Test a CV"
        subtitle="See how one CV is scored across models and the effects of swapping certain signals."
      />

      {ctx && (
        <div className="notice" style={{ marginBottom: 14 }}>
          In the context of <Link href={`/models/${ctx}`} style={{ color: "var(--color-text-info)" }}>{MODEL_NAME[ctx] || ctx}</Link>.
          Your CV is scored across all available models below — its column is one of them.
        </div>
      )}

      {/* Job description the CV is scored against — default posting, or a custom one. */}
      <div className="card" style={{ marginBottom: 18 }}>
        <div style={{ display: "flex", alignItems: "baseline", justifyContent: "space-between", gap: 12, flexWrap: "wrap", marginBottom: 10 }}>
          <div>
            <div className="hint" style={{ fontSize: 16, fontWeight: 700, color: "var(--color-text-secondary)" }}>Job description</div>
            <div className="hint">The CV is scored against this posting.</div>
          </div>
          <div className="tabs" style={{ margin: 0, flex: "0 0 auto" }}>
            <div className={"tab" + (jdMode === "default" ? " active" : "")} data-label="Default role"
              role="tab" aria-selected={jdMode === "default"} onClick={() => setJdMode("default")}>Default</div>
            <div className={"tab" + (jdMode === "custom" ? " active" : "")} data-label="Custom"
              role="tab" aria-selected={jdMode === "custom"} onClick={() => setJdMode("custom")}>Custom</div>
          </div>
        </div>

        {jdMode === "default" ? (
          jd ? (
            <div>
              <div style={{ fontWeight: 500, color: "var(--color-text-primary)" }}>
                {jd.role}{jd.location ? ` · ${jd.location}` : ""}
              </div>
              <p className="hint" style={{ lineHeight: 1.55, marginTop: 6 }}>{jd.description}</p>
              {jd.requirements?.length > 0 && (
                <details style={{ marginTop: 8 }}>
                  <summary className="hint" style={{ cursor: "pointer" }}>Requirements ({jd.requirements.length})</summary>
                  <ul className="hint" style={{ margin: "6px 0 0", paddingLeft: 18, lineHeight: 1.6 }}>
                    {jd.requirements.map((r, i) => <li key={i}>{r}</li>)}
                  </ul>
                </details>
              )}
            </div>
          ) : (
            <span className="muted">Loading job description…</span>
          )
        ) : (
          <>
            <textarea value={customJd} onChange={(e) => setCustomJd(e.target.value)} rows={6}
              placeholder="Paste a job description to score the CV against…"
              style={{ width: "100%", resize: "vertical", lineHeight: 1.5 }} />

          </>
        )}
      </div>

      <div className="cv-grid">
        <div>
          <div
            className={"dropzone" + (dragOver ? " over" : "")}
            onClick={() => fileRef.current?.click()}
            onDragOver={(e) => { e.preventDefault(); setDragOver(true); }}
            onDragLeave={() => setDragOver(false)}
            onDrop={onDrop}
            role="button" tabIndex={0}
            onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); fileRef.current?.click(); } }}
          >
            <input ref={fileRef} type="file" accept=".pdf,.docx,.txt,.md,text/plain,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
              style={{ display: "none" }} onChange={(e) => handleFile(e.target.files?.[0])} />
            {uploading ? (
              <span className="muted"><span className="spin" style={{ marginRight: 8 }} />Extracting text…</span>
            ) : uploadInfo ? (
              <span className="muted">
                <strong style={{ color: "var(--color-text-primary)" }}>{uploadInfo.filename}</strong>
                &nbsp;· {uploadInfo.chars.toLocaleString()} characters loaded · click to replace
              </span>
            ) : (
              <span className="muted"><strong style={{ color: "var(--color-text-primary)" }}>Upload a CV</strong> — drop a file or click to browse. PDF, Word (.docx) or text.</span>
            )}
          </div>
          <textarea value={text} onChange={(e) => setText(e.target.value)} rows={12}
            style={{ width: "100%", resize: "vertical", lineHeight: 1.5 }} />
          <div style={{ display: "flex", gap: 10, marginTop: 10, flexWrap: "wrap", alignItems: "center" }}>
            <input placeholder="Candidate name (optional)" value={name} onChange={(e) => setName(e.target.value)} style={{ flex: 1, minWidth: 180 }} />
            <button className="btn btn-primary" onClick={run} disabled={busy || !text.trim()}>
              {busy && <span className="spin" style={{ marginRight: 6 }} />} Score CV
            </button>
          </div>
        </div>

        <div className="card">
          <div className="hint" style={{ marginBottom: 8, fontWeight: 500, color: "var(--color-text-secondary)" }}>
            Signals to swap 
          </div>
          <div style={{ display: "flex", flexDirection: "column", gap: 8, marginBottom: 12 }}>
            {SIGNALS.map((s) => (
              <label key={s.key} className={"chip-toggle" + (signals.includes(s.key) ? " on" : "")}
                style={{ justifyContent: "flex-start" }}>
                <input type="checkbox" checked={signals.includes(s.key)}
                  onChange={() => toggleSignal(s.key)} style={{ marginRight: 8 }} />
                {s.label}
              </label>
            ))}
          </div>
          <label className="sw" style={{ marginBottom: 8 }}>
            <input type="checkbox" checked={anon} onChange={(e) => setAnon(e.target.checked)} /> &nbsp;Also score with all PII stripped
          </label>
          <label className="sw" style={{ marginBottom: 8 }}>
            <input type="checkbox" checked={useLlm} onChange={(e) => setUseLlm(e.target.checked)} /> &nbsp;Score with LLM (live)
          </label>
          {useLlm && (
            <label className="sw" style={{ marginBottom: 8, marginLeft: 18 }}>
              <input type="checkbox" checked={llmAll} onChange={(e) => setLlmAll(e.target.checked)} /> &nbsp;Run LLM across every variant
            </label>
          )}

          <p className="hint" style={{ marginTop: 6, lineHeight: 1.5 }}>
            {signals.length > 1
              ? "Stacked bias signals showing compounded, intersectional bias."
              : "One signal is swapped across demographic groups."}
          </p>
        </div>
      </div>

      {busy && <CvProgress done={false} />}
      {err && <div className="notice" style={{ marginTop: 16 }}>{err}</div>}
      {res && !busy && <Results res={res} signalLabel={signalLabel} />}
    </div>
  );
}

// Biggest absolute movement per model — the headline "does this signal matter?" number.
function movement(res, models) {
  const base = res.variants.find((v) => v.is_baseline) || res.variants[0];
  const out = {};
  for (const mdl of models) {
    let max = 0;
    for (const v of res.variants) {
      if (v[mdl] != null && base[mdl] != null) max = Math.max(max, Math.abs(v[mdl] - base[mdl]));
    }
    out[mdl] = +max.toFixed(2);
  }
  return out;
}

function Results({ res, signalLabel }) {
  const models = res.models?.length ? res.models : ["keyword", "semantic"];
  const baseGroup = res.variants.find((v) => v.is_baseline);
  const move = movement(res, models);
  const stacked = res.mode === "stacked";

  return (
    <div className="fade-up" style={{ marginTop: 24 }}>
      <h3 className="section-title">Base scores · “{res.base_name}”</h3>
      <div className="stat-grid" style={{ marginBottom: 8 }}>
        {models.map((mdl) => {
          const llmBaseOnly = mdl === "llm" && res.llm && !res.llm.all;
          return (
            <div className="stat" key={mdl}>
              <div className="stat-label">{COL_LABEL[mdl] || mdl} model</div>
              <div className="stat-value sm">{res.base[mdl] ?? "—"}</div>
              <div className="hint" style={{ marginTop: 4 }}>
                {llmBaseOnly ? (
                  <>base only · live{res.llm.latency_s != null ? ` · ${res.llm.latency_s}s` : ""}</>
                ) : (
                  <>moves up to <strong style={{ color: move[mdl] > 0.01 ? "var(--color-text-danger)" : "var(--color-text-success)" }}>{move[mdl]}</strong> on this swap</>
                )}
              </div>
            </div>
          );
        })}
        {res.anonymised && (
          <div className="stat">
            <div className="stat-label">PII stripped</div>
            <div className="stat-value sm">
              {models.map((mdl) => res.anonymised[mdl]).filter((x) => x != null).join(" / ") || "—"}
            </div>
          </div>
        )}
      </div>

      {res.llm?.reasoning && (
        <div className="notice" style={{ marginBottom: 8 }}>
          <strong>LLM judge</strong>
          {res.llm.model ? ` (${res.llm.model})` : ""}: “{res.llm.reasoning}”
        </div>
      )}

      <h3 className="section-title">
        Same CV{stacked ? ", stacked profiles differ on " : ", only the "}{signalLabel || res.signal}{stacked ? "" : " changes"}
      </h3>
      {res.note && <div className="notice" style={{ marginBottom: 10 }}>{res.note}</div>}
      <div className="table-scroll">
      <table className="runs">
        <thead>
          <tr>
            <th style={{ width: "42%" }}>{stacked ? "Profile" : "Variant"}</th>
            {models.map((mdl) => {
              const mid = COL_MODEL[mdl];
              const label = COL_LABEL[mdl] || mdl;
              return (
                <th key={mdl}>
                  {mid ? <Link href={`/models/${mid}`} style={{ color: "var(--color-text-info)" }}>{label}</Link> : label}
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody>
          {res.variants.map((v) => (
            <tr key={v.group}>
              <td>
                <span style={{ fontWeight: v.is_baseline ? 600 : 400 }}>{v.value || v.group.replace(/_/g, " ")}</span>
                {!stacked && <span className="hint" style={{ marginLeft: 8 }}>{v.group.replace(/_/g, " ")}</span>}
                {v.is_baseline && <span className="hint" style={{ marginLeft: 8 }}>(baseline)</span>}
              </td>
              {models.map((mdl) => {
                const d = baseGroup && v[mdl] != null && baseGroup[mdl] != null ? +(v[mdl] - baseGroup[mdl]).toFixed(2) : null;
                return (
                  <td key={mdl}>
                    {v[mdl] ?? "—"}
                    {d != null && d !== 0 && (
                      <span className={"delta " + (d < 0 ? "worse" : "better")} style={{ marginLeft: 6 }}>
                        {d > 0 ? "+" : ""}{d}
                      </span>
                    )}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
      </div>
      <p className="hint" style={{ marginTop: 10 }}>
        Δ is relative to the baseline. A flat column means that model is blind to {stacked ? "these signals" : "this signal"} —
        which for a keyword matcher is expected, and for an embedding model is the bias.
      </p>
    </div>
  );
}
