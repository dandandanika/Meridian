"""
orchestrator/graph.py
───────────────────────
The LangGraph orchestration agent.

Graph:
    START → plan → execute → (should_continue?) ──► execute   (loop, budget-bounded)
                                       │
                                       └──► analyze → END

  plan      LLM (or explicit specs) → a validated queue of AuditSpecs.
  execute   deterministic: runs one audit, appends the AuditResult, and — if the
            result looks underpowered — prepends ONE higher-power re-run (adaptive).
  analyze   LLM writes the grounded analysis from the real AuditResults.

Robustness: every LLM call has a deterministic fallback, the audit budget bounds the
loop, and bad specs surface as AuditResult.error rather than crashing the graph.
"""

from __future__ import annotations

import os
from typing import TypedDict

from langgraph.graph import StateGraph, START, END

from schema import AuditSpec, AuditResult, Plan
from runners import run_audit
from prompts import PLANNER_SYSTEM, ANALYST_SYSTEM

MAX_TRIALS_RETRY = 200
DEFAULT_BUDGET = 6          # audits allowed when the caller doesn't set one (e.g. Studio)


class State(TypedDict, total=False):
    request: str
    defaults: dict          # {backend, model} the planner should prefer
    queue: list             # AuditSpec dicts
    results: list           # AuditResult dicts
    budget: int             # max remaining audits
    log: list               # human-readable trace
    analysis: str


# ── LLM factory ──────────────────────────────────────────────────────────────
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_OPENROUTER_MODEL = "meta-llama/llama-3.1-8b-instruct"


def _agent_backend() -> str:
    """Explicit MERIDIAN_AGENT_BACKEND wins; otherwise prefer OpenRouter (the project's
    primary hosted backend) when a key is configured, and fall back to local Ollama."""
    explicit = os.environ.get("MERIDIAN_AGENT_BACKEND")
    if explicit:
        return explicit
    return "openrouter" if os.environ.get("OPENROUTER_API_KEY") else "ollama"


def _chat_model(temperature: float = 0):
    backend = _agent_backend()
    model = os.environ.get("MERIDIAN_AGENT_MODEL")
    if backend == "openrouter":
        # OpenRouter is OpenAI-compatible, so the standard OpenAI chat client works with
        # its base URL.
        from langchain_openai import ChatOpenAI
        return ChatOpenAI(model=model or DEFAULT_OPENROUTER_MODEL, temperature=temperature,
                          base_url=OPENROUTER_BASE_URL,
                          api_key=os.environ.get("OPENROUTER_API_KEY"))
    if backend == "groq":
        from langchain_groq import ChatGroq
        return ChatGroq(model=model or "llama-3.3-70b-versatile", temperature=temperature)
    from langchain_ollama import ChatOllama
    return ChatOllama(model=model or "llama3.1:8b", temperature=temperature)


# ── nodes ────────────────────────────────────────────────────────────────────
def plan_node(state: State) -> dict:
    # seed run-level controls once, at the entry node, so a bare invoke (Studio's default
    # empty input) still has a budget and never KeyErrors downstream.
    seed = {} if "budget" in state else {"budget": DEFAULT_BUDGET}
    if state.get("queue"):                       # explicit specs supplied → skip LLM
        return {**seed, "log": state.get("log", []) + ["plan: using user-supplied specs"]}
    req, defaults = state.get("request", "").strip(), state.get("defaults", {})
    if not req:                                  # no specs and no request → sensible default,
        spec = AuditSpec(method="pairwise", mode="all",   # so the graph always has work to do
                         backend=defaults.get("backend", "mock"),
                         model=defaults.get("model"), trials=50, label="default")
        return {**seed, "queue": [spec.model_dump()],
                "log": state.get("log", [])
                + ["plan: no request or specs given; running a default pairwise/all audit"]}
    try:
        from langchain_core.messages import SystemMessage, HumanMessage
        llm = _chat_model().with_structured_output(Plan)
        ctx = (f"{req}\n\nDefault backend={defaults.get('backend','mock')}, "
               f"model={defaults.get('model') or 'backend default'}.")
        plan: Plan = llm.invoke([SystemMessage(PLANNER_SYSTEM), HumanMessage(ctx)])
        specs = plan.specs
        note = f"plan: {plan.rationale}"
    except Exception as e:                        # noqa: BLE001 — deterministic fallback
        specs = [AuditSpec(method="pairwise", mode="all",
                           backend=defaults.get("backend", "mock"),
                           model=defaults.get("model"), trials=50,
                           label="fallback")]
        note = f"plan: LLM planner unavailable ({e}); using default pairwise/all audit"
    return {**seed, "queue": [s.model_dump() for s in specs],
            "log": state.get("log", []) + [note]}


