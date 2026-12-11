"""Provider-neutral chat models (DESIGN §7.2). Providers translate these; nothing outside
`providers/` knows vendor formats."""

from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import Field, model_validator

from claimtrace_agent.models.common import AgentName, ModelTier, StrictModel


class ToolCall(StrictModel):  # DESIGN §7.2
    id: str = Field(min_length=1)
    name: str
    arguments: dict[str, Any] = {}
    raw_arguments: str | None = None
    parse_error: str | None = None


class ToolResult(StrictModel):  # DESIGN §7.2
    tool_call_id: str
    name: str
    content: str
    is_error: bool = False


class ProviderState(StrictModel):  # DESIGN §7.2 — opaque, echoed verbatim to same provider+model
    provider: str
    model: str
    blocks: list[dict[str, Any]]


class UserMessage(StrictModel):  # DESIGN §7.2
    role: Literal["user"] = "user"
    content: str | None = None
    tool_results: list[ToolResult] = []

    # DESIGN §7.2 — at least one of content / tool_results
    @model_validator(mode="after")
    def _non_empty(self) -> "UserMessage":
        if not self.content and not self.tool_results:
            raise ValueError("UserMessage requires content or tool_results")
        return self


class AssistantMessage(StrictModel):  # DESIGN §7.2
    role: Literal["assistant"] = "assistant"
    text: str | None = None
    tool_calls: list[ToolCall] = []
    provider_state: ProviderState | None = None


ChatMessage = Annotated[UserMessage | AssistantMessage, Field(discriminator="role")]


class ToolSpec(StrictModel):  # DESIGN §7.2
    name: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")
    description: str = Field(max_length=1024)
    input_schema: dict[str, Any]
    strict: bool = True


class ToolChoice(StrictModel):  # DESIGN §7.2
    mode: Literal["auto", "none", "required", "tool"] = "auto"
    tool_name: str | None = None

    # DESIGN §7.2 — tool_name required iff mode == "tool"
    @model_validator(mode="after")
    def _tool_name_iff_tool(self) -> "ToolChoice":
        if self.mode == "tool" and not self.tool_name:
            raise ValueError("ToolChoice(mode='tool') requires tool_name")
        if self.mode != "tool" and self.tool_name is not None:
            raise ValueError("tool_name is only allowed with mode='tool'")
        return self


class RequestMeta(StrictModel):  # DESIGN §7.2
    request_id: str
    agent: AgentName
    claim_id: str | None = None
    turn: int = Field(ge=1)


class ChatRequest(StrictModel):  # DESIGN §7.2
    tier: ModelTier
    system: str
    messages: list[ChatMessage] = Field(min_length=1)
    tools: list[ToolSpec] = []
    tool_choice: ToolChoice = ToolChoice()
    max_output_tokens: int = Field(default=4096, ge=1)
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    parallel_tool_calls: bool = True
    cache_prefix: bool = True
    metadata: RequestMeta


class Usage(StrictModel):  # DESIGN §7.2
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0

    # DESIGN §7.2
    def __add__(self, other: "Usage") -> "Usage":
        return Usage(
            input_tokens=self.input_tokens + other.input_tokens,
            output_tokens=self.output_tokens + other.output_tokens,
            cache_read_tokens=self.cache_read_tokens + other.cache_read_tokens,
            cache_write_tokens=self.cache_write_tokens + other.cache_write_tokens,
        )

    # DESIGN §7.2 — input + output + cache_read + cache_write
    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens + self.cache_read_tokens + self.cache_write_tokens


class StopReason(StrEnum):  # DESIGN §7.2
    END_TURN = "end_turn"
    TOOL_USE = "tool_use"
    MAX_TOKENS = "max_tokens"
    REFUSAL = "refusal"
    OTHER = "other"


class ChatResponse(StrictModel):  # DESIGN §7.2
    text: str | None = None
    tool_calls: list[ToolCall] = []
    stop_reason: StopReason
    usage: Usage = Usage()
    provider: str
    model: str
    latency_ms: int = 0
    provider_state: ProviderState | None = None
    forced_choice_downgraded: bool = False
