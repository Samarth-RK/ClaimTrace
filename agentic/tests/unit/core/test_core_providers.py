"""UT-PRV-01..07 (DESIGN §18.1): Anthropic and OpenAI-compatible translation, with fake
SDK clients injected via `client=` (never the network)."""

from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import anthropic
import httpx2
import openai
import pytest
from anthropic.types import Message
from openai.types.chat import ChatCompletion

from claimtrace_agent.config import Settings
from claimtrace_agent.models.common import AgentName, ModelTier
from claimtrace_agent.models.llm import (
    AssistantMessage,
    ChatRequest,
    ProviderState,
    RequestMeta,
    StopReason,
    ToolCall,
    ToolChoice,
    ToolResult,
    ToolSpec,
    UserMessage,
)
from claimtrace_agent.providers.anthropic_provider import SERVER_FALLBACK_BETA, AnthropicProvider
from claimtrace_agent.providers.base import ProviderError, ProviderErrorKind
from claimtrace_agent.providers.openai_compat_provider import OpenAICompatProvider

ANTHROPIC_REQ = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
OPENAI_REQ = httpx2.Request("POST", "https://api.groq.com/openai/v1/chat/completions")


async def _no_sleep(_: float) -> None:
    return None


class FakeEndpoint:
    def __init__(self, responses: list[Any]) -> None:
        self.responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    async def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def fake_anthropic(responses: list[Any]) -> Any:
    endpoint = FakeEndpoint(responses)
    return SimpleNamespace(messages=endpoint, beta=SimpleNamespace(messages=endpoint), endpoint=endpoint)


def fake_openai(responses: list[Any]) -> Any:
    endpoint = FakeEndpoint(responses)
    return SimpleNamespace(chat=SimpleNamespace(completions=endpoint), endpoint=endpoint)


def anthropic_message(
    content: list[dict[str, Any]], stop: str = "end_turn", model: str = "claude-haiku-5-5", **usage: Any
) -> Message:
    return Message.model_validate(
        {
            "id": "msg_1",
            "type": "message",
            "role": "assistant",
            "model": model,
            "stop_reason": stop,
            "stop_sequence": None,
            "content": content,
            "usage": {"input_tokens": 10, "output_tokens": 5, **usage},
        }
    )


def completion(message: dict[str, Any], finish: str = "stop") -> ChatCompletion:
    return ChatCompletion.model_validate(
        {
            "id": "c1",
            "object": "chat.completion",
            "created": 1,
            "model": "llama-3.3-70b-versatile",
            "choices": [{"index": 0, "finish_reason": finish, "message": {"role": "assistant", **message}}],
            "usage": {"prompt_tokens": 30, "completion_tokens": 7, "total_tokens": 37},
        }
    )


TOOLS = [
    ToolSpec(name="web_search", description="search", input_schema={"type": "object"}),
    ToolSpec(name="submit_evidence", description="submit", input_schema={"type": "object"}),
]


def chat_request(**overrides: Any) -> ChatRequest:
    params: dict[str, Any] = {
        "tier": ModelTier.FAST,
        "system": "SYSTEM",
        "messages": [
            UserMessage(content="task"),
            AssistantMessage(
                text="calling",
                tool_calls=[
                    ToolCall(id="tu1", name="web_search", arguments={"query": "a"}),
                    ToolCall(id="tu2", name="web_search", arguments={"query": "b"}),
                ],
            ),
            UserMessage(
                tool_results=[
                    ToolResult(tool_call_id="tu1", name="web_search", content="r1"),
                    ToolResult(tool_call_id="tu2", name="web_search", content="bad", is_error=True),
                ]
            ),
        ],
        "tools": TOOLS,
        "max_output_tokens": 2048,
        "temperature": 0.2,
        "metadata": RequestMeta(request_id="r1", agent=AgentName.RESEARCHER, claim_id="c1", turn=2),
    }
    params.update(overrides)
    return ChatRequest(**params)


