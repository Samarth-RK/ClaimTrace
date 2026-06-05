# §NFR-7, §NFR-8a — Provider-agnostic LLM call with retry and JSON parsing.
# Agents never call provider.generate() directly — they call this function.
import asyncio
import json
import logging
import re

from app.models import LLMMessage, LLMProvider, LLMResponse, LLMRole

logger = logging.getLogger(__name__)

_FENCE_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)```", re.DOTALL)


class LLMParseError(Exception):
    """Raised when JSON parsing fails after the single allowed retry (NFR-7)."""


def _strip_fences(text: str) -> str:
    m = _FENCE_RE.search(text)
    if m:
        return m.group(1).strip()
    return text.strip()


async def call_llm_with_retry(
    provider: LLMProvider,
    messages: list[LLMMessage],
    temperature: float = 0.0,
    max_tokens: int = 1024,
    parse_json: bool = False,
) -> LLMResponse:
    """Call the provider with one retry on failure.

    - Provider exception (429/5xx): retry after 250 ms at temperature=0 (NFR-8a).
    - JSON parse failure: retry at temperature=0 with a stricter suffix (NFR-7).
    - Second failure: raise LLMParseError (caller degrades claim to UNVERIFIABLE).
    """
    _STRICT_SUFFIX = LLMMessage(
        role=LLMRole.USER,
        content="Return valid JSON only. No markdown fences, no explanation.",
    )

    for attempt in range(2):
        actual_temp = 0.0 if attempt > 0 else temperature
        actual_msgs = (
            list(messages) + [_STRICT_SUFFIX]
            if attempt > 0 and parse_json
            else messages
        )

        try:
            response = await provider.generate(
                actual_msgs,
                temperature=actual_temp,
                max_tokens=max_tokens,
                json_mode=parse_json,
            )
        except Exception as exc:
            if attempt == 0:
                logger.warning(
                    "LLM provider error on attempt 1, retrying: %s", type(exc).__name__
                )
                await asyncio.sleep(0.25)  # 250 ms backoff (NFR-8a)
                continue
            raise

        if not parse_json:
            return response

        stripped = _strip_fences(response.content)
        try:
            json.loads(stripped)
        except json.JSONDecodeError as exc:
            if attempt == 0:
                logger.warning(
                    "JSON parse failed on attempt 1, retrying at temperature=0"
                )
                continue
            raise LLMParseError(f"JSON parse failed after retry: {exc}") from exc

        return LLMResponse(
            content=stripped,
            provider=response.provider,
            model=response.model,
            input_tokens=response.input_tokens,
            output_tokens=response.output_tokens,
        )

    raise LLMParseError("call_llm_with_retry exhausted all attempts")
