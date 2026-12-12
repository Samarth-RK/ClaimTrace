"""OpenAICompatProvider (DESIGN §5.5): Groq / OpenAI / OpenRouter / Ollama via a configurable
base_url. The ONLY module that imports `openai`."""

import asyncio
import json
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

import openai

from claimtrace_agent.config import Settings
from claimtrace_agent.errors import ConfigError
from claimtrace_agent.models.common import ModelTier
from claimtrace_agent.models.llm import (
    ChatRequest,
    ChatResponse,
    StopReason,
    ToolCall,
    ToolChoice,
    Usage,
    UserMessage,
)
from claimtrace_agent.providers.base import ProviderCapabilities, ProviderError, ProviderErrorKind
from claimtrace_agent.providers.ratelimit import ProviderLimiter, retry_with_backoff

logger = logging.getLogger(__name__)

ERROR_PREFIX = "ERROR: "
_QUOTA_MARKERS = ("per day", "tpd", "rpd")


def _get(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _retry_after(exc: Exception) -> float | None:
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None)
    if headers is None:
        return None
    raw = headers.get("retry-after")
    try:
        return float(raw) if raw is not None else None
    except (TypeError, ValueError):
        return None


def _body_text(exc: Exception) -> str:
    body = getattr(exc, "body", None)
    try:
        return json.dumps(body) if body is not None else ""
    except (TypeError, ValueError):
        return str(body)