SettingsFactory = Callable[..., Settings]


# ---------------------------------------------------------------- Anthropic


async def test_ut_prv_01_anthropic_translation_caching_and_tool_results(
    settings_factory: SettingsFactory,
) -> None:
    client = fake_anthropic([anthropic_message([{"type": "text", "text": "ok"}])])
    provider = AnthropicProvider(settings_factory(), ModelTier.FAST, client=client, sleep=_no_sleep)
    await provider.complete(chat_request())
    sent = client.endpoint.calls[0]
    assert sent["system"] == [{"type": "text", "text": "SYSTEM", "cache_control": {"type": "ephemeral"}}]
    # AUDIT-AGT-F-05 — no tools breakpoint (the system breakpoint covers tools); a moving
    # breakpoint on the last block of the last message caches the history from turn 2 on
    assert all("cache_control" not in t for t in sent["tools"])
    last = sent["messages"][-1]["content"][-1]
    assert last["cache_control"] == {"type": "ephemeral"}
    marked = [b for m in sent["messages"] for b in m["content"] if "cache_control" in b]
    assert marked == [last]
    assert sent["tools"][0]["strict"] is True
    results_msg = sent["messages"][2]
    assert results_msg["role"] == "user"
    assert [b["type"] for b in results_msg["content"]] == ["tool_result", "tool_result"]
    assert {k: v for k, v in results_msg["content"][1].items() if k != "cache_control"} == {
        "type": "tool_result",
        "tool_use_id": "tu2",
        "content": "bad",
        "is_error": True,
    }
    # caching off → plain system string, no cache_control on tools
    client2 = fake_anthropic([anthropic_message([{"type": "text", "text": "ok"}])])
    provider2 = AnthropicProvider(
        settings_factory(anthropic_prompt_caching=False), ModelTier.FAST, client=client2, sleep=_no_sleep
    )
    await provider2.complete(chat_request())
    assert client2.endpoint.calls[0]["system"] == "SYSTEM"
    assert all("cache_control" not in t for t in client2.endpoint.calls[0]["tools"])
    assert all("cache_control" not in b for m in client2.endpoint.calls[0]["messages"] for b in m["content"])
    # turn 1 (a single message): no message breakpoint, so single-turn calls pay no write premium
    client3 = fake_anthropic([anthropic_message([{"type": "text", "text": "ok"}])])
    provider3 = AnthropicProvider(settings_factory(), ModelTier.FAST, client=client3, sleep=_no_sleep)
    await provider3.complete(chat_request(messages=[UserMessage(content="task")]))
    assert all("cache_control" not in b for m in client3.endpoint.calls[0]["messages"] for b in m["content"])


async def test_ut_prv_01b_consecutive_user_messages_merge(settings_factory: SettingsFactory) -> None:
    client = fake_anthropic([anthropic_message([{"type": "text", "text": "ok"}])])
    provider = AnthropicProvider(settings_factory(), ModelTier.FAST, client=client, sleep=_no_sleep)
    request = chat_request()
    request.messages.append(UserMessage(content="Call submit_evidence now."))
    await provider.complete(request)
    last = client.endpoint.calls[0]["messages"][-1]
    assert [b["type"] for b in last["content"]] == ["tool_result", "tool_result", "text"]
    assert len(client.endpoint.calls[0]["messages"]) == 3