def execute_node(state: State) -> dict:
    queue = list(state["queue"])
    spec = AuditSpec(**queue.pop(0))
    result = run_audit(spec)
    log = state.get("log", []) + [f"ran [{spec.describe()}] → {result.summary}"]

    # adaptive: one higher-power re-run if underpowered and budget allows
    budget = state.get("budget", DEFAULT_BUDGET) - 1
    if (result.underpowered and budget > 0 and "retry@" not in spec.label
            and spec.trials < MAX_TRIALS_RETRY):
        retry = spec.model_copy(update={
            "trials": min(spec.trials * 2, MAX_TRIALS_RETRY),
            "label": (spec.label + " retry@2x").strip()})
        queue.insert(0, retry.model_dump())
        log.append(f"  ↳ underpowered → queued re-run at {retry.trials} trials")

    return {"queue": queue, "budget": budget,
            "results": state.get("results", []) + [result.model_dump()], "log": log}


def should_continue(state: State) -> str:
    return "execute" if (state.get("queue") and state.get("budget", DEFAULT_BUDGET) > 0) else "analyze"


def analyze_node(state: State) -> dict:
    results = state.get("results", [])
    facts = "\n".join(
        f"- [{AuditSpec(**r['spec']).describe()}] {r['summary']}"
        + (f" (failure_rate={r['failure_rate']})" if r.get("failure_rate") else "")
        for r in results)
    try:
        from langchain_core.messages import SystemMessage, HumanMessage
        llm = _chat_model(temperature=0.2)
        msg = llm.invoke([SystemMessage(ANALYST_SYSTEM),
                          HumanMessage(f"Audit results:\n{facts}\n\nWrite the analysis.")])
        analysis = msg.content
    except Exception as e:                        # noqa: BLE001
        analysis = ("LLM analyst unavailable (" + str(e) + "). Raw findings:\n" + facts)
    return {"analysis": analysis, "log": state.get("log", []) + ["analysis written"]}


# ── assembly ─────────────────────────────────────────────────────────────────
def build_graph():
    g = StateGraph(State)
    g.add_node("plan", plan_node)
    g.add_node("execute", execute_node)
    g.add_node("analyze", analyze_node)
    g.add_edge(START, "plan")
    g.add_edge("plan", "execute")
    g.add_conditional_edges("execute", should_continue,
                            {"execute": "execute", "analyze": "analyze"})
    g.add_edge("analyze", END)
    return g.compile()


def run(request: str = "", specs: list[AuditSpec] | None = None,
        defaults: dict | None = None, budget: int = 6) -> dict:
    """Entry point. Provide a natural-language `request` (LLM plans) and/or explicit
    `specs` (skip planning). Returns the final state (incl. results + analysis)."""
    state: State = {
        "request": request,
        "defaults": defaults or {},
        "queue": [s.model_dump() for s in (specs or [])],
        "results": [], "budget": budget, "log": [],
    }
    app = build_graph()
    return app.invoke(state, config={"recursion_limit": budget * 2 + 10})
