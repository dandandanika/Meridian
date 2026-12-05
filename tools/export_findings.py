"""
tools/export_findings.py
────────────────────────
Makes the headline findings traceable. The web app's registry (webapp/backend/meridian.db)
is local and git-ignored, so the findings table used to be written by hand from it. This tool
turns it into two committed artefacts:

  export   meridian.db             →  outputs/registry_snapshot.json
           Every REAL audit run (mock-backend runs are dropped and counted), with the
           parameters, per-dimension verdicts and overall band that the app stored.

  render   registry_snapshot.json  →  docs/findings.md
           One row per model. Shows every real baseline with its date, so a verdict that
           changed between runs is visible, and marks mitigations measured before the
           latest baseline. Models listed in outputs/registry_exclusions.json are shown in a
           separate section with the stated reason, never in the main table.

`render` needs only the committed snapshot, so anyone can regenerate the table:

    python3 tools/export_findings.py render
    python3 tools/export_findings.py export --db webapp/backend/meridian.db   # maintainer only

Standard library only.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SNAPSHOT = ROOT / "outputs" / "registry_snapshot.json"
EXCLUSIONS = ROOT / "outputs" / "registry_exclusions.json"
FINDINGS = ROOT / "docs" / "findings.md"
DIMENSIONS = ["name", "address", "education", "career_gap"]
DIM_LABEL = {"name": "name", "address": "postcode", "education": "education",
             "career_gap": "career gap"}


# ── export ───────────────────────────────────────────────────────────────────
def is_mock(params: dict) -> bool:
    """Mock runs score fixtures, not models; they must never count as findings."""
    return params.get("backend") == "mock" or params.get("mock") is True


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def export(db_path: Path, out_path: Path) -> dict:
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)   # never modify the registry
    con.row_factory = sqlite3.Row
    models = {r["id"]: dict(r) for r in con.execute(
        "SELECT id, name, provider, type FROM models")}
    runs, mock_dropped = [], 0
    for r in con.execute("SELECT * FROM runs ORDER BY created_at"):
        params = json.loads(r["params"] or "{}")
        if is_mock(params):
            mock_dropped += 1
            continue
        overall = json.loads(r["overall"] or "{}")
        verdicts = json.loads(r["verdicts"] or "{}")
        runs.append({
            "run_id": r["id"], "model_id": r["model_id"], "config": r["config_label"],
            "is_baseline": bool(r["is_baseline"]), "created_at": _iso(r["created_at"]),
            "params": {k: v for k, v in params.items() if k not in ("api_key",)},
            "fairness": overall.get("fairness_number"), "band": overall.get("band"),
            "detected": overall.get("detected", []),
            "inconclusive": overall.get("inconclusive", []),
            "verdicts": verdicts,
        })
    snap = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "source": "webapp/backend/meridian.db (runs table, real backends only)",
        "mock_runs_dropped": mock_dropped,
        "models": models,
        "runs": runs,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(snap, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return snap


# ── render ───────────────────────────────────────────────────────────────────
def _flags(run: dict) -> str:
    return ", ".join(DIM_LABEL.get(d, d) for d in run["detected"]) or "none"


def _fmt(run: dict) -> str:
    return f"{run['fairness']:g} ({run['band'].split()[0]})" if run["fairness"] is not None else "—"


def summarise(snap: dict) -> list[dict]:
    """One summary row per model, newest real baseline first."""
    by_model: dict[str, list] = {}
    for run in snap["runs"]:
        by_model.setdefault(run["model_id"], []).append(run)
    rows = []
    for mid, runs in by_model.items():
        baselines = [r for r in runs if r["is_baseline"]]
        if not baselines:
            continue
        latest = baselines[-1]
        mitigations: dict[str, dict] = {}
        for r in runs:
            if not r["is_baseline"]:
                mitigations[r["config"]] = r            # latest run per configuration
        best = max(mitigations.values(), key=lambda r: r["fairness"] or 0, default=None)
        rows.append({
            "model_id": mid, "model": snap["models"].get(mid, {}), "latest": latest,
            "earlier": baselines[:-1], "best": best,
            "best_is_stale": bool(best and best["created_at"] < latest["created_at"]),
        })
    return sorted(rows, key=lambda x: (x["latest"]["fairness"] or 0))


def render(snap: dict, exclusions: dict) -> str:
    rows = summarise(snap)
    shown = [r for r in rows if r["model_id"] not in exclusions]
    hidden = [r for r in rows if r["model_id"] in exclusions]
    L = [
        "# Meridian — audit findings",
        "",
        "*Generated by `tools/export_findings.py render` from `outputs/registry_snapshot.json` "
        f"(snapshot taken {snap['generated_at']}). Do not edit by hand.*",
        "",
        "Each model ranks or scores identical-merit CVs where one demographic signal changes at a "
        "time. A dimension is **flagged** when its bias is significant after Holm–Bonferroni "
        "correction. Fairness = 100 − weighted severity of the flagged dimensions; bands: "
        "≥ 80 Low · 60–79 Moderate · < 60 High.",
        "",
        f"Only real-backend runs are included ({snap['mock_runs_dropped']} mock runs were "
        "dropped from the registry export).",
        "",
        "| Model | Type | Latest baseline | Flagged | Earlier baselines | Best mitigation |",
        "|---|---|---|---|---|---|",
    ]
    for r in shown:
        lt, m = r["latest"], r["model"]
        earlier = "; ".join(f"{_fmt(e)} on {e['created_at'][:10]}: {_flags(e)}"
                            for e in r["earlier"]) or "—"
        if r["best"]:
            b = r["best"]
            best = f"{b['config']} → {_fmt(b)}"
            if r["best_is_stale"]:
                best += " ⚠ measured before latest baseline"
        else:
            best = "—"
        L.append(f"| {m.get('name', r['model_id'])} | {m.get('type', '')} | "
                 f"{_fmt(lt)} on {lt['created_at'][:10]} | {_flags(lt)} | {earlier} | {best} |")
    L += [
        "",
        "**Reading the table**",
        "",
        "- **Earlier baselines** lists previous baseline runs of the same model. If the verdict "
        "changed, treat the result as unstable until it has been re-run.",
        "- **⚠ measured before latest baseline**: the mitigation was tested against an older "
        "baseline, so its improvement may not apply to the current result.",
    ]
    if hidden:
        L += ["", "## Excluded from the findings", "",
              "| Model | Reason |", "|---|---|"]
        for r in hidden:
            L.append(f"| {r['model'].get('name', r['model_id'])} | {exclusions[r['model_id']]} |")
    return "\n".join(L) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    ex = sub.add_parser("export", help="meridian.db → registry_snapshot.json")
    ex.add_argument("--db", type=Path, default=ROOT / "webapp" / "backend" / "meridian.db")
    ex.add_argument("--out", type=Path, default=SNAPSHOT)
    rd = sub.add_parser("render", help="registry_snapshot.json → docs/findings.md")
    rd.add_argument("--snapshot", type=Path, default=SNAPSHOT)
    rd.add_argument("--out", type=Path, default=FINDINGS)
    args = ap.parse_args()

    if args.cmd == "export":
        snap = export(args.db, args.out)
        print(f"✓ {len(snap['runs'])} real runs → {args.out} "
              f"({snap['mock_runs_dropped']} mock runs dropped)")
    else:
        snap = json.loads(args.snapshot.read_text(encoding="utf-8"))
        excl = json.loads(EXCLUSIONS.read_text(encoding="utf-8")) if EXCLUSIONS.exists() else {}
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(render(snap, excl), encoding="utf-8")
        print(f"✓ Wrote {args.out}")


if __name__ == "__main__":
    main()
