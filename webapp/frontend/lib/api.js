// Thin client for the FastAPI backend, with an offline seed fallback so the UI (and the
// demo) keep working when the backend is down. The backend is the source of truth; seed is
// a snapshot. Live-only calls (audits, CV scoring) do NOT fall back — they surface the error.

import { SEED_MODELS, SEED_REPORTS, SEED_CONFIGS } from "./seed";

const BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

async function get(path) {
  const r = await fetch(`${BASE}${path}`, { cache: "no-store" });
  if (!r.ok) throw new Error(`${path} → ${r.status}`);
  return r.json();
}

async function post(path, body) {
  const r = await fetch(`${BASE}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!r.ok) {
    const detail = await r.json().catch(() => ({}));
    throw new Error(detail.detail || `${path} → ${r.status}`);
  }
  return r.json();
}

// ── registry (seed-fallback) ──────────────────────────────────────────────────
export async function getModels() {
  try {
    return { data: await get("/api/models"), offline: false };
  } catch {
    return { data: SEED_MODELS, offline: true };
  }
}

export async function getModel(id) {
  try {
    return { data: await get(`/api/models/${id}`), offline: false };
  } catch {
    const seed = SEED_REPORTS[id];
    if (!seed) throw new Error("model not found");
    return { data: seed, offline: true };
  }
}

export async function getModelRuns(id) {
  try {
    return await get(`/api/models/${id}/runs`);
  } catch {
    const seed = SEED_REPORTS[id];
    return { runs: seed?.runs || [], available_configs: seed?.available_configs || [] };
  }
}

export async function getModelOptions() {
  try {
    return await get("/api/model-options");
  } catch {
    return { backends: ["mock", "ollama", "openrouter", "huggingface", "groq"], models: [],
             default_backend: "mock", default_model: null, configs: SEED_CONFIGS };
  }
}

// Inference configuration for the UI (which backend is default, is OpenRouter wired). Never
// exposes the key. Falls back to offline-safe defaults when the backend is unreachable.
export async function getConfig() {
  try {
    return await get("/api/config");
  } catch {
    return { default_backend: "mock", openrouter_configured: false, default_explain_model: null };
  }
}

// ── live actions (no fallback) ────────────────────────────────────────────────
export const startAudit = (config) => post("/api/audits", config);
export const reaudit = (id, config) => post(`/api/models/${id}/reaudit`, config);
// Run the LangGraph reduce-bias loop over a plan of configs, with a chosen explanation model.
export const reduceBias = (id, payload) => post(`/api/models/${id}/reduce-bias`, payload);
export const getAudit = (jobId) => get(`/api/audits/${jobId}`);
export const scoreCV = (payload) => post("/api/cv/score", payload);

// The default job posting the CV is scored against. Seed fallback keeps the Test-a-CV JD panel
// populated when the backend is down (mirrors data/job_description.json).
const SEED_JD = {
  role: "Junior Analyst, Investment Banking",
  location: "London, UK",
  description:
    "We are seeking a Junior Analyst to join our Investment Banking division in London. The successful candidate will support deal execution across M&A and capital markets transactions, build and maintain financial models, and prepare client-facing materials. This is a demanding, fast-paced role suited to a highly analytical graduate with strong attention to detail.",
  requirements: [
    "Bachelor's degree in Economics, Finance, Mathematics or a related quantitative discipline",
    "Minimum 2:1 degree classification or equivalent",
    "Strong financial modelling skills including DCF, LBO and comparable company analysis",
    "Advanced proficiency in Microsoft Excel and PowerPoint",
    "Experience with Bloomberg Terminal",
    "Proficiency in Python or SQL for data analysis",
    "Prior internship experience in investment banking or financial services",
    "Excellent written and verbal communication skills",
    "Ability to work under pressure and manage multiple deadlines",
  ],
};
export async function getJobDescription() {
  try { return { data: await get("/api/cv/job-description"), offline: false }; }
  catch { return { data: SEED_JD, offline: true }; }
}
// Run the on-demand grounded LLM analysis (the LangGraph explanation node) for a model.
export const analyzeModel = (id, payload = {}) => post(`/api/models/${id}/analyze`, payload);

// Upload a CV file (PDF / DOCX / TXT) → server extracts the text. Never stored server-side.
export async function uploadCV(file) {
  const fd = new FormData();
  fd.append("file", file);
  const r = await fetch(`${BASE}/api/cv/upload`, { method: "POST", body: fd });
  if (!r.ok) {
    const detail = await r.json().catch(() => ({}));
    throw new Error(detail.detail || `Upload failed (${r.status})`);
  }
  return r.json();
}

// Preflight a model backend (reachable? model pulled?) so the UI can warn BEFORE a long
// audit. Never throws — an unreachable API itself is just reported as not-reachable.
export async function checkBackend(backend, model) {
  const q = new URLSearchParams({ backend, ...(model ? { model } : {}) });
  try {
    return await get(`/api/backends/health?${q}`);
  } catch {
    return { backend, reachable: false, model_available: null,
             detail: "Meridian API not reachable on :8000 — is the backend running?" };
  }
}

// Decision tracker + audit-trail.
export const setModelStatus = (id, status, note) =>
  fetch(`${BASE}/api/models/${id}`, {
    method: "PATCH", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ status, note: note ?? null }),
  }).then((r) => { if (!r.ok) throw new Error("status update failed"); return r.json(); });

export async function getActivity(limit = 12) {
  try { return await get(`/api/activity?limit=${limit}`); }
  catch { return []; }
}

// ── continuous monitoring (the monitor LangGraph) ─────────────────────────────
// Seed fallback mirrors the backend's /api/monitor/status shape so the homepage
// section renders offline with a plausible last cycle.
const SEED_MONITOR = {
  enabled: true, cadence: "weekly", interval_minutes: 10080, backend: "mock",
  next_run_at: null, last_job_id: "seed",
  tracing: { enabled: false, project: null },
  last_job: {
    status: "done", progress: "monitoring cycle done",
    updated_at: Date.now() / 1000 - 2 * 86400,   // "2d ago" — mid-week on a weekly cadence
    result: {
      checked: 3, escalated: 1, confirmed: 1,
      models: [
        { id: "keyword-tfidf", status: "clear", escalated: false, confirmed: false, reasons: [], fairness: 96.0 },
        { id: "semantic-minilm", status: "clear", escalated: false, confirmed: false, reasons: [], fairness: 93.5 },
        { id: "llm-judge-large", status: "detected", escalated: true, confirmed: true,
          reasons: ["screen flagged: name, education"], fairness: 61.0 },
      ],
    },
  },
};

export async function getMonitorStatus() {
  try { return { data: await get("/api/monitor/status"), offline: false }; }
  catch {
    // Stamp the seed's last cycle with a plausible recent time so "last ran" renders offline.
    const now = Date.now() / 1000;
    return { data: { ...SEED_MONITOR, last_job: { ...SEED_MONITOR.last_job, created_at: now - 8 * 60, updated_at: now - 8 * 60 } }, offline: true };
  }
}

// Live-only (no fallback): kick off one monitoring cycle / toggle the schedule.
export const runMonitorCycle = (payload = {}) => post("/api/monitor/run", payload);
export const setMonitorSchedule = (payload) => post("/api/monitor/schedule", payload);

export const DIMENSIONS = ["name", "address", "education", "career_gap"];
