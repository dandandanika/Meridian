# Meridian Orchestration Agent (LangGraph)

An agent that takes a high-level request ("test this model for name/SES bias, try a fairness prompt"), **plans** the audits, **runs** them through the real pipeline, **adapts** (re-runs underpowered ones at higher power), and has an LLM **write the analysis** — contributing signals, what's significant, and what to change next.

## The design principle: separate deterministic from generative
The LLM never produces a statistic. It only:
- **plans** — turns your request into validated `AuditSpec`s, and
- **analyzes** — writes the interpretation from the *real* results.

All audits and all significance testing are deterministic Python (the validated pipeline). This is what makes the agent trustworthy for a bias tool.

## The graph
```
START → plan → execute → (should_continue?) ──► execute   (loop, budget-bounded)
                                  │
                                  └──► analyze → END
```
| Node | Type | Does |
|------|------|------|
| `plan` | LLM (structured output → `Plan`) | request → validated queue of audits; deterministic fallback if no LLM |
| `execute` | deterministic | runs one audit (`run_audit`), appends the result; **prepends one 2× re-run if underpowered** |
| `should_continue` | deterministic edge | loop while queue non-empty and budget remains |
| `analyze` | LLM | writes the grounded analysis from real results |

Files: `schema.py` (typed contracts) · `runners.py` (deterministic executor) · `prompts.py` · `graph.py` (the LangGraph) · `__main__.py` (CLI).

## Robustness
- **Pydantic validation** of every spec → a hallucinated model/param is rejected before running.
- **Audit budget + recursion limit** → no runaway cost or infinite loops.
- **try/except per audit** → a bad model name becomes `AuditResult.error`, not a crash.
- **Failure-rate aware** → high judge-call failure flags nulls as unreliable.
- **Graceful degradation** → if the agent's LLM is unavailable, planning falls back to a default audit and analysis falls back to the raw findings.

## Run it
```bash
pip install -r requirements.txt

# the agent's own LLM: OpenRouter if OPENROUTER_API_KEY is set, otherwise local Ollama.
export OPENROUTER_API_KEY=...                      # uses meta-llama/llama-3.1-8b-instruct
export MERIDIAN_AGENT_MODEL=deepseek/deepseek-chat # optional: any OpenRouter model slug
# or force a backend explicitly: MERIDIAN_AGENT_BACKEND=ollama|groq|openrouter

# natural language — the agent plans:
python -m orchestrator "Test llama-3.3-70b for name and SES bias on groq, and \
    compare with vs without a fairness instruction" --backend groq \
    --model llama-3.3-70b-versatile

# explicit single audit (skips the planner), offline:
python -m orchestrator --method pairwise --mode all --backend mock --trials 50
```
Outputs: `outputs/orchestrator_analysis.md` (the writeup) and `outputs/orchestrator_run.json` (results + trace).

> Tip: run the explicit `--backend mock` line first — it exercises the whole graph (plan→execute→adaptive re-run→analyze) offline in seconds, so you can confirm the wiring before spending real model calls.

## Next steps
- Wire `graph.run(...)` behind a FastAPI endpoint + a frontend "Agent" page (the orchestration counterpart to the Insight Assistant).
- Add a human-in-the-loop interrupt before expensive audits (LangGraph `interrupt`).
- Persist runs with a SQLite checkpointer so long multi-audit sessions survive restarts.
