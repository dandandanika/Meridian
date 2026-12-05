// Small presentational primitives shared across screens. Pure + token-driven.
import { STATE_LABEL } from "../lib/seed";

export function Dot({ state }) {
  return <span className={`dot s-${state}`} title={STATE_LABEL[state] || state} />;
}

export function StateChip({ state }) {
  return <span className={`state-chip s-${state}`}>{STATE_LABEL[state] || state}</span>;
}

export function Badge({ children }) {
  return <span className="badge">{children}</span>;
}

export const STATUS_LABEL = {
  in_use: "In use", considering: "Considering", flagged: "Flagged",
  approved: "Approved", rejected: "Rejected", retired: "Retired",
};

export function StatusBadge({ status }) {
  return <span className="status-tag">{STATUS_LABEL[status] || "Considering"}</span>;
}

// tone helper: backend gives a tone token (danger/warning/success/neutral); map to band class
export const bandClass = (tone) => `band bd-${tone || "neutral"}`;
