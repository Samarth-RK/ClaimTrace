"""UT-PRV-08..12 (DESIGN §18.1): retries, registry, token bucket, scripted, cassette."""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from claimtrace_agent.config import Settings
from claimtrace_agent.errors import ConfigError
from claimtrace_agent.models.common import AgentName, ModelTier
from claimtrace_agent.models.llm import ChatRequest, RequestMeta, UserMessage
from claimtrace_agent.providers.anthropic_provider import AnthropicProvider
from claimtrace_agent.providers.base import ProviderError, ProviderErrorKind
from claimtrace_agent.providers.cassette import CassetteProvider, cassette_key
from claimtrace_agent.providers.ratelimit import AsyncTokenBucket, retry_with_backoff
from claimtrace_agent.providers.registry import ProviderRegistry, get_registry, set_registry
from claimtrace_agent.providers.scripted import (
    ScriptedProvider,
    ScriptStep,
    multi_tool_response,
    text_response,
    tool_call_response,
)

SettingsFactory = Callable[..., Settings]


def request(
    agent: AgentName = AgentName.RESEARCHER, claim_id: str | None = "c1", rid: str = "r1"
) -> ChatRequest:
    return ChatRequest(
        tier=ModelTier.FAST,
        system="s",
        messages=[UserMessage(content="task")],
        metadata=RequestMeta(request_id=rid, agent=agent, claim_id=claim_id, turn=1),
    )


class Sleeps:
    def __init__(self) -> None:
        self.calls: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.calls.append(seconds)


def classify(exc: Exception) -> ProviderError:
    return ProviderError(ProviderErrorKind.BAD_REQUEST, str(exc))


async def test_ut_prv_08_retry_with_backoff() -> None:
    sleeps = Sleeps()
    attempts = {"n": 0}

    async def flaky() -> str:
        attempts["n"] += 1
        if attempts["n"] <= 2:
            kind = ProviderErrorKind.RATE_LIMITED if attempts["n"] == 1 else ProviderErrorKind.UNAVAILABLE
            raise ProviderError(kind, "transient")
        return "ok"

    assert (
        await retry_with_backoff(flaky, max_retries=3, max_wait_s=20, classify=classify, sleep=sleeps) == "ok"
    )
    assert attempts["n"] == 3
    assert 0.4 <= sleeps.calls[0] <= 0.6 and 1.2 <= sleeps.calls[1] <= 1.8  # 0.5·3^n x jitter

    # Retry-After above the max → QUOTA immediately, no sleep
    sleeps2 = Sleeps()
    calls = {"n": 0}

    async def quota() -> str:
        calls["n"] += 1
        raise ProviderError(ProviderErrorKind.RATE_LIMITED, "wait", retry_after_s=3600)

    with pytest.raises(ProviderError) as info:
        await retry_with_backoff(quota, max_retries=3, max_wait_s=20, classify=classify, sleep=sleeps2)
    assert info.value.kind == ProviderErrorKind.QUOTA and calls["n"] == 1 and sleeps2.calls == []

    # Retry-After within the max is honoured
    sleeps3 = Sleeps()
    seq = iter([ProviderError(ProviderErrorKind.RATE_LIMITED, "w", retry_after_s=4)])

    async def honour() -> str:
        err = next(seq, None)
        if err:
            raise err
        return "done"

    assert (
        await retry_with_backoff(honour, max_retries=3, max_wait_s=20, classify=classify, sleep=sleeps3)
        == "done"
    )
    assert 3.2 <= sleeps3.calls[0] <= 4.8

    # AUTH is never retried; non-ProviderError exceptions go through classify
    for exc in (ProviderError(ProviderErrorKind.AUTH, "no"), ValueError("bug")):
        count = {"n": 0}

        async def fail(exc: Exception = exc, count: dict[str, int] = count) -> str:
            count["n"] += 1
            raise exc

        with pytest.raises(ProviderError):
            await retry_with_backoff(fail, max_retries=3, max_wait_s=20, classify=classify, sleep=Sleeps())
        assert count["n"] == 1

    # retries exhausted → last error raised
    sleeps4 = Sleeps()

    async def always() -> str:
        raise ProviderError(ProviderErrorKind.TIMEOUT, "slow")

    with pytest.raises(ProviderError) as info4:
        await retry_with_backoff(always, max_retries=2, max_wait_s=20, classify=classify, sleep=sleeps4)
    assert info4.value.kind == ProviderErrorKind.TIMEOUT and len(sleeps4.calls) == 2


def test_ut_prv_09_registry_singletons_and_shared_bucket(settings_factory: SettingsFactory) -> None:
    settings = settings_factory(anthropic_api_key="sk-ant-test", llm_model_smart="claude-haiku-5-5")
    registry = ProviderRegistry(settings)
    fast = registry.get(ModelTier.FAST)
    assert registry.get(ModelTier.FAST) is fast
    smart = registry.get(ModelTier.SMART)
    assert isinstance(fast, AnthropicProvider) and isinstance(smart, AnthropicProvider)
    assert fast._limiter is smart._limiter  # same (kind, model) → one RPM bucket (L-26)
    assert fast._limiter.bucket.rpm == settings.llm_rpm_limit

    other = ProviderRegistry(settings_factory(anthropic_api_key="sk-ant-test"))
    f2, s2 = other.get(ModelTier.FAST), other.get(ModelTier.SMART)
    assert isinstance(f2, AnthropicProvider) and isinstance(s2, AnthropicProvider)
    assert f2._limiter is not s2._limiter

    set_registry(registry)
    assert get_registry() is registry


