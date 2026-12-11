"""AgentSpec / AgentContext / AgentResult / AgentFailure (DESIGN §6.3)."""

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Generic, TypeVar

from pydantic import BaseModel, Field

from claimtrace_agent.models.common import AgentName, ErrorFlag, ModelTier
from claimtrace_agent.models.llm import Usage
from claimtrace_agent.providers.base import ChatProvider
from claimtrace_agent.runtime.budget import RequestBudget
from claimtrace_agent.runtime.tool import Tool
from claimtrace_agent.tracing import TraceEmitter

OutT = TypeVar("OutT")


@dataclass(frozen=True)
class AgentSpec(Generic[OutT]):  # DESIGN §6.3
    name: AgentName
    system_prompt: str
    tools: tuple[Tool[Any], ...]
    tier: ModelTier
    max_turns: int
    timeout_s: float
    max_output_tokens: int
    max_tool_calls: int
    final_tool: str
    temperature: float | None = None
    max_parallel_tools: int = 4
    max_nudges: int = 2
    max_forced_attempts: int = 2
    prompt_version: str = ""


@dataclass
class AgentContext:  # DESIGN §6.3
    request_id: str
    claim_id: str | None
    provider: ChatProvider
    budget: RequestBudget
    trace: TraceEmitter
    scratch: Any = None
    round: int = 1  # DESIGN §0 WP1 amendment — research round, copied into AgentStartedData


class AgentFailureReason(StrEnum):  # DESIGN §6.3
    TIMEOUT = "timeout"
    TURN_CAP = "turn_cap"
    TOOL_CALL_CAP = "tool_call_cap"
    BUDGET_EXHAUSTED = "budget_exhausted"
    PROVIDER_ERROR = "provider_error"
    REFUSAL = "refusal"
    VALIDATION_EXHAUSTED = "validation_exhausted"
    PARSE_EXHAUSTED = "parse_exhausted"
    INTERNAL_ERROR = "internal_error"


class AgentFailure(BaseModel):  # DESIGN §6.3
    reason: AgentFailureReason
    detail: str = Field(default="", max_length=300)
    error_flag: ErrorFlag


class AgentRunStatus(StrEnum):  # DESIGN §6.3
    COMPLETED = "completed"
    FORCED = "forced"
    DEFAULTED = "defaulted"


@dataclass
class AgentResult(Generic[OutT]):  # DESIGN §6.3
    output: OutT
    status: AgentRunStatus
    failure: AgentFailure | None
    terminal_tool: str | None
    turns: int
    tool_calls: int
    usage: Usage
    duration_ms: int
    consistency_warnings: list[str] = field(default_factory=list)