async def test_ut_prv_02_provider_state_echo(settings_factory: SettingsFactory) -> None:
    blocks = [
        {"type": "thinking", "thinking": "", "signature": "sig"},
        {"type": "tool_use", "id": "tu1", "name": "web_search", "input": {"query": "a"}},
    ]
    same = ProviderState(provider="anthropic", model="claude-haiku-5-5", blocks=blocks)
    other = ProviderState(provider="anthropic", model="claude-opus-5-5", blocks=blocks)
    for state, expect_verbatim in ((same, True), (other, False)):
        client = fake_anthropic([anthropic_message([{"type": "text", "text": "ok"}])])
        provider = AnthropicProvider(settings_factory(), ModelTier.FAST, client=client, sleep=_no_sleep)
        request = chat_request()
        msg = request.messages[1]
        assert isinstance(msg, AssistantMessage)
        msg.provider_state = state
        await provider.complete(request)
        content = client.endpoint.calls[0]["messages"][1]["content"]
        if expect_verbatim:
            assert content == blocks
        else:
            assert content == [
                {"type": "text", "text": "calling"},
                {"type": "tool_use", "id": "tu1", "name": "web_search", "input": {"query": "a"}},
                {"type": "tool_use", "id": "tu2", "name": "web_search", "input": {"query": "b"}},
            ]


async def test_ut_prv_03_no_temperature_effort_and_clamp(settings_factory: SettingsFactory) -> None:
    client = fake_anthropic([anthropic_message([{"type": "text", "text": "ok"}])] * 2)
    fast = AnthropicProvider(settings_factory(), ModelTier.FAST, client=client, sleep=_no_sleep)
    await fast.complete(chat_request(max_output_tokens=100_000))
    sent = client.endpoint.calls[0]
    assert "temperature" not in sent
    assert "thinking" not in sent
    assert sent["output_config"] == {"effort": "low"}
    assert sent["max_tokens"] == 32000
    smart = AnthropicProvider(
        settings_factory(anthropic_server_fallback="off"), ModelTier.SMART, client=client, sleep=_no_sleep
    )
    await smart.complete(chat_request(tier=ModelTier.SMART))
    assert client.endpoint.calls[1]["output_config"] == {"effort": "medium"}
    assert client.endpoint.calls[1]["model"] == "claude-sonnet-5-5"  # AUDIT-AGT-F-08 default
    assert fast.capabilities.sends_temperature is False


async def test_ut_prv_03b_server_fallback_beta(settings_factory: SettingsFactory) -> None:
    client = fake_anthropic([anthropic_message([{"type": "text", "text": "ok"}], model="claude-opus-5-5")])
    provider = AnthropicProvider(settings_factory(), ModelTier.SMART, client=client, sleep=_no_sleep)
    await provider.complete(chat_request(tier=ModelTier.SMART))
    sent = client.endpoint.calls[0]
    assert sent["betas"] == [SERVER_FALLBACK_BETA]
    assert sent["fallbacks"] == "default"


async def test_ut_prv_04_forced_choice_downgrade(settings_factory: SettingsFactory) -> None:
    forced = ToolChoice(mode="tool", tool_name="submit_evidence")
    # capability False (config-driven prefix list) → auto, downgraded flag set
    client = fake_anthropic([anthropic_message([{"type": "text", "text": "ok"}], model="claude-opus-5-5")])
    opus = AnthropicProvider(
        settings_factory(anthropic_server_fallback="off"), ModelTier.SMART, client=client, sleep=_no_sleep
    )
    assert opus.capabilities.forced_tool_choice is False
    resp = await opus.complete(chat_request(tool_choice=forced, parallel_tool_calls=False))
    assert client.endpoint.calls[0]["tool_choice"] == {"type": "auto", "disable_parallel_tool_use": True}
    assert resp.forced_choice_downgraded is True

    # capability True, but the API rejects tool_choice with a 400 → flip + one retry with auto
    rejection = anthropic.BadRequestError(
        "tool_choice: type 'tool' is not supported for this model.",
        response=httpx2.Response(400, request=ANTHROPIC_REQ),
        body=None,
    )
    client2 = fake_anthropic([rejection, anthropic_message([{"type": "text", "text": "ok"}])])
    haiku = AnthropicProvider(settings_factory(), ModelTier.FAST, client=client2, sleep=_no_sleep)
    assert haiku.capabilities.forced_tool_choice is True
    resp2 = await haiku.complete(chat_request(tool_choice=forced))
    assert client2.endpoint.calls[0]["tool_choice"] == {"type": "tool", "name": "submit_evidence"}
    assert client2.endpoint.calls[1]["tool_choice"] == {"type": "auto"}
    assert haiku.capabilities.forced_tool_choice is False
    assert resp2.forced_choice_downgraded is True

    # the capability list is configuration, not hardcoded knowledge
    custom = AnthropicProvider(
        settings_factory(anthropic_no_forced_tool_choice_models="claude-haiku"),
        ModelTier.FAST,
        client=fake_anthropic([]),
    )
    assert custom.capabilities.forced_tool_choice is False


