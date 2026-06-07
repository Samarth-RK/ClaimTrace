# §7.10 — GeminiProvider: full implementation of the LLMProvider protocol.
# google.generativeai imported ONLY here — NFR-13a enforced by import-linter.
import asyncio
import logging
import os
import time

import google.generativeai as genai  # noqa: PLC0415 — only provider import allowed here

from app.models import LLMMessage, LLMResponse, LLMRole

logger = logging.getLogger(__name__)


def _rpm_limit() -> int:
    """Gemini free-tier requests-per-minute ceiling for the client-side token
    bucket. gemini-2.5-flash free tier is ~10 RPM (gemini-2.0-flash was ~15);
    override via GEMINI_RPM_LIMIT (raise it on paid tiers or for
    gemini-2.5-flash-lite, which allows more). Never raises."""
    try:
        return max(1, int(os.getenv("GEMINI_RPM_LIMIT", "10")))
    except ValueError:
        return 10


class _TokenBucket:
    """Sliding-window rate limiter to stay within Gemini free-tier RPM quota."""

    def __init__(self, rpm: int = 10) -> None:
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
                # Release lock before sleeping so other coroutines can check
                wait = self._window - (now - self._timestamps[0]) + 0.05
            logger.debug("Gemini rate limit reached; waiting %.2fs", wait)
            await asyncio.sleep(wait)


class GeminiProvider:
    """Gemini 2.5 Flash provider (default free-tier LLM)."""

    name = "gemini"

    def __init__(self) -> None:
        api_key = os.getenv("GEMINI_API_KEY", "")
        genai.configure(api_key=api_key)
        self._model_name: str = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
        self._bucket = _TokenBucket(rpm=_rpm_limit())

    async def generate(
        self,
        messages: list[LLMMessage],
        *,
        temperature: float,
        max_tokens: int,
        json_mode: bool = False,
    ) -> LLMResponse:
        """Convert list[LLMMessage] to Gemini format and call the API asynchronously."""
        await self._bucket.acquire()

        # Split system instruction from user/model turns
        system_instruction: str | None = None
        contents: list[dict] = []

        for msg in messages:
            if msg.role == LLMRole.SYSTEM:
                system_instruction = msg.content
            else:
                contents.append({"role": "user", "parts": [{"text": msg.content}]})

        # Build generation config
        gen_config_kwargs: dict = {
            "temperature": temperature,
            "max_output_tokens": max_tokens,
        }
        if json_mode:
            gen_config_kwargs["response_mime_type"] = "application/json"

        model = genai.GenerativeModel(
            model_name=self._model_name,
            system_instruction=system_instruction,
            generation_config=genai.GenerationConfig(**gen_config_kwargs),
        )

        response = await model.generate_content_async(contents)

        text: str = response.text or ""
        usage = response.usage_metadata
        input_tokens: int = getattr(usage, "prompt_token_count", 0) or 0
        output_tokens: int = getattr(usage, "candidates_token_count", 0) or 0

        return LLMResponse(
            content=text,
            provider=self.name,
            model=self._model_name,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )
