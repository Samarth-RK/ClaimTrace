"""AnthropicProvider (DESIGN §5.4). The ONLY module that imports `anthropic`."""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

import anthropic

from claimtrace_agent.config import Settings
from claimtrace_agent.errors import ConfigError
from claimtrace_agent.models.common import ModelTier
from claimtrace_agent.models.llm import (
    AssistantMessage,
    ChatRequest,
    ChatResponse,
    ProviderState,
    StopReason,
    ToolCall,
    ToolChoice,
    Usage,
    UserMessage,
)
from claimtrace_agent.providers.base import ProviderCapabilities, ProviderError, ProviderErrorKind
from claimtrace_agent.providers.ratelimit import ProviderLimiter, retry_with_backoff

logger = logging.getLogger(__name__)

SERVER_FALLBACK_BETA = "server-side-fallback-2026-07-01"

_STOP_MAP: dict[str, StopReason] = {
    "end_turn": StopReason.END_TURN,
    "stop_sequence": StopReason.END_TURN,
    "tool_use": StopReason.TOOL_USE,
    "max_tokens": StopReason.MAX_TOKENS,
    "refusal": StopReason.REFUSAL,
}


def _get(obj: Any, name: str, default: Any = None) -> Any:
    # DESIGN §5.4 — SDK objects and plain dicts (fake clients) are read the same way
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _dump_block(block: Any) -> dict[str, Any]:
    # DESIGN §5.4 — provider_state blocks: b.model_dump(mode="json", exclude_none=True)
    if isinstance(block, dict):
        return dict(block)
    dumped: dict[str, Any] = block.model_dump(mode="json", exclude_none=True)
    return dumped


def _retry_after(exc: Exception) -> float | None:
    # DESIGN §5.4 — read the retry-after header of a RateLimitError
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None)
    if headers is None:
        return None
    raw = headers.get("retry-after")
    try:
        return float(raw) if raw is not None else None
    except (TypeError, ValueError):
        return None