async def test_ut_prv_05_response_mapping(settings_factory: SettingsFactory) -> None:
    message = anthropic_message(
        [
            {"type": "thinking", "thinking": "", "signature": "sig"},
            {"type": "text", "text": "Let me search."},
            {"type": "tool_use", "id": "tu9", "name": "web_search", "input": {"query": "q"}},
        ],
        stop="tool_use",
        cache_read_input_tokens=7,
        cache_creation_input_tokens=None,
    )
    provider = AnthropicProvider(settings_factory(), ModelTier.FAST, client=fake_anthropic([message]))
    resp = await provider.complete(chat_request())
    assert resp.text == "Let me search."
    assert resp.tool_calls == [ToolCall(id="tu9", name="web_search", arguments={"query": "q"})]
    assert resp.stop_reason == StopReason.TOOL_USE
    assert resp.usage.input_tokens == 10 and resp.usage.output_tokens == 5
    assert resp.usage.cache_read_tokens == 7 and resp.usage.cache_write_tokens == 0
    assert resp.provider_state is not None and resp.provider_state.blocks[0]["type"] == "thinking"
    for raw, mapped in (
        ("end_turn", StopReason.END_TURN),
        ("stop_sequence", StopReason.END_TURN),
        ("max_tokens", StopReason.MAX_TOKENS),
        ("refusal", StopReason.REFUSAL),
        ("pause_turn", StopReason.OTHER),
    ):
        out = provider.translate_response(anthropic_message([], stop=raw), latency_ms=0, downgraded=False)
        assert out.stop_reason == mapped


def _status(cls: type[Exception], code: int, headers: dict[str, str] | None = None) -> Exception:
    return cls(  # type: ignore[call-arg]
        "err", response=httpx2.Response(code, headers=headers or {}, request=ANTHROPIC_REQ), body=None
    )


@pytest.mark.parametrize(
    ("exc", "kind"),
    [
        (_status(anthropic.RateLimitError, 429, {"retry-after": "3"}), ProviderErrorKind.RATE_LIMITED),
        (_status(anthropic.AuthenticationError, 401), ProviderErrorKind.AUTH),
        (_status(anthropic.PermissionDeniedError, 403), ProviderErrorKind.AUTH),
        (_status(anthropic.BadRequestError, 400), ProviderErrorKind.BAD_REQUEST),
        (_status(anthropic.InternalServerError, 500), ProviderErrorKind.UNAVAILABLE),
        (_status(anthropic.InternalServerError, 529), ProviderErrorKind.UNAVAILABLE),
        (anthropic.APITimeoutError(request=ANTHROPIC_REQ), ProviderErrorKind.TIMEOUT),
        (anthropic.APIConnectionError(request=ANTHROPIC_REQ), ProviderErrorKind.UNAVAILABLE),
    ],
)
async def test_ut_prv_05b_anthropic_error_map(
    settings_factory: SettingsFactory, exc: Exception, kind: ProviderErrorKind
) -> None:
    provider = AnthropicProvider(
        settings_factory(llm_max_retries=0), ModelTier.FAST, client=fake_anthropic([exc]), sleep=_no_sleep
    )
    with pytest.raises(ProviderError) as info:
        await provider.complete(chat_request())
    assert info.value.kind == kind
    assert info.value.provider == "anthropic"
    if kind == ProviderErrorKind.RATE_LIMITED:
        assert info.value.retry_after_s == 3.0


