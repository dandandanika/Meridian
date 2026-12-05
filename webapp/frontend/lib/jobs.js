// Tiny global job store. Audits started anywhere register here so the JobProgressStrip can
// show progress across navigation. No external deps — a module-level store + subscribers.

import { getAudit } from "./api";

let jobs = [];           // { jobId, label, status, progress, pct, result, error }
const subs = new Set();

function emit() {
  jobs = [...jobs];
  subs.forEach((fn) => fn(jobs));
}

const PCT = { queued: 8, running: 60, done: 100, error: 100 };

export function subscribe(fn) {
  subs.add(fn);
  fn(jobs);
  return () => subs.delete(fn);
}

export function getJobs() {
  return jobs;
}

export function dismiss(jobId) {
  jobs = jobs.filter((j) => j.jobId !== jobId);
  emit();
}

export function trackJob({ jobId, label, onDone }) {
  if (jobs.some((j) => j.jobId === jobId)) return;
  jobs.push({ jobId, label, status: "queued", progress: "queued", pct: PCT.queued });
  emit();

  const poll = setInterval(async () => {
    try {
      const s = await getAudit(jobId);
      const job = jobs.find((j) => j.jobId === jobId);
      if (!job) return clearInterval(poll);
      job.status = s.status;
      job.progress = s.progress || s.status;
      job.pct = PCT[s.status] ?? job.pct;
      job.error = s.error;
      job.result = s.result;
      emit();
      if (s.status === "done" || s.status === "error") {
        clearInterval(poll);
        onDone?.(s);
      }
    } catch {
      const job = jobs.find((j) => j.jobId === jobId);
      if (job) { job.status = "error"; job.progress = "backend unreachable"; emit(); }
      clearInterval(poll);
    }
  }, 1500);
}