class AnthropicProvider:  # DESIGN §5.4
    name = "anthropic"

    # DESIGN §5.4
    def __init__(
        self,
        settings: Settings,
        tier: ModelTier,
        *,
        client: Any | None = None,
        limiter: ProviderLimiter | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        model: str | None = None,
    ) -> None:
        self.settings = settings
        self.tier = tier
        self.model = model or settings.model_for(tier)  # §0 wp8.3 — AGENT_MODEL_* override
        forced = not any(self.model.startswith(p) for p in settings.no_forced_tool_choice_prefixes)
        self.capabilities = ProviderCapabilities(
            forced_tool_choice=forced,
            parallel_tool_calls=True,
            prompt_caching=True,
            sends_temperature=False,
            max_output_tokens_cap=32000,
        )
        if client is None:
            if settings.anthropic_api_key is None:
                raise ConfigError("ANTHROPIC_API_KEY is not set; the anthropic provider cannot start")
            client = anthropic.AsyncAnthropic(
                api_key=settings.anthropic_api_key.get_secret_value(),
                max_retries=0,
                timeout=settings.llm_request_timeout_s,
            )
        self._client = client
        self._limiter = limiter or ProviderLimiter(
            rpm=settings.llm_rpm_limit, max_concurrency=settings.llm_max_concurrency
        )
        self._sleep = sleep
        self._downgrade_logged = False

    # ---- request translation (DESIGN §5.4) ----

    def _caching(self, request: ChatRequest) -> bool:
        return request.cache_prefix and self.settings.anthropic_prompt_caching

    # DESIGN §5.4 — system string or a cached text block
    def _system(self, request: ChatRequest) -> Any:
        if self._caching(request):
            return [{"type": "text", "text": request.system, "cache_control": {"type": "ephemeral"}}]
        return request.system

    # DESIGN §5.4 — tools in AgentSpec order. §0 AUDIT-AGT-F-05: no tools breakpoint — render
    # order is tools → system → messages, so the system breakpoint already covers the tools prefix
    def _tools(self, request: ChatRequest) -> list[dict[str, Any]]:
        tools: list[dict[str, Any]] = [
            {
                "name": t.name,
                "description": t.description,
                "input_schema": t.input_schema,
                "strict": t.strict,
            }
            for t in request.tools
        ]
        return tools

    # DESIGN §5.4 — returns (wire tool_choice, downgraded)
    def _tool_choice(self, choice: ToolChoice, parallel: bool) -> tuple[dict[str, Any], bool]:
        downgraded = False
        mode = choice.mode
        if mode in ("required", "tool") and not self.capabilities.forced_tool_choice:
            mode = "auto"
            downgraded = True
        wire: dict[str, Any]
        if mode == "auto":
            wire = {"type": "auto"}
        elif mode == "none":
            wire = {"type": "none"}
        elif mode == "required":
            wire = {"type": "any"}
        else:
            wire = {"type": "tool", "name": choice.tool_name}
        if not parallel and mode != "none":
            wire["disable_parallel_tool_use"] = True
        return wire, downgraded

    # DESIGN §5.4 — assistant: provider_state blocks verbatim for same provider+model, else rebuilt
    def _assistant_content(self, msg: AssistantMessage) -> list[dict[str, Any]]:
        state = msg.provider_state
        if state is not None and state.provider == self.name and state.model == self.model:
            return [dict(b) for b in state.blocks]
        blocks: list[dict[str, Any]] = []
        if msg.text:
            blocks.append({"type": "text", "text": msg.text})
        for call in msg.tool_calls:
            blocks.append({"type": "tool_use", "id": call.id, "name": call.name, "input": call.arguments})
        if not blocks:
            blocks.append({"type": "text", "text": "(no content)"})
        return blocks

    # DESIGN §5.4 — user: tool_result blocks first, then the text block; consecutive user
    # messages are merged into one wire message (all results of one turn never split)
    def _messages(self, request: ChatRequest) -> list[dict[str, Any]]:
        wire: list[dict[str, Any]] = []
        for msg in request.messages:
            if isinstance(msg, UserMessage):
                content: list[dict[str, Any]] = [
                    {
                        "type": "tool_result",
                        "tool_use_id": r.tool_call_id,
                        "content": r.content,
                        "is_error": r.is_error,
                    }
                    for r in msg.tool_results
                ]
                if msg.content:
                    content.append({"type": "text", "text": msg.content})
                if wire and wire[-1]["role"] == "user":
                    wire[-1]["content"].extend(content)
                else:
                    wire.append({"role": "user", "content": content})
            else:
                wire.append({"role": "assistant", "content": self._assistant_content(msg)})
        # §0 AUDIT-AGT-F-05 — moving breakpoint on the last block of the last message from turn 2
        # on: each later turn reads the whole history written by the previous turn. Turn 1 (one
        # message) is not marked, so single-turn calls pay no cache-write premium.
        if self._caching(request) and len(wire) > 1 and wire[-1]["content"]:
            last = dict(wire[-1]["content"][-1])
            last["cache_control"] = {"type": "ephemeral"}
            wire[-1]["content"][-1] = last
        return wire

    # DESIGN §5.4 — full request params; returns (params, downgraded)
    def build_params(self, request: ChatRequest) -> tuple[dict[str, Any], bool]:
        params: dict[str, Any] = {
            "model": self.model,
            "max_tokens": min(request.max_output_tokens, self.capabilities.max_output_tokens_cap),
            "system": self._system(request),
            "messages": self._messages(request),
            "output_config": {"effort": self.settings.anthropic_effort(self.tier)},
        }
        downgraded = False
        if request.tools:
            params["tools"] = self._tools(request)
            params["tool_choice"], downgraded = self._tool_choice(
                request.tool_choice, request.parallel_tool_calls
            )
        # temperature is never sent (sends_temperature=False); thinking param omitted (adaptive)
        return params, downgraded

    # ---- call ----

    def _uses_server_fallback(self) -> bool:
        return (
            self.settings.anthropic_server_fallback == "default"
            and self.model in self.settings.server_fallback_models
        )

    async def _create(self, params: dict[str, Any]) -> Any:
        if self._uses_server_fallback():
            return await self._client.beta.messages.create(
                **params, betas=[SERVER_FALLBACK_BETA], fallbacks="default"
            )
        return await self._client.messages.create(**params)

    # DESIGN §5.4 — SDK exception → ProviderErrorKind (most specific first)
    def classify(self, exc: Exception) -> ProviderError:
        def err(
            kind: ProviderErrorKind, status: int | None = None, retry: float | None = None
        ) -> ProviderError:
            return ProviderError(
                kind,
                f"{exc.__class__.__name__}: {exc}"[:500],
                status=status,
                retry_after_s=retry,
                provider=self.name,
                model=self.model,
            )

        status = getattr(exc, "status_code", None)
        if isinstance(exc, anthropic.RateLimitError):
            return err(ProviderErrorKind.RATE_LIMITED, status, _retry_after(exc))
        if isinstance(exc, anthropic.AuthenticationError | anthropic.PermissionDeniedError):
            return err(ProviderErrorKind.AUTH, status)
        if isinstance(exc, anthropic.BadRequestError):
            return err(ProviderErrorKind.BAD_REQUEST, status)
        if isinstance(exc, anthropic.APITimeoutError):
            return err(ProviderErrorKind.TIMEOUT)
        if isinstance(exc, anthropic.APIConnectionError):
            return err(ProviderErrorKind.UNAVAILABLE)
        if isinstance(exc, anthropic.APIStatusError):
            if status == 408:
                return err(ProviderErrorKind.TIMEOUT, status)
            if status is not None and (status >= 500 or status == 529):
                return err(ProviderErrorKind.UNAVAILABLE, status)
            if status == 429:
                return err(ProviderErrorKind.RATE_LIMITED, status, _retry_after(exc))
            return err(ProviderErrorKind.BAD_REQUEST, status)
        return err(ProviderErrorKind.BAD_REQUEST)

    async def _send(self, params: dict[str, Any]) -> Any:
        return await retry_with_backoff(
            lambda: self._limiter.run(lambda: self._create(params)),
            max_retries=self.settings.llm_max_retries,
            max_wait_s=self.settings.llm_max_retry_wait_s,
            classify=self.classify,
            sleep=self._sleep,
        )

    # DESIGN §5.1 / §5.4
    async def complete(self, request: ChatRequest) -> ChatResponse:
        params, downgraded = self.build_params(request)
        start = time.monotonic()
        try:
            message = await self._send(params)
        except ProviderError as exc:
            forced = request.tools and request.tool_choice.mode in ("required", "tool")
            if not (
                forced
                and not downgraded
                and exc.kind == ProviderErrorKind.BAD_REQUEST
                and "tool_choice" in exc.message
            ):
                raise
            # DESIGN §5.4 / R4 — model rejects forced tool_choice: flip capability, retry once with auto
            self.capabilities = self.capabilities.model_copy(update={"forced_tool_choice": False})
            if not self._downgrade_logged:
                self._downgrade_logged = True
                logger.warning(
                    "forced_tool_choice_disabled", extra={"provider": self.name, "model": self.model}
                )
            params, downgraded = self.build_params(request)
            message = await self._send(params)
        latency_ms = int((time.monotonic() - start) * 1000)
        return self.translate_response(message, latency_ms=latency_ms, downgraded=downgraded)

    # DESIGN §5.4 — response translation
    def translate_response(self, message: Any, *, latency_ms: int, downgraded: bool) -> ChatResponse:
        content = list(_get(message, "content", None) or [])
        texts: list[str] = []
        calls: list[ToolCall] = []
        for block in content:
            btype = _get(block, "type")
            if btype == "text":
                texts.append(str(_get(block, "text", "")))
            elif btype == "tool_use":
                raw_input = _get(block, "input", None)
                calls.append(
                    ToolCall(
                        id=str(_get(block, "id")),
                        name=str(_get(block, "name")),
                        arguments=dict(raw_input) if isinstance(raw_input, dict) else {},
                    )
                )
        usage_obj = _get(message, "usage", None)
        usage = Usage(
            input_tokens=int(_get(usage_obj, "input_tokens", 0) or 0),
            output_tokens=int(_get(usage_obj, "output_tokens", 0) or 0),
            cache_read_tokens=int(_get(usage_obj, "cache_read_input_tokens", 0) or 0),
            cache_write_tokens=int(_get(usage_obj, "cache_creation_input_tokens", 0) or 0),
        )
        stop = _STOP_MAP.get(str(_get(message, "stop_reason", "")), StopReason.OTHER)
        return ChatResponse(
            text="".join(texts) if texts else None,
            tool_calls=calls,
            stop_reason=stop,
            usage=usage,
            provider=self.name,
            # §0 AUDIT-AGT-F-19 — the model that served the reply (server-side fallback included)
            model=str(_get(message, "model", "") or self.model),
            latency_ms=latency_ms,
            provider_state=ProviderState(
                provider=self.name, model=self.model, blocks=[_dump_block(b) for b in content]
            ),
            forced_choice_downgraded=downgraded,
        )

    # DESIGN §5.1
    async def aclose(self) -> None:
        close = getattr(self._client, "close", None)
        if close is not None:
            result = close()
            if asyncio.iscoroutine(result):
                await result
