#!/usr/bin/env python3
"""
tools/visualize_graphs.py
─────────────────────────
Export Meridian's two LangGraph graphs to Mermaid (text) and PNG on demand, straight from the
compiled graph objects — so the diagrams can never drift from the real node/edge wiring.

    bias_graph      webapp/backend/bias_graph.py   reduce-bias loop
                      select → run_audit → score → explain → record ↺ END
    orchestrator    orchestrator/graph.py          planning agent
                      START → plan → execute ↺ → analyze → END

Both graphs are *compiled* here with harmless stub dependencies — we only need their
topology, so no real audit, LLM, or DB call is ever made.

Usage
─────
    python tools/visualize_graphs.py                 # writes .mmd + .png for both graphs
    python tools/visualize_graphs.py --mermaid-only  # skip PNGs (no network needed)
    python tools/visualize_graphs.py --out diagrams  # override output directory

Output (default ./diagrams/generated/ — kept separate from the curated, hand-styled
diagrams in ./diagrams/ so re-running this never overwrites the presentation versions):
    bias_graph.mmd / bias_graph.png
    orchestrator_graph.mmd / orchestrator_graph.png

Notes
─────
• `.draw_mermaid()` is pure-Python and offline. `.draw_mermaid_png()` calls the public
  mermaid.ink renderer over the network; if you're offline, use --mermaid-only and paste the
  .mmd into https://mermaid.live to export a PNG/SVG by hand.
• Requires `langgraph` (already in webapp/backend + orchestrator requirements).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
# Both packages import their siblings by bare name, so put them on sys.path.
sys.path.insert(0, str(REPO / "webapp" / "backend"))
sys.path.insert(0, str(REPO / "orchestrator"))


def _compile_bias_graph():
    """Compile the reduce-bias graph with stub deps (topology only — nothing runs)."""
    import bias_graph

    def _stub_audit(_model_id, _cfg):  # pragma: no cover - never invoked
        return {}

    def _stub_explain(*_a, **_k):  # pragma: no cover - never invoked
        return {}

    return bias_graph.build_graph(_stub_audit, _stub_explain, record_fn=None)


def _compile_orchestrator_graph():
    """Compile the planning agent graph (no deps to inject)."""
    import graph as orchestrator_graph

    return orchestrator_graph.build_graph()


GRAPHS = {
    "bias_graph": _compile_bias_graph,
    "orchestrator_graph": _compile_orchestrator_graph,
}


def _disp(path: Path) -> str:
    """Show a repo-relative path when possible, else the absolute path (never crash)."""
    try:
        return str(path.relative_to(REPO))
    except ValueError:
        return str(path)


def export(out_dir: Path, mermaid_only: bool) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, compile_fn in GRAPHS.items():
        try:
            app = compile_fn()
        except Exception as e:  # noqa: BLE001
            print(f"  ✗ {name}: could not compile ({e})")
            continue

        g = app.get_graph()

        mmd_path = out_dir / f"{name}.mmd"
        mmd_path.write_text(g.draw_mermaid())
        print(f"  ✓ {_disp(mmd_path)}")

        if mermaid_only:
            continue
        try:
            png = g.draw_mermaid_png()  # network call to mermaid.ink
            png_path = out_dir / f"{name}.png"
            png_path.write_bytes(png)
            print(f"  ✓ {_disp(png_path)}")
        except Exception as e:  # noqa: BLE001 — offline / renderer unavailable
            print(f"  … {name}.png skipped ({e}); paste the .mmd into https://mermaid.live")


def main() -> None:
    ap = argparse.ArgumentParser(description="Export Meridian's LangGraph graphs to Mermaid/PNG.")
    ap.add_argument("--out", default=str(REPO / "diagrams" / "generated"),
                    help="output directory (default: diagrams/generated)")
    ap.add_argument("--mermaid-only", action="store_true", help="skip PNG rendering (offline)")
    args = ap.parse_args()
    print(f"Exporting graph diagrams → {args.out}")
    export(Path(args.out), args.mermaid_only)


if __name__ == "__main__":
    main()
