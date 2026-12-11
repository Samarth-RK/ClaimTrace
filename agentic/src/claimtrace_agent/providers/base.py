"""ChatProvider protocol, capabilities and ProviderError (DESIGN §5.1)."""

from enum import StrEnum
from typing import Protocol, runtime_checkable

from pydantic import BaseModel

from claimtrace_agent.models.llm import ChatRequest, ChatResponse


class ProviderCapabilities(BaseModel):  # DESIGN §5.1
    forced_tool_choice: bool
    parallel_tool_calls: bool
    prompt_caching: bool
    sends_temperature: bool
    max_output_tokens_cap: int


@runtime_checkable
class ChatProvider(Protocol):  # DESIGN §5.1
    name: str
    model: str
    capabilities: ProviderCapabilities

    async def complete(self, request: ChatRequest) -> ChatResponse:
        """One model turn. Safe for concurrent use. Applies rate limiting, concurrency limit
        and retry policy (§5.6). Raises ProviderError on failure after retries. Never raises
        for a refusal (returns stop_reason=REFUSAL). Never edits request.messages."""
        ...

    async def aclose(self) -> None: ...


class ProviderErrorKind(StrEnum):  # DESIGN §5.1
    RATE_LIMITED = "rate_limited"
    QUOTA = "quota"
    UNAVAILABLE = "unavailable"
    TIMEOUT = "timeout"
    BAD_REQUEST = "bad_request"
    MALFORMED_TOOL_CALL = "malformed_tool_call"
    AUTH = "auth"


class ProviderError(Exception):  # DESIGN §5.1
    # DESIGN §5.1
    def __init__(
        self,
        kind: ProviderErrorKind,
        message: str,
        *,
        status: int | None = None,
        retry_after_s: float | None = None,
        provider: str = "",
        model: str = "",
    ) -> None:
        super().__init__(f"{kind.value}: {message}")
        self.kind = kind
        self.message = message
        self.status = status
        self.retry_after_s = retry_after_s
        self.provider = provider
        self.model = model

    # DESIGN §5.1 — True only for MALFORMED_TOOL_CALL
    @property
    def retryable_by_runtime(self) -> bool:
        return self.kind == ProviderErrorKind.MALFORMED_TOOL_CALL

    def __repr__(self) -> str:
        return f"ProviderError(kind={self.kind.value!r}, status={self.status!r}, provider={self.provider!r})"
