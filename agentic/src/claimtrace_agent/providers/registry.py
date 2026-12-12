"""ProviderRegistry (DESIGN §5.3, §5.6): one provider per tier per process (L-26).

Vendor provider modules are imported lazily so `import claimtrace_agent.providers.registry`
needs neither keys nor network.
"""

from typing import Any

from claimtrace_agent.config import PROVIDER_KINDS, Settings, get_settings
from claimtrace_agent.errors import ConfigError
from claimtrace_agent.models.common import ModelTier
from claimtrace_agent.providers.base import ChatProvider
from claimtrace_agent.providers.cassette import CassetteProvider
from claimtrace_agent.providers.ratelimit import ProviderLimiter
from claimtrace_agent.providers.scripted import ScriptedProvider


class ProviderRegistry:  # DESIGN §5.6
    # DESIGN §5.6
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._providers: dict[ModelTier, ChatProvider] = {}
        # §0 wp8.3 — providers for AGENT_MODEL_* overrides, keyed by (tier, model)
        self._override_providers: dict[tuple[ModelTier, str], ChatProvider] = {}
        self._limiters: dict[tuple[str, str], ProviderLimiter] = {}
        self._scripted: ScriptedProvider | None = None

    # DESIGN §5.6 (L-26) — RPM bucket + concurrency shared by every instance of the same (kind, model)
    def limiter_for(self, kind: str, model: str) -> ProviderLimiter:
        key = (kind, model)
        if key not in self._limiters:
            self._limiters[key] = ProviderLimiter(
                rpm=self.settings.llm_rpm_limit, max_concurrency=self.settings.llm_max_concurrency
            )
        return self._limiters[key]

    def _build_inner(self, tier: ModelTier, model: str | None = None) -> ChatProvider:
        # DESIGN §5.6 — kinds: anthropic, openai_compat, scripted
        settings = self.settings
        model = model or settings.model_for(tier)
        kind = settings.provider_kind(tier)
        if kind not in PROVIDER_KINDS:
            raise ConfigError(
                f"unknown LLM provider kind {kind!r} for tier {tier.value}; "
                f"use one of {sorted(PROVIDER_KINDS)}"
            )
        if kind == "scripted":
            if self._scripted is None:  # one script serves every tier
                if settings.scripted_fixture_path is None:
                    raise ConfigError("SCRIPTED_FIXTURE_PATH is required for the scripted provider")
                self._scripted = ScriptedProvider.from_fixture(settings.scripted_fixture_path)
            return self._scripted
        limiter = self.limiter_for(kind, model)
        if kind == "anthropic":
            from claimtrace_agent.providers.anthropic_provider import AnthropicProvider

            return AnthropicProvider(settings, tier, limiter=limiter, model=model)
        from claimtrace_agent.providers.openai_compat_provider import OpenAICompatProvider

        return OpenAICompatProvider(settings, tier, limiter=limiter, model=model)

    def _build(self, tier: ModelTier, model: str | None) -> ChatProvider:
        # DESIGN §5.8 — cassette wrapping applies to tier and override providers alike
        mode = self.settings.llm_cassette_mode
        if mode == "replay" and self.settings.provider_kind(tier) != "scripted":
            return CassetteProvider(None, self.settings.llm_cassette_path, "replay")
        if mode in ("record", "replay"):
            return CassetteProvider(self._build_inner(tier, model), self.settings.llm_cassette_path, mode)
        return self._build_inner(tier, model)

    # DESIGN §5.6 — lazily constructs and caches one provider per tier. §0 wp8.3: `model` is an
    # AGENT_MODEL_* override; a different model gets its own cached provider on the tier's kind.
    def get(self, tier: ModelTier, model: str | None = None) -> ChatProvider:
        if model is not None and model != self.settings.model_for(tier):
            key = (tier, model)
            cached = self._override_providers.get(key)
            if cached is None:
                cached = self._build(tier, model)
                self._override_providers[key] = cached
            return cached
        provider = self._providers.get(tier)
        if provider is not None:
            return provider
        built = self._build(tier, None)
        self._providers[tier] = built
        return built

    # DESIGN §14.5 — /ready "llm" check: every tier constructs (no network); returns problem or None
    def check(self) -> str | None:
        for tier in ModelTier:
            try:
                self.get(tier)
            except ConfigError as exc:
                return str(exc)
        return None

    # DESIGN §5.6
    def set_provider(self, tier: ModelTier, provider: Any) -> None:
        """Test seam: install a ready-made provider (e.g. a ScriptedProvider) for a tier."""
        self._providers[tier] = provider

    # DESIGN §5.6
    async def aclose(self) -> None:
        seen: set[int] = set()
        for provider in [*self._providers.values(), *self._override_providers.values()]:
            if id(provider) not in seen:
                seen.add(id(provider))
                await provider.aclose()
        self._providers.clear()
        self._override_providers.clear()


_registry: ProviderRegistry | None = None


# DESIGN §5.6 — process singleton created from get_settings()
def get_registry() -> ProviderRegistry:
    global _registry
    if _registry is None:
        _registry = ProviderRegistry(get_settings())
    return _registry


# DESIGN §5.6 — test seam (None resets)
def set_registry(registry: ProviderRegistry | None) -> None:
    global _registry
    _registry = registry
