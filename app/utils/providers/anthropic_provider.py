# §7.10, §22.1 — AnthropicProvider stub. Activate by setting LLM_PROVIDER=anthropic.
# anthropic SDK imported ONLY here — NFR-13a enforced by import-linter.
# Complete generate() per §22.1 when switching to paid Anthropic tier.
from app.models import LLMMessage, LLMResponse


class AnthropicProvider:
    """Stub provider for Anthropic Claude. Not active in V1 (free-tier stack uses Gemini)."""

    name = "anthropic"

    async def generate(
        self,
        messages: list[LLMMessage],
        *,
        temperature: float,
        max_tokens: int,
        json_mode: bool = False,
    ) -> LLMResponse:
        import anthropic  # noqa: PLC0415, F401 — only provider import allowed here; unused until §22.1 is implemented

        raise NotImplementedError(
            "AnthropicProvider stub: complete generate() to activate — see §22.1. "
            "The anthropic SDK is importable but the method body is intentionally unimplemented in V1."
        )