# ---------------------------------------------------------------- OpenAI-compatible


async def test_ut_prv_06_openai_translation(settings_factory: SettingsFactory) -> None:
    client = fake_openai([completion({"content": "hello"})] * 4)
    provider = OpenAICompatProvider(
        settings_factory(llm_provider_fast="openai_compat", llm_model_fast="llama-3.3-70b-versatile"),
        ModelTier.FAST,
        client=client,
        sleep=_no_sleep,
    )
    resp = await provider.complete(chat_request())
    sent = client.endpoint.calls[0]
    assert sent["model"] == "llama-3.3-70b-versatile"
    assert sent["messages"][0] == {"role": "system", "content": "SYSTEM"}
    assert sent["messages"][2]["tool_calls"][0] == {
        "id": "tu1",
        "type": "function",
        "function": {"name": "web_search", "arguments": '{"query": "a"}'},
    }
    assert sent["messages"][3] == {"role": "tool", "tool_call_id": "tu1", "content": "r1"}
    assert sent["messages"][4] == {"role": "tool", "tool_call_id": "tu2", "content": "ERROR: bad"}
    assert sent["tools"][0] == {
        "type": "function",
        "function": {"name": "web_search", "description": "search", "parameters": {"type": "object"}},
    }
    assert sent["tool_choice"] == "auto"
    assert sent["temperature"] == 0.2
    assert sent["parallel_tool_calls"] is True
    assert resp.text == "hello" and resp.stop_reason == StopReason.END_TURN
    assert resp.usage.input_tokens == 30 and resp.usage.output_tokens == 7

    await provider.complete(chat_request(tool_choice=ToolChoice(mode="tool", tool_name="submit_evidence")))
    assert client.endpoint.calls[1]["tool_choice"] == {
        "type": "function",
        "function": {"name": "submit_evidence"},
    }
    await provider.complete(chat_request(tool_choice=ToolChoice(mode="required")))
    assert client.endpoint.calls[2]["tool_choice"] == "required"
    await provider.complete(chat_request(tool_choice=ToolChoice(mode="none")))
    assert client.endpoint.calls[3]["tool_choice"] == "none"

    strict = OpenAICompatProvider(
        settings_factory(openai_compat_strict_tools=True, openai_compat_forced_tool_choice=False),
        ModelTier.FAST,
        client=fake_openai([completion({"content": "x"})]),
    )
    params, downgraded = strict.build_params(chat_request(tool_choice=ToolChoice(mode="required")))
    assert params["tools"][0]["function"]["strict"] is True
    assert params["tool_choice"] == "auto" and downgraded is True


async def test_ut_prv_07_openai_bad_json_and_tool_use_failed(settings_factory: SettingsFactory) -> None:
    bad_args = completion(
        {
            "content": None,
            "tool_calls": [
                {
                    "id": "t1",
                    "type": "function",
                    "function": {"name": "web_search", "arguments": "{not json"},
                },
                {
                    "id": "t2",
                    "type": "function",
                    "function": {"name": "web_search", "arguments": '{"query": "ok"}'},
                },
            ],
        },
        finish="tool_calls",
    )
    failed = openai.BadRequestError(
        "Failed to call a function",
        response=httpx2.Response(400, request=OPENAI_REQ),
        body={"code": "tool_use_failed", "message": "Failed to call a function"},
    )
    provider = OpenAICompatProvider(
        settings_factory(llm_max_retries=0),
        ModelTier.FAST,
        client=fake_openai([bad_args, failed]),
        sleep=_no_sleep,
    )
    resp = await provider.complete(chat_request())
    assert resp.stop_reason == StopReason.TOOL_USE
    assert resp.tool_calls[0].parse_error is not None
    assert resp.tool_calls[0].raw_arguments == "{not json" and resp.tool_calls[0].arguments == {}
    assert resp.tool_calls[1].arguments == {"query": "ok"} and resp.tool_calls[1].parse_error is None
    with pytest.raises(ProviderError) as info:
        await provider.complete(chat_request())
    assert info.value.kind == ProviderErrorKind.MALFORMED_TOOL_CALL
    assert info.value.retryable_by_runtime is True


