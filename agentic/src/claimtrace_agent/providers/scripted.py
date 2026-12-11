"""ScriptedProvider (DESIGN §5.7): deterministic provider for tests and the offline demo.

A script is a list of `ScriptStep`s. Each request pops the FIRST unconsumed step whose
matchers (agent, claim_id) match `request.metadata`. Example:

    provider = ScriptedProvider([
        ScriptStep(match_agent=AgentName.RESEARCHER,
                   response=tool_call_response("web_search", {"query": "...", "purpose": "counter"})),
        ScriptStep(match_agent=AgentName.RESEARCHER, match_claim_id="c1",
                   response=tool_call_response("submit_evidence", {...})),
        ScriptStep(error=ProviderError(ProviderErrorKind.UNAVAILABLE, "boom")),
    ])

JSON fixtures (`from_fixture`) hold the same list; an `error` is written as
`{"kind": "unavailable", "message": "boom", "status": 503}`.
"""

import asyncio
import itertools
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, field_serializer, field_validator, model_validator

from claimtrace_agent.models.common import AgentName
from claimtrace_agent.models.llm import ChatRequest, ChatResponse, StopReason, ToolCall, Usage
from claimtrace_agent.providers.base import ProviderCapabilities, ProviderError, ProviderErrorKind

SCRIPTED_MODEL = "scripted-1"

_call_ids = itertools.count(1)


def _next_call_id() -> str:
    return f"call_{next(_call_ids):05d}"


def default_scripted_capabilities() -> ProviderCapabilities:
    # DESIGN §5.7 — all True except prompt_caching; cap 100000
    return ProviderCapabilities(
        forced_tool_choice=True,
        parallel_tool_calls=True,
        prompt_caching=False,
        sends_temperature=True,
        max_output_tokens_cap=100000,
    )


class ScriptStep(BaseModel):  # DESIGN §5.7
    model_config = ConfigDict(arbitrary_types_allowed=True, extra="forbid")

    match_agent: AgentName | None = None
    match_claim_id: str | None = None
    response: ChatResponse | None = None
    error: ProviderError | None = None
    delay_s: float = 0.0

    # DESIGN §5.7 — JSON fixtures express errors as {"kind", "message", "status"?, "retry_after_s"?}
    @field_validator("error", mode="before")
    @classmethod
    def _error_from_dict(cls, value: Any) -> Any:
        if isinstance(value, dict):
            return ProviderError(
                ProviderErrorKind(value["kind"]),
                str(value.get("message", "scripted error")),
                status=value.get("status"),
                retry_after_s=value.get("retry_after_s"),
                provider="scripted",
                model=SCRIPTED_MODEL,
            )
        return value

    @field_serializer("error")
    def _error_to_dict(self, value: ProviderError | None) -> dict[str, Any] | None:
        if value is None:
            return None
        return {
            "kind": value.kind.value,
            "message": value.message,
            "status": value.status,
            "retry_after_s": value.retry_after_s,
        }

    # DESIGN §5.7 — exactly one of response / error
    @model_validator(mode="after")
    def _exactly_one(self) -> "ScriptStep":
        if (self.response is None) == (self.error is None):
            raise ValueError("ScriptStep needs exactly one of response / error")
        return self

    def matches(self, request: ChatRequest) -> bool:
        meta = request.metadata
        if self.match_agent is not None and self.match_agent != meta.agent:
            return False
        return self.match_claim_id is None or self.match_claim_id == meta.claim_id


class ScriptedProvider:  # DESIGN §5.7
    name = "scripted"

    # DESIGN §5.7
    def __init__(
        self,
        steps: list[ScriptStep] | None = None,
        *,
        model: str = SCRIPTED_MODEL,
        capabilities: ProviderCapabilities | None = None,
        responder: Callable[[ChatRequest], ChatResponse] | None = None,
    ) -> None:
        self.model = model
        self.capabilities = capabilities or default_scripted_capabilities()
        self.responder = responder
        self.requests: list[ChatRequest] = []
        self._steps: list[ScriptStep] = list(steps or [])
        self._consumed: list[bool] = [False] * len(self._steps)

    # DESIGN §5.7 — append steps after construction
    def add_steps(self, *steps: ScriptStep) -> None:
        self._steps.extend(steps)
        self._consumed.extend([False] * len(steps))

    # DESIGN §5.7 — steps not yet consumed (tests assert the script was fully used)
    @property
    def remaining(self) -> list[ScriptStep]:
        return [s for s, used in zip(self._steps, self._consumed, strict=True) if not used]

    # DESIGN §5.7
    async def complete(self, request: ChatRequest) -> ChatResponse:
        self.requests.append(request.model_copy(deep=True))
        step: ScriptStep | None = None
        for i, candidate in enumerate(self._steps):
            if not self._consumed[i] and candidate.matches(request):
                self._consumed[i] = True
                step = candidate
                break
        if step is None:
            if self.responder is not None:
                return self.responder(request)
            raise AssertionError(
                f"script exhausted for agent={request.metadata.agent.value} claim={request.metadata.claim_id}"
            )
        if step.delay_s > 0:
            await asyncio.sleep(step.delay_s)
        if step.error is not None:
            raise step.error
        assert step.response is not None  # noqa: S101 — guaranteed by ScriptStep validator
        return step.response.model_copy(deep=True)

    # DESIGN §5.1
    async def aclose(self) -> None:
        return None

    # DESIGN §5.7 — JSON list of ScriptStep
    @classmethod
    def from_fixture(cls, path: Path) -> "ScriptedProvider":
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(raw, list):
            raise ValueError("scripted fixture must be a JSON list of ScriptStep objects")
        return cls([ScriptStep.model_validate(item) for item in raw])


# ---- helpers (module-level, DESIGN §5.7) ----


def tool_call_response(
    name: str,
    args: dict[str, Any],
    *,
    call_id: str | None = None,
    usage: Usage | None = None,
) -> ChatResponse:
    return ChatResponse(
        tool_calls=[ToolCall(id=call_id or _next_call_id(), name=name, arguments=args)],
        stop_reason=StopReason.TOOL_USE,
        usage=usage or Usage(input_tokens=100, output_tokens=20),
        provider="scripted",
        model=SCRIPTED_MODEL,
    )


def multi_tool_response(calls: list[tuple[str, dict[str, Any]]]) -> ChatResponse:
    return ChatResponse(
        tool_calls=[ToolCall(id=_next_call_id(), name=n, arguments=a) for n, a in calls],
        stop_reason=StopReason.TOOL_USE,
        usage=Usage(input_tokens=100, output_tokens=20 * max(1, len(calls))),
        provider="scripted",
        model=SCRIPTED_MODEL,
    )


def text_response(text: str) -> ChatResponse:
    return ChatResponse(
        text=text,
        stop_reason=StopReason.END_TURN,
        usage=Usage(input_tokens=100, output_tokens=20),
        provider="scripted",
        model=SCRIPTED_MODEL,
    )
