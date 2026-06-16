# §7.10 — GroqProvider: OpenAI-compatible inference via Groq free tier.
# groq SDK imported ONLY here — NFR-13a enforced by import-linter.
import asyncio
import logging
import os
import time
from typing import cast

from groq import AsyncGroq  # noqa: PLC0415 — only provider import allowed here
from groq.types.chat import ChatCompletionMessageParam

from app.models import LLMMessage, LLMResponse

logger = logging.getLogger(__name__)


def _rpm_limit() -> int:
    try:
        return max(1, int(os.getenv("GROQ_RPM_LIMIT", "30")))
    except ValueError:
        return 30


class _TokenBucket:
    """Sliding-window rate limiter to stay within Groq free-tier RPM quota."""

    def __init__(self, rpm: int = 30) -> None:
        self._rpm = rpm
        self._window = 60.0
        self._timestamps: list[float] = []
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        while True:
            async with self._lock:
                now = time.monotonic()
                self._timestamps = [
                    t for t in self._timestamps if now - t < self._window
                ]
                if len(self._timestamps) < self._rpm:
                    self._timestamps.append(now)
                    return
                wait = self._window - (now - self._timestamps[0]) + 0.05
            logger.debug("Groq rate limit reached; waiting %.2fs", wait)
            await asyncio.sleep(wait)


class GroqProvider:
    """Groq inference provider (OpenAI-compatible API, free tier).

    Default model: llama-3.3-70b-versatile (30 RPM free).
    Override via GROQ_MODEL / GROQ_RPM_LIMIT env vars.
    """

    name = "groq"

    def __init__(self) -> None:
        api_key = os.getenv("GROQ_API_KEY", "")
        self._client = AsyncGroq(api_key=api_key)
        self._model_name: str = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")
        self._bucket = _TokenBucket(rpm=_rpm_limit())

    async def generate(
        self,
        messages: list[LLMMessage],
        *,
        temperature: float,
        max_tokens: int,
        json_mode: bool = False,
    ) -> LLMResponse:
        """Convert list[LLMMessage] to Groq format and call the API asynchronously."""
        await self._bucket.acquire()

        # Groq supports system + user roles natively (OpenAI-compatible).
        # cast: the SDK expects typed ChatCompletionMessageParam TypedDicts;
        # our role/content dicts are structurally compatible.
        groq_messages = cast(
            "list[ChatCompletionMessageParam]",
            [{"role": msg.role.value, "content": msg.content} for msg in messages],
        )

        # Note: Groq's json_object mode forces dict output, breaking agents that
        # expect arrays. Rely on prompt instructions ("Return JSON array only")
        # instead — Llama 3.3 70B follows these reliably without API enforcement.
        response = await self._client.chat.completions.create(
            model=self._model_name,
            messages=groq_messages,
            temperature=temperature,
            max_tokens=max_tokens,
        )

        content = response.choices[0].message.content or ""
        usage = response.usage
        input_tokens: int = getattr(usage, "prompt_tokens", 0) or 0
        output_tokens: int = getattr(usage, "completion_tokens", 0) or 0

        return LLMResponse(
            content=content,
            provider=self.name,
            model=self._model_name,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )
