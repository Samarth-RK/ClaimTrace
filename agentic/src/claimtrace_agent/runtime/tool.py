"""Tools (DESIGN §6.2): Tool, ToolContext, ToolOutput, ToolValidationError."""

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any, Generic, TypeVar

from pydantic import BaseModel, ConfigDict

from claimtrace_agent.models.common import AgentName
from claimtrace_agent.models.llm import ToolSpec
from claimtrace_agent.runtime.budget import RequestBudget
from claimtrace_agent.runtime.schema import to_tool_schema
from claimtrace_agent.tracing import TraceEmitter

ArgsT = TypeVar("ArgsT", bound=BaseModel)

TOOL_RESULT_MAX_CHARS = 8000
TRUNCATION_MARKER = "…[truncated]"


class ToolOutput(BaseModel):  # DESIGN §6.2
    model_config = ConfigDict(arbitrary_types_allowed=True)

    content: str
    is_error: bool = False
    payload: Any = None
    summary: str = ""
    warnings: list[str] = []


class ToolValidationError(Exception):  # DESIGN §6.2
    """Raised by a handler to reject arguments with a message the model can act on."""


@dataclass(frozen=True)
class ToolContext:  # DESIGN §6.2
    request_id: str
    agent: AgentName
    claim_id: str | None
    turn: int
    trace: TraceEmitter
    scratch: Any
    budget: RequestBudget
    final_turn: bool = False


@dataclass(frozen=True)
class Tool(Generic[ArgsT]):  # DESIGN §6.2
    name: str
    description: str
    args_model: type[ArgsT]
    handler: Callable[[ArgsT, ToolContext], Awaitable[ToolOutput]]
    terminal: bool = False
    deterministic: bool = False
    max_calls: int | None = None
    timeout_s: float = 15.0
    # DESIGN §7.3, §0 wp7.6 — optional extra `args_preview` keys for the tool_call trace event,
    # computed from (raw arguments, scratch). Must return bounded, log-safe values; errors ignored.
    trace_preview: Callable[[Mapping[str, Any], Any], Mapping[str, Any]] | None = None

    # DESIGN §6.2 — ToolSpec(name, description, input_schema=to_tool_schema(args_model), strict=True)
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name=self.name,
            description=self.description,
            input_schema=to_tool_schema(self.args_model),
            strict=True,
        )


# DESIGN §6.2 — model-facing content is capped; the runtime truncates with "…[truncated]"
def truncate_content(content: str, limit: int = TOOL_RESULT_MAX_CHARS) -> str:
    if len(content) <= limit:
        return content
    return content[: limit - len(TRUNCATION_MARKER)] + TRUNCATION_MARKER
