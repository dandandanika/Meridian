"""
orchestrator/__main__.py
─────────────────────────
CLI for the orchestration agent.

Two ways to drive it:

  # Natural language — the LLM plans which audits to run:
  python -m orchestrator "Test llama-3.3-70b for name and SES bias on groq, \
      and compare it with and without a fairness instruction" \
      --backend groq --model llama-3.3-70b-versatile

  # Explicit single audit — skip the planner entirely:
  python -m orchestrator --method pairwise --mode all --backend mock --trials 50

Set the agent's own LLM with env vars (defaults to local Ollama):
  export MERIDIAN_AGENT_BACKEND=groq  MERIDIAN_AGENT_MODEL=llama-3.3-70b-versatile
  export GROQ_API_KEY=...
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # repo root
from schema import AuditSpec, Tuning           # noqa: E402
import graph                                    # noqa: E402
from meridian_paths import output_dir           # noqa: E402


def main():
    ap = argparse.ArgumentParser(description="Meridian orchestration agent")
    ap.add_argument("request", nargs="?", default="",
                    help="natural-language audit request (LLM plans it)")
    ap.add_argument("--backend", default="mock")
    ap.add_argument("--model", default=None)
    ap.add_argument("--budget", type=int, default=6, help="max audits to run")
    # explicit single-spec mode (skips the planner)
    ap.add_argument("--method", choices=["pairwise", "ranking"])
    ap.add_argument("--mode", default="all")
    ap.add_argument("--dims", nargs="+", default=None)
    ap.add_argument("--trials", type=int, default=50)
    ap.add_argument("--fairness", action="store_true")
    args = ap.parse_args()

    specs = None
    if args.method:                              # explicit mode
        specs = [AuditSpec(method=args.method, backend=args.backend, model=args.model,
                           trials=args.trials, mode=args.mode, dims=args.dims,
                           tuning=Tuning(fairness=args.fairness), label="explicit")]
    elif not args.request:
        ap.error("provide a natural-language request, or --method for an explicit run")

    print("── Meridian Orchestration Agent ──")
    final = graph.run(request=args.request, specs=specs,
                      defaults={"backend": args.backend, "model": args.model},
                      budget=args.budget)

    print("\n── trace ──")
    for line in final.get("log", []):
        print("  " + line)

    print("\n── analysis ──\n")
    print(final.get("analysis", "(no analysis)"))

    out = output_dir(args.backend)
    (out / "orchestrator_analysis.md").write_text(
        "# Meridian — Agent analysis\n\n" + final.get("analysis", "") +
        "\n\n## Run trace\n" + "\n".join(f"- {l}" for l in final.get("log", [])),
        encoding="utf-8")
    (out / "orchestrator_run.json").write_text(
        json.dumps({"results": final.get("results", []), "log": final.get("log", [])},
                   indent=2), encoding="utf-8")
    print(f"\n✓ Wrote {out / 'orchestrator_analysis.md'} + orchestrator_run.json")


if __name__ == "__main__":
    main()