def test_ut_prv_09b_registry_missing_key_and_kinds(settings_factory: SettingsFactory, tmp_path: Path) -> None:
    registry = ProviderRegistry(settings_factory())
    with pytest.raises(ConfigError, match="ANTHROPIC_API_KEY"):
        registry.get(ModelTier.FAST)
    assert registry.check() is not None and "ANTHROPIC_API_KEY" in str(registry.check())

    bad = ProviderRegistry(settings_factory(llm_provider_fast="groq"))
    with pytest.raises(ConfigError, match="groq"):
        bad.get(ModelTier.FAST)

    script = tmp_path / "script.json"
    script.write_text(json.dumps([ScriptStep(response=text_response("hi")).model_dump(mode="json")]))
    scripted = ProviderRegistry(
        settings_factory(
            llm_provider_fast="scripted", llm_provider_smart="scripted", scripted_fixture_path=script
        )
    )
    assert scripted.get(ModelTier.FAST) is scripted.get(ModelTier.SMART)
    assert scripted.check() is None


async def test_ut_prv_10_token_bucket_fake_clock() -> None:
    now = {"t": 0.0}
    waits: list[float] = []

    async def sleep(seconds: float) -> None:
        waits.append(seconds)
        now["t"] += seconds

    bucket = AsyncTokenBucket(3, clock=lambda: now["t"], sleep=sleep)
    for _ in range(3):
        await bucket.acquire()
    assert waits == []
    now["t"] = 10.0
    await bucket.acquire()  # 4th in the window waits until the first stamp leaves it
    assert waits == [50.0]
    assert now["t"] == 60.0
    for _ in range(2):  # the three t=0 stamps aged out together → two more slots free now
        await bucket.acquire()
    assert waits == [50.0]
    await bucket.acquire()  # window full again (three stamps at t=60)
    assert waits == [50.0, 60.0]
    with pytest.raises(ValueError):
        AsyncTokenBucket(0)


async def test_ut_prv_11_scripted_provider(tmp_path: Path) -> None:
    provider = ScriptedProvider(
        [
            ScriptStep(match_agent=AgentName.VERDICT_JUDGE, response=text_response("judge")),
            ScriptStep(match_agent=AgentName.RESEARCHER, match_claim_id="c2", response=text_response("r-c2")),
            ScriptStep(match_agent=AgentName.RESEARCHER, response=text_response("r-any")),
            ScriptStep(error=ProviderError(ProviderErrorKind.UNAVAILABLE, "down")),
        ]
    )
    assert (await provider.complete(request(AgentName.RESEARCHER, "c2"))).text == "r-c2"
    assert (await provider.complete(request(AgentName.RESEARCHER, "c1"))).text == "r-any"
    assert (await provider.complete(request(AgentName.VERDICT_JUDGE, "c1"))).text == "judge"
    with pytest.raises(ProviderError) as info:
        await provider.complete(request(AgentName.EVIDENCE_ANALYST))
    assert info.value.kind == ProviderErrorKind.UNAVAILABLE
    with pytest.raises(AssertionError, match="script exhausted for agent=researcher claim=c1"):
        await provider.complete(request(AgentName.RESEARCHER, "c1"))
    assert len(provider.requests) == 5
    assert provider.remaining == []

    fallback = ScriptedProvider(responder=lambda req: text_response(f"auto:{req.metadata.agent.value}"))
    assert (await fallback.complete(request())).text == "auto:researcher"

    with pytest.raises(ValueError):
        ScriptStep()

    path = tmp_path / "steps.json"
    steps: list[dict[str, Any]] = [
        ScriptStep(
            match_agent=AgentName.RESEARCHER, response=tool_call_response("web_search", {"query": "q"})
        ).model_dump(mode="json"),
        {"error": {"kind": "rate_limited", "message": "slow", "retry_after_s": 2}},
        ScriptStep(response=multi_tool_response([("a", {}), ("b", {"x": 1})])).model_dump(mode="json"),
    ]
    path.write_text(json.dumps(steps), encoding="utf-8")
    loaded = ScriptedProvider.from_fixture(path)
    first = await loaded.complete(request())
    assert first.tool_calls[0].name == "web_search"
    with pytest.raises(ProviderError) as info2:
        await loaded.complete(request())
    assert info2.value.kind == ProviderErrorKind.RATE_LIMITED and info2.value.retry_after_s == 2
    third = await loaded.complete(request())
    assert [c.name for c in third.tool_calls] == ["a", "b"]
    assert len({c.id for c in third.tool_calls}) == 2


async def test_ut_prv_12_cassette_record_replay(tmp_path: Path) -> None:
    path = tmp_path / "cassette.jsonl"
    inner = ScriptedProvider(
        [ScriptStep(response=text_response("one")), ScriptStep(response=text_response("two"))]
    )
    recorder = CassetteProvider(inner, path, "record")
    r1 = await recorder.complete(request(rid="A"))
    r2 = await recorder.complete(request(claim_id="c2", rid="A"))
    assert len(path.read_text().splitlines()) == 2

    player = CassetteProvider(None, path, "replay")
    assert player.model == "scripted-1"
    assert await player.complete(request(rid="DIFFERENT")) == r1  # key ignores request_id
    assert await player.complete(request(claim_id="c2", rid="X")) == r2
    with pytest.raises(ProviderError, match="cassette miss"):
        await player.complete(request(claim_id="c3"))
    assert cassette_key(request(rid="1")) == cassette_key(request(rid="2"))
    assert cassette_key(request(claim_id="c1")) != cassette_key(request(claim_id="c2"))
