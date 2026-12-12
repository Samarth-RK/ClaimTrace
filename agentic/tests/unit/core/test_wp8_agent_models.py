"""WP8 polish — per-agent model overrides AGENT_MODEL_<AGENT> (§0 wp8.3, DESIGN §15.1)."""

from collections.abc import Callable
from typing import Any

import pytest

from claimtrace_agent.agents.env import AgentEnv
from claimtrace_agent.config import Settings, settings_fingerprint, startup_validation
from claimtrace_agent.models.common import AgentName, ModelTier
from claimtrace_agent.providers.registry import ProviderRegistry

pytestmark = pytest.mark.unit
SettingsFactory = Callable[..., Settings]
KEY = "sk-ant-test-key"


def test_wp8_model_for_agent_falls_back_to_tier(settings_factory: SettingsFactory) -> None:
    s = settings_factory(agent_model_verdict_judge="claude-opus-5-5", agent_model_researcher="  ")
    assert s.agent_model_override(AgentName.VERDICT_JUDGE) == "claude-opus-5-5"
    assert s.agent_model_override(AgentName.RESEARCHER) is None  # blank = unset
    assert s.model_for_agent(AgentName.VERDICT_JUDGE) == "claude-opus-5-5"
    assert s.model_for_agent(AgentName.EVIDENCE_ANALYST) == "claude-sonnet-5-5"  # smart tier
    assert s.model_for_agent(AgentName.RESEARCHER) == "claude-haiku-5-5"  # fast tier


def test_wp8_env_var_name(settings_factory: SettingsFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    factory = settings_factory  # clears CLAIMTRACE env vars first
    monkeypatch.setenv("AGENT_MODEL_EVIDENCE_ANALYST", "claude-opus-5-5")
    assert factory().model_for_agent(AgentName.EVIDENCE_ANALYST) == "claude-opus-5-5"


def test_wp8_fingerprint_records_overrides(settings_factory: SettingsFactory) -> None:
    base = settings_fingerprint(settings_factory(), prompt_version="p")
    # an override equal to nothing set leaves the fingerprint of existing runs unchanged
    assert base == settings_fingerprint(settings_factory(agent_model_verdict_judge=""), prompt_version="p")
    opus = settings_fingerprint(
        settings_factory(agent_model_verdict_judge="claude-opus-5-5"), prompt_version="p"
    )
    other = settings_fingerprint(
        settings_factory(agent_model_evidence_analyst="claude-opus-5-5"), prompt_version="p"
    )
    assert len({base, opus, other}) == 3


def test_wp8_startup_rejects_override_of_the_wrong_kind(settings_factory: SettingsFactory) -> None:
    problems = startup_validation(
        settings_factory(anthropic_api_key=KEY, serper_api_key="k", agent_model_verdict_judge="gpt-4o")
    )
    assert any(
        "AGENT_MODEL_VERDICT_JUDGE=gpt-4o" in p and "LLM_PROVIDER_SMART=anthropic" in p for p in problems
    )
    ok = startup_validation(
        settings_factory(
            anthropic_api_key=KEY, serper_api_key="k", agent_model_verdict_judge="claude-opus-5-5"
        )
    )
    assert not any("AGENT_MODEL" in p for p in ok)


async def test_wp8_registry_builds_a_provider_per_override(settings_factory: SettingsFactory) -> None:
    s = settings_factory(anthropic_api_key=KEY, agent_model_verdict_judge="claude-opus-5-5")
    registry = ProviderRegistry(s)
    smart = registry.get(ModelTier.SMART)
    judge = registry.get(ModelTier.SMART, "claude-opus-5-5")
    assert smart.model == "claude-sonnet-5-5" and judge.model == "claude-opus-5-5"
    assert judge is registry.get(ModelTier.SMART, "claude-opus-5-5")  # cached
    assert registry.get(ModelTier.SMART, "claude-sonnet-5-5") is smart  # same as tier → tier provider
    assert registry.get(ModelTier.SMART, None) is smart

    env: Any = AgentEnv.__new__(AgentEnv)
    env.settings, env.registry = s, registry
    assert env.provider_for(AgentName.VERDICT_JUDGE) is judge
    assert env.provider_for(AgentName.EVIDENCE_ANALYST) is smart
    assert env.provider_for(AgentName.RESEARCHER).model == "claude-haiku-5-5"
    await registry.aclose()
