"""Trace models (DESIGN §7.3): TraceEvent, payload models and TraceSummary."""

from enum import StrEnum
from typing import Any, Literal

from pydantic import AwareDatetime, Field

from claimtrace_agent.models.common import (
    AgentName,
    Checkability,
    ClaimType,
    Degradation,
    ErrorFlag,
    ModelTier,
    RequestErrorCode,
    Stage,
    StrictModel,
    Verdict,
    VerdictBasis,
)
from claimtrace_agent.models.llm import StopReason, Usage


class TraceEventType(StrEnum):  # DESIGN §7.3
    RUN_STARTED = "run_started"
    CACHE_HIT = "cache_hit"
    STAGE_STARTED = "stage_started"
    STAGE_FINISHED = "stage_finished"
    CLAIMS_EXTRACTED = "claims_extracted"
    AGENT_STARTED = "agent_started"
    LLM_CALL = "llm_call"
    TOOL_CALL = "tool_call"
    TOOL_RESULT = "tool_result"
    VALIDATION_ERROR = "validation_error"
    AGENT_FINISHED = "agent_finished"
    SOURCES_SELECTED = "sources_selected"
    RESEARCH_REQUESTED = "research_requested"
    CLAIM_VERDICT = "claim_verdict"
    BUDGET_WARNING = "budget_warning"
    DEGRADATION = "degradation"
    RUN_FINISHED = "run_finished"
    RUN_ERROR = "run_error"


class TraceEvent(StrictModel):  # DESIGN §7.3
    seq: int = Field(ge=0)
    ts: AwareDatetime
    request_id: str
    type: TraceEventType
    stage: Stage | None = None
    agent: AgentName | None = None
    claim_id: str | None = None
    turn: int | None = None
    visibility: Literal["public", "internal"] = "public"
    data: dict[str, Any] = {}


# ---- payload models (serialised into TraceEvent.data) — DESIGN §7.3 ----


class RunStartedData(StrictModel):
    text_sha256: str
    text_len: int
    source_host: str
    schema_version: str
    prompt_version: str
    models: dict[str, str]


class CacheHitData(StrictModel):
    age_s: int


class StageData(StrictModel):
    stage: Stage
    status: Literal["started", "ok", "partial", "failed", "skipped"] = "started"
    duration_ms: int | None = None
    detail: str | None = Field(default=None, max_length=200)


class ClaimBrief(StrictModel):
    id: str
    text: str
    type: ClaimType
    checkability_hint: Checkability
    has_implied_conclusion: bool


class ClaimsExtractedData(StrictModel):
    claims: list[ClaimBrief]


class AgentStartedData(StrictModel):
    agent: AgentName
    tier: ModelTier
    model: str
    max_turns: int
    round: int = 1


class LLMCallData(StrictModel):
    model: str
    stop_reason: StopReason
    usage: Usage
    latency_ms: int
    tool_call_names: list[str]
    forced: bool
    downgraded: bool = False


class ToolCallData(StrictModel):
    tool: str
    call_id: str
    args_preview: dict[str, Any]


class ToolResultData(StrictModel):
    tool: str
    call_id: str
    ok: bool
    summary: str = Field(max_length=160)
    latency_ms: int
    skipped: bool = False


class ValidationErrorData(StrictModel):
    tool: str
    message: str = Field(max_length=300)
    final_turn: bool


class AgentFinishedData(StrictModel):
    status: str
    turns: int
    tool_calls: int
    usage: Usage
    duration_ms: int
    failure_reason: str | None = None
    terminal_tool: str | None = None
    lenient_text_submit: bool = False


class SourcesSelectedData(StrictModel):
    round: int
    source_ids: list[str]
    domains: list[str]
    counter_evidence_found: bool
    dropped_low_credibility: int


class ResearchRequestedData(StrictModel):
    round: int
    target: str
    missing: str = Field(max_length=300)
    suggested_queries: list[str]
    granted: bool


class ClaimVerdictData(StrictModel):
    claim_id: str
    verdict: Verdict
    verdict_basis: VerdictBasis
    confidence: float
    floor_applied: bool
    rule_agrees: bool | None
    error_flag: ErrorFlag | None


class BudgetWarningData(StrictModel):
    dimension: Literal["llm_calls", "tokens", "deadline"]
    used: float
    limit: float


class DegradationData(StrictModel):
    flag: Degradation | ErrorFlag
    detail: str = Field(default="", max_length=200)


class RunFinishedData(StrictModel):
    duration_ms: int
    llm_calls: int
    tool_calls: int
    usage: Usage
    estimated_cost_usd: float


class RunErrorData(StrictModel):
    error: RequestErrorCode
    detail: str = Field(max_length=200)


class AgentRunSummary(StrictModel):  # DESIGN §7.3
    agent: AgentName
    claim_id: str | None
    round: int = 1
    status: Literal["completed", "forced", "defaulted", "skipped"]
    turns: int
    tool_calls: int
    usage: Usage
    duration_ms: int
    model: str
    failure_reason: str | None = None


class TraceSummary(StrictModel):  # DESIGN §7.3 — contains no free text
    llm_calls: int
    tool_calls: int
    usage: Usage
    estimated_cost_usd: float
    agent_runs: list[AgentRunSummary]
    event_count: int
    degradations: list[str] = []
    models: dict[str, str]
