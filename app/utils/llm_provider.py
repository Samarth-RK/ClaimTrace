# §7.10 — LLMProvider factory. Reads LLM_PROVIDER env var; returns the singleton.
# Vendor SDKs are imported only inside the provider modules (NFR-13a).
import os

from app.models import LLMProvider


def get_llm_provider() -> LLMProvider:
    """Return the configured LLM provider instance.

    Reads LLM_PROVIDER (default: "gemini"). Raises ValueError for unknown values.
    Import of the concrete provider is deferred to avoid loading vendor SDKs at
    module import time — only the selected provider's SDK is loaded.
    """
    provider_name = os.getenv("LLM_PROVIDER", "gemini").lower().strip()

    if provider_name == "gemini":
        from app.utils.providers.gemini_provider import GeminiProvider  # noqa: PLC0415

        return GeminiProvider()

    if provider_name == "anthropic":
        from app.utils.providers.anthropic_provider import AnthropicProvider  # noqa: PLC0415

        return AnthropicProvider()

    if provider_name == "groq":
        from app.utils.providers.groq_provider import GroqProvider  # noqa: PLC0415

        return GroqProvider()

    raise ValueError(
        f"Unknown LLM_PROVIDER='{provider_name}'. "
        "Valid values: 'gemini' (default), 'anthropic' (see §22.1 to activate), 'groq'."
    )
