"""Minimal agent runtime (DESIGN §6). Re-exports the public runtime API."""

from claimtrace_agent.runtime.agent import (
    AgentContext,
    AgentFailure,
    AgentFailureReason,
    AgentResult,
    AgentRunStatus,
    AgentSpec,
)
from claimtrace_agent.runtime.budget import RequestBudget
from claimtrace_agent.runtime.loop import FINAL_INSTRUCTION, MALFORMED_NUDGE, NUDGE, failure_flag, run_agent
from claimtrace_agent.runtime.schema import to_tool_schema
from claimtrace_agent.runtime.tool import (
    TOOL_RESULT_MAX_CHARS,
    Tool,
    ToolContext,
    ToolOutput,
    ToolValidationError,
)

__all__ = [
    "FINAL_INSTRUCTION",
    "MALFORMED_NUDGE",
    "NUDGE",
    "TOOL_RESULT_MAX_CHARS",
    "AgentContext",
    "AgentFailure",
    "AgentFailureReason",
    "AgentResult",
    "AgentRunStatus",
    "AgentSpec",
    "RequestBudget",
    "Tool",
    "ToolContext",
    "ToolOutput",
    "ToolValidationError",
    "failure_flag",
    "run_agent",
    "to_tool_schema",
]