class OpenAICompatProvider:  # DESIGN §5.5
    name = "openai_compat"

    # DESIGN §5.5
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
        self.capabilities = ProviderCapabilities(
            forced_tool_choice=settings.openai_compat_forced_tool_choice,
            parallel_tool_calls=settings.openai_compat_parallel_tool_calls,
            prompt_caching=False,
            sends_temperature=settings.openai_compat_send_temperature,
            max_output_tokens_cap=8192,
        )
        if client is None:
            if settings.openai_compat_api_key is None:
                raise ConfigError(
                    "OPENAI_COMPAT_API_KEY (or GROQ_API_KEY) is not set; "
                    "the openai_compat provider cannot start"
                )
            client = openai.AsyncOpenAI(
                api_key=settings.openai_compat_api_key.get_secret_value(),
                base_url=settings.openai_compat_base_url,
                max_retries=0,
                timeout=settings.llm_request_timeout_s,
            )
        self._client = client
        self._limiter = limiter or ProviderLimiter(
            rpm=settings.llm_rpm_limit, max_concurrency=settings.llm_max_concurrency
        )
        self._sleep = sleep
        self._downgrade_logged = False

    # ---- request translation (DESIGN §5.5) ----

    def _messages(self, request: ChatRequest) -> list[dict[str, Any]]:
        wire: list[dict[str, Any]] = [{"role": "system", "content": request.system}]
        for msg in request.messages:
            if isinstance(msg, UserMessage):
                for r in msg.tool_results:
                    wire.append(
                        {
                            "role": "tool",
                            "tool_call_id": r.tool_call_id,
                            "content": (ERROR_PREFIX + r.content) if r.is_error else r.content,
                        }
                    )
                if msg.content:
                    wire.append({"role": "user", "content": msg.content})
            else:
                entry: dict[str, Any] = {"role": "assistant", "content": msg.text}
                if msg.tool_calls:
                    entry["tool_calls"] = [
                        {
                            "id": c.id,
                            "type": "function",
                            "function": {
                                "name": c.name,
                                # unparseable originals are re-sent as {} (valid JSON) so
                                # the history itself never triggers a 400
                                "arguments": json.dumps(c.arguments),
                            },
                        }
                        for c in msg.tool_calls
                    ]
                elif not msg.text:
                    entry["content"] = ""
                wire.append(entry)
        return wire

    def _tools(self, request: ChatRequest) -> list[dict[str, Any]]:
        strict = {"strict": True} if self.settings.openai_compat_strict_tools else {}
        return [
            {
                "type": "function",
                "function": {
                    "name": t.name,
                    "description": t.description,
                    "parameters": t.input_schema,
                    **strict,
                },
            }
            for t in request.tools
        ]

    def _tool_choice(self, choice: ToolChoice) -> tuple[Any, bool]:
        mode = choice.mode
        if mode in ("required", "tool") and not self.capabilities.forced_tool_choice:
            return "auto", True
        if mode == "tool":
            return {"type": "function", "function": {"name": choice.tool_name}}, False
        return mode, False

    # DESIGN §5.5 — returns (params, downgraded)
    def build_params(self, request: ChatRequest) -> tuple[dict[str, Any], bool]:
        params: dict[str, Any] = {
            "model": self.model,
            "messages": self._messages(request),
            "max_tokens": min(request.max_output_tokens, self.capabilities.max_output_tokens_cap),
        }
        downgraded = False
        if request.tools:
            params["tools"] = self._tools(request)
            params["tool_choice"], downgraded = self._tool_choice(request.tool_choice)
            if self.settings.openai_compat_parallel_tool_calls:
                params["parallel_tool_calls"] = request.parallel_tool_calls
        if request.temperature is not None and self.settings.openai_compat_send_temperature:
            params["temperature"] = request.temperature
        return params, downgraded

    # DESIGN §5.5 — SDK exception → ProviderErrorKind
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
        if isinstance(exc, openai.RateLimitError):
            retry = _retry_after(exc)
            text = (str(exc) + " " + _body_text(exc)).lower()
            over_wait = retry is not None and retry > self.settings.llm_max_retry_wait_s
            if over_wait or any(m in text for m in _QUOTA_MARKERS):
                return err(ProviderErrorKind.QUOTA, status, retry)
            return err(ProviderErrorKind.RATE_LIMITED, status, retry)
        if isinstance(exc, openai.BadRequestError):
            code = getattr(exc, "code", None)
            if code == "tool_use_failed" or "tool_use_failed" in _body_text(exc):
                return err(ProviderErrorKind.MALFORMED_TOOL_CALL, status)
            return err(ProviderErrorKind.BAD_REQUEST, status)
        if isinstance(exc, openai.AuthenticationError | openai.PermissionDeniedError):
            return err(ProviderErrorKind.AUTH, status)
        if isinstance(exc, openai.APITimeoutError):
            return err(ProviderErrorKind.TIMEOUT)
        if isinstance(exc, openai.APIConnectionError):
            return err(ProviderErrorKind.UNAVAILABLE)
        if isinstance(exc, openai.APIStatusError):
            if status == 408:
                return err(ProviderErrorKind.TIMEOUT, status)
            if status is not None and status >= 500:
                return err(ProviderErrorKind.UNAVAILABLE, status)
            return err(ProviderErrorKind.BAD_REQUEST, status)
        return err(ProviderErrorKind.BAD_REQUEST)

    async def _send(self, params: dict[str, Any]) -> Any:
        return await retry_with_backoff(
            lambda: self._limiter.run(lambda: self._client.chat.completions.create(**params)),
            max_retries=self.settings.llm_max_retries,
            max_wait_s=self.settings.llm_max_retry_wait_s,
            classify=self.classify,
            sleep=self._sleep,
        )

    # DESIGN §5.1 / §5.5
    async def complete(self, request: ChatRequest) -> ChatResponse:
        params, downgraded = self.build_params(request)
        start = time.monotonic()
        try:
            completion = await self._send(params)
        except ProviderError as exc:
            forced = request.tools and request.tool_choice.mode in ("required", "tool")
            if not (
                forced
                and not downgraded
                and exc.kind == ProviderErrorKind.BAD_REQUEST
                and "tool_choice" in exc.message
            ):
                raise
            # DESIGN R4 — the model rejects forced tool_choice: flip capability, retry once with auto
            self.capabilities = self.capabilities.model_copy(update={"forced_tool_choice": False})
            if not self._downgrade_logged:
                self._downgrade_logged = True
                logger.warning(
                    "forced_tool_choice_disabled", extra={"provider": self.name, "model": self.model}
                )
            params, downgraded = self.build_params(request)
            completion = await self._send(params)
        latency_ms = int((time.monotonic() - start) * 1000)
        return self.translate_response(completion, latency_ms=latency_ms, downgraded=downgraded)

    # DESIGN §5.5 — response translation
    def translate_response(self, completion: Any, *, latency_ms: int, downgraded: bool) -> ChatResponse:
        choices = _get(completion, "choices", None) or []
        choice = choices[0] if choices else None
        message = _get(choice, "message", None)
        calls: list[ToolCall] = []
        for raw in _get(message, "tool_calls", None) or []:
            fn = _get(raw, "function", None)
            name = str(_get(fn, "name", ""))
            args_text = _get(fn, "arguments", None)
            call_id = str(_get(raw, "id", None) or f"call_{uuid.uuid4().hex[:12]}")
            if isinstance(args_text, dict):
                calls.append(ToolCall(id=call_id, name=name, arguments=args_text))
                continue
            text = args_text if isinstance(args_text, str) else ""
            try:
                parsed = json.loads(text) if text.strip() else {}
                if not isinstance(parsed, dict):
                    raise ValueError("tool arguments must be a JSON object")
                calls.append(ToolCall(id=call_id, name=name, arguments=parsed, raw_arguments=text))
            except ValueError as exc:
                calls.append(
                    ToolCall(
                        id=call_id, name=name, arguments={}, raw_arguments=text, parse_error=str(exc)[:300]
                    )
                )
        finish = str(_get(choice, "finish_reason", "") or "")
        if finish == "stop":
            stop = StopReason.TOOL_USE if calls else StopReason.END_TURN
        elif finish == "tool_calls":
            stop = StopReason.TOOL_USE
        elif finish == "length":
            stop = StopReason.MAX_TOKENS
        elif finish == "content_filter":
            stop = StopReason.REFUSAL
        else:
            stop = StopReason.OTHER
        usage_obj = _get(completion, "usage", None)
        usage = Usage(
            input_tokens=int(_get(usage_obj, "prompt_tokens", 0) or 0),
            output_tokens=int(_get(usage_obj, "completion_tokens", 0) or 0),
        )
        content = _get(message, "content", None)
        return ChatResponse(
            text=content if isinstance(content, str) and content else None,
            tool_calls=calls,
            stop_reason=stop,
            usage=usage,
            provider=self.name,
            model=self.model,
            latency_ms=latency_ms,
            provider_state=None,
            forced_choice_downgraded=downgraded,
        )

    # DESIGN §5.1
    async def aclose(self) -> None:
        close = getattr(self._client, "close", None)
        if close is not None:
            result = close()
            if asyncio.iscoroutine(result):
                await result
