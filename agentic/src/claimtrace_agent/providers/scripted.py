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

Demo scripts (DESIGN §15.2 offline demo, §0 wp7.7): a fixture that is a JSON object
`{"format": "claimtrace-demo-script/1", "demos": [{"name", "text", "steps": [...]}, ...]}` loads
as a `DemoScriptedProvider`. Each request (by `metadata.request_id`) is bound to the demo whose
`text` appears in the extractor's input (longest match wins) and gets a fresh copy of that demo's
steps, so a long-running demo server can serve the same texts repeatedly and concurrently. Text
that matches no demo gets an empty extraction (→ `no_claims`).
"""

import asyncio
import itertools
import json
from collections import OrderedDict
from collections.abc import Callable
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, field_serializer, field_validator, model_validator

from claimtrace_agent.models.common import AgentName
from claimtrace_agent.models.llm import (
    ChatRequest,
    ChatResponse,
    StopReason,
    ToolCall,
    Usage,
    UserMessage,
)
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
        # §0 AUDIT-COR-M-4 — always yield (sleep(0) included) so asyncio timeouts can fire inside
        # a scripted call, exactly as they would around real network I/O.
        await asyncio.sleep(max(0.0, step.delay_s))
        if step.error is not None:
            raise step.error
        assert step.response is not None  # noqa: S101 — guaranteed by ScriptStep validator
        return step.response.model_copy(deep=True)

    # DESIGN §5.1
    async def aclose(self) -> None:
        return None

    # DESIGN §5.7 — JSON list of ScriptStep, or a demo-script object (§0 wp7.7)
    @classmethod
    def from_fixture(cls, path: Path) -> "ScriptedProvider":
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        if isinstance(raw, dict) and raw.get("format") == DEMO_FORMAT:
            return DemoScriptedProvider.from_demo_dict(raw)
        if not isinstance(raw, list):
            raise ValueError(
                f"scripted fixture must be a JSON list of ScriptStep objects or a {DEMO_FORMAT!r} object"
            )
        return cls([ScriptStep.model_validate(item) for item in raw])


DEMO_FORMAT = "claimtrace-demo-script/1"
_MAX_TRACKED_REQUESTS = 256


class DemoScript(BaseModel):  # DESIGN §15.2, §0 wp7.7
    model_config = ConfigDict(extra="forbid")

    name: str
    text: str
    steps: list[ScriptStep]


def _norm(text: str) -> str:
    return " ".join(text.lower().split())


def _request_text(request: ChatRequest) -> str:
    parts: list[str] = []
    for message in request.messages:
        if isinstance(message, UserMessage) and message.content:
            parts.append(message.content)
    return "\n".join(parts)


class DemoScriptedProvider(ScriptedProvider):  # DESIGN §15.2, §0 wp7.7
    """Replays one demo script per request: reusable, concurrency-safe, no network."""

    def __init__(self, demos: list[DemoScript], *, model: str = SCRIPTED_MODEL) -> None:
        super().__init__([], model=model)
        # longest text first, so a demo whose text contains another demo's text wins
        self.demos = sorted(demos, key=lambda d: len(d.text), reverse=True)
        self._runs: OrderedDict[str, tuple[list[ScriptStep], list[bool]]] = OrderedDict()

    @classmethod
    def from_demo_dict(cls, raw: dict[str, Any]) -> "DemoScriptedProvider":
        return cls([DemoScript.model_validate(d) for d in raw.get("demos", [])])

    def demo_for(self, text: str) -> DemoScript | None:
        haystack = _norm(text)
        for demo in self.demos:
            if _norm(demo.text) in haystack:
                return demo
        return None

    def _bind(self, request: ChatRequest) -> tuple[list[ScriptStep], list[bool]] | None:
        rid = request.metadata.request_id
        run = self._runs.get(rid)
        if run is not None:
            return run
        if request.metadata.agent != AgentName.CLAIM_EXTRACTOR:
            return None
        demo = self.demo_for(_request_text(request))
        steps = list(demo.steps) if demo is not None else []
        run = (steps, [False] * len(steps))
        self._runs[rid] = run
        while len(self._runs) > _MAX_TRACKED_REQUESTS:
            self._runs.popitem(last=False)
        return run

    # DESIGN §5.7 — same matching rules as ScriptedProvider, per request
    async def complete(self, request: ChatRequest) -> ChatResponse:
        self.requests.append(request.model_copy(deep=True))
        if len(self.requests) > _MAX_TRACKED_REQUESTS * 8:
            del self.requests[: len(self.requests) // 2]
        run = self._bind(request)
        step: ScriptStep | None = None
        if run is not None:
            steps, consumed = run
            for i, candidate in enumerate(steps):
                if not consumed[i] and candidate.matches(request):
                    consumed[i] = True
                    step = candidate
                    break
        if step is None:
            if request.metadata.agent == AgentName.CLAIM_EXTRACTOR:
                # unknown text: nothing checkable in the offline demo
                return tool_call_response("submit_claims", {"claims": []})
            raise ProviderError(
                ProviderErrorKind.UNAVAILABLE,
                "the offline demo script has no step for this request",
                provider="scripted",
                model=self.model,
            )
        # §0 AUDIT-COR-M-4 — always yield (sleep(0) included) so asyncio timeouts can fire inside
        # a scripted call, exactly as they would around real network I/O.
        await asyncio.sleep(max(0.0, step.delay_s))
        if step.error is not None:
            raise step.error
        assert step.response is not None  # noqa: S101 — guaranteed by ScriptStep validator
        return step.response.model_copy(deep=True)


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