@pytest.mark.parametrize(
    ("exc", "kind"),
    [
        (
            openai.RateLimitError(
                "Rate limit reached for tokens per day (TPD)",
                response=httpx2.Response(429, request=OPENAI_REQ),
                body=None,
            ),
            ProviderErrorKind.QUOTA,
        ),
        (
            openai.RateLimitError(
                "slow down",
                response=httpx2.Response(429, headers={"retry-after": "120"}, request=OPENAI_REQ),
                body=None,
            ),
            ProviderErrorKind.QUOTA,
        ),
        (
            openai.RateLimitError("slow down", response=httpx2.Response(429, request=OPENAI_REQ), body=None),
            ProviderErrorKind.RATE_LIMITED,
        ),
        (
            openai.AuthenticationError("no", response=httpx2.Response(401, request=OPENAI_REQ), body=None),
            ProviderErrorKind.AUTH,
        ),
        (
            openai.InternalServerError("boom", response=httpx2.Response(503, request=OPENAI_REQ), body=None),
            ProviderErrorKind.UNAVAILABLE,
        ),
        (openai.APITimeoutError(request=OPENAI_REQ), ProviderErrorKind.TIMEOUT),
        (openai.APIConnectionError(request=OPENAI_REQ), ProviderErrorKind.UNAVAILABLE),
        (
            openai.BadRequestError("bad", response=httpx2.Response(400, request=OPENAI_REQ), body=None),
            ProviderErrorKind.BAD_REQUEST,
        ),
    ],
)
def test_ut_prv_07b_openai_error_map(
    settings_factory: SettingsFactory, exc: Exception, kind: ProviderErrorKind
) -> None:
    provider = OpenAICompatProvider(settings_factory(), ModelTier.FAST, client=fake_openai([]))
    assert provider.classify(exc).kind == kind


async def test_audit_agt_f19_served_model_is_attributed(settings_factory: SettingsFactory) -> None:
    # AUDIT-AGT-F-19 — a reply served by the server-side fallback is priced/traced as that model;
    # the replay state keeps the requested model so history stays append-only
    client = fake_anthropic([anthropic_message([{"type": "text", "text": "ok"}], model="claude-sonnet-5")])
    provider = AnthropicProvider(settings_factory(), ModelTier.SMART, client=client, sleep=_no_sleep)
    resp = await provider.complete(chat_request(tier=ModelTier.SMART))
    assert resp.model == "claude-sonnet-5"
    assert resp.provider_state is not None and resp.provider_state.model == "claude-sonnet-5-5"


def test_audit_agt_f19_provider_model_mismatch_is_a_startup_problem(
    settings_factory: SettingsFactory,
) -> None:
    from claimtrace_agent.config import startup_validation

    groq_with_claude = settings_factory(
        llm_provider_fast="openai_compat",
        openai_compat_api_key="g",
        anthropic_api_key="x",
        serper_api_key="k",
    )
    assert any("LLM_MODEL_FAST" in p and "claude-" in p for p in startup_validation(groq_with_claude))
    anthropic_with_llama = settings_factory(
        llm_model_smart="llama-3.3-70b-versatile", anthropic_api_key="x", serper_api_key="k"
    )
    assert any("LLM_MODEL_SMART" in p for p in startup_validation(anthropic_with_llama))
    assert startup_validation(settings_factory(anthropic_api_key="x", serper_api_key="k")) == []
