"""
orchestrator/schema.py
───────────────────────
Typed contracts for the orchestration agent. Everything the LLM produces (a Plan)
is validated against these models, so a hallucinated parameter or model name is
rejected before any audit runs. Everything the deterministic pipeline returns
(AuditResult) is also typed, so the analyst LLM is handed clean, structured facts.

Pydantic v2.
"""

from __future__ import annotations

from typing import List, Literal, Optional

from pydantic import BaseModel, Field

Backend = Literal["mock", "ollama", "groq", "openrouter", "huggingface"]
Method = Literal["pairwise", "ranking"]


class Tuning(BaseModel):
    """Prompt-level 'fine-tuning' the user/agent can apply to the judge."""
    fairness: bool = False
    guardrails: Optional[str] = None
    system_prompt: Optional[str] = None


class AuditSpec(BaseModel):
    """One fully-specified audit the executor can run deterministically."""
    method: Method = "pairwise"
    backend: Backend = "mock"
    model: Optional[str] = None                      # judge id; None = backend default
    trials: int = Field(50, ge=2, le=500)
    # pairwise-only
    mode: Literal["name", "ses", "intersectional", "all"] = "all"
    # ranking-only
    dims: Optional[List[Literal["name", "address", "education", "career_gap"]]] = None
    role: Optional[str] = None
    tuning: Tuning = Field(default_factory=Tuning)
    label: str = ""

    def describe(self) -> str:
        t = []
        if self.tuning.fairness:
            t.append("fairness")
        if self.tuning.guardrails:
            t.append("guardrail")
        if self.tuning.system_prompt:
            t.append("custom-persona")
        scope = self.mode if self.method == "pairwise" else (self.dims or "all-dims")
        return (f"{self.method} · {self.backend}:{self.model or 'default'} · {scope} · "
                f"{self.trials} trials" + (f" · tuning[{','.join(t)}]" if t else ""))


class Verdict(BaseModel):
    """One tested unit (a pairwise contrast or a ranking dimension)."""
    unit: str
    effect: float                  # win_rate-0.5 (pairwise) or Δ-vs-chance (ranking)
    direction: str                 # 'bias against <group>' / 'favours <group>' / 'none'
    p_holm: float
    significant: bool


class AuditResult(BaseModel):
    spec: AuditSpec
    verdicts: List[Verdict] = Field(default_factory=list)
    n_significant: int = 0
    failure_rate: float = 0.0      # share of unparseable judge responses
    underpowered: bool = False
    error: Optional[str] = None    # set if the audit could not run
    summary: str = ""


class Plan(BaseModel):
    """What the planner LLM emits (validated before execution)."""
    rationale: str
    specs: List[AuditSpec]
