"""WP7 provider conformance (DESIGN §5.4, §5.5, §6.5): a multi-turn tool loop through the REAL
runtime (`run_agent`) against AnthropicProvider and OpenAICompatProvider with mocked SDK clients.

Responses are built with the vendors' own SDK types (`anthropic.types.Message`,
`openai.types.chat.ChatCompletion`), so a shape the SDK would reject fails here too. Covered per
provider: tool_use → tool_result round trip, parallel tool calls answered in ONE user turn, is_error
results, forced tool_choice fallback (capability list and a 400 rejection), 429 retry honouring
retry-after, usage accounting, and the request payload shape of the vendor API.
Anthropic shapes checked against the claude-api skill (Messages API, 2026-11 model table).
"""

import json
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import anthropic
import httpx2
import openai
import pytest
from anthropic.types import Message
from openai.types.chat import ChatCompletion
from pydantic import BaseModel

from claimtrace_agent.config import Settings
from claimtrace_agent.models.common import AgentName, ModelTier
from claimtrace_agent.providers.anthropic_provider import SERVER_FALLBACK_BETA, AnthropicProvider
from claimtrace_agent.providers.openai_compat_provider import ERROR_PREFIX, OpenAICompatProvider
from claimtrace_agent.runtime import (
    FINAL_INSTRUCTION,
    AgentContext,
    AgentFailure,
    AgentRunStatus,
    AgentSpec,
    Tool,
    ToolContext,
    ToolOutput,
    ToolValidationError,
    run_agent,
)

pytestmark = pytest.mark.unit

ANTHROPIC_REQ = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
OPENAI_REQ = httpx2.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
SettingsFactory = Callable[..., Settings]
CtxFactory = Callable[..., AgentContext]


# ---------------------------------------------------------------- a tiny agent


class LookupArgs(BaseModel):
    key: str


class SubmitArgs(BaseModel):
    answer: str


async def lookup(args: LookupArgs, ctx: ToolContext) -> ToolOutput:
    if args.key == "missing":
        raise ToolValidationError("no such key: missing")
    return ToolOutput(content=f"value-of-{args.key}", summary="looked up")


async def submit(args: SubmitArgs, ctx: ToolContext) -> ToolOutput:
    return ToolOutput(content="accepted", payload=args.answer, summary="accepted")


LOOKUP = Tool(name="lookup", description="Look a key up.", args_model=LookupArgs, handler=lookup)
SUBMIT = Tool(
    name="submit", description="Submit the answer.", args_model=SubmitArgs, handler=submit, terminal=True
)


def spec(tier: ModelTier = ModelTier.FAST) -> AgentSpec[str]:
    # max_turns=2 → turn 2 is the forced final turn (tool_choice = the submit tool)
    return AgentSpec(
        name=AgentName.RESEARCHER,
        system_prompt="SYSTEM PROMPT",
        tools=(LOOKUP, SUBMIT),
        tier=tier,
        max_turns=2,
        timeout_s=5.0,
        max_output_tokens=1024,
        max_tool_calls=4,
        final_tool="submit",
        temperature=0.2,
    )


def on_failure(failure: AgentFailure, ctx: AgentContext) -> str:
    return f"DEFAULT:{failure.reason.value}"


class Sleeps:
    def __init__(self) -> None:
        self.waits: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.waits.append(seconds)


class FakeEndpoint:
    def __init__(self, responses: list[Any]) -> None:
        self.responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    async def create(self, **kwargs: Any) -> Any:
        self.calls.append(json.loads(json.dumps(kwargs, default=str)))  # a snapshot, as sent
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


# ---------------------------------------------------------------- Anthropic


def a_msg(content: list[dict[str, Any]], stop: str, model: str, **usage: Any) -> Message:
    return Message.model_validate(
        {
            "id": "msg_x",
            "type": "message",
            "role": "assistant",
            "model": model,
            "stop_reason": stop,
            "stop_sequence": None,
            "content": content,
            "usage": usage,
        }
    )


def a_error(
    cls: type[Exception], code: int, message: str, headers: dict[str, str] | None = None
) -> Exception:
    return cls(  # type: ignore[call-arg]
        message, response=httpx2.Response(code, headers=headers or {}, request=ANTHROPIC_REQ), body=None
    )


TURN1_BLOCKS: list[dict[str, Any]] = [
    {"type": "thinking", "thinking": "", "signature": "sig-abc"},
    {"type": "text", "text": "Looking both keys up."},
    {"type": "tool_use", "id": "toolu_01", "name": "lookup", "input": {"key": "alpha"}},
    {"type": "tool_use", "id": "toolu_02", "name": "lookup", "input": {"key": "missing"}},
]
FINAL_BLOCKS: list[dict[str, Any]] = [
    {"type": "tool_use", "id": "toolu_03", "name": "submit", "input": {"answer": "alpha"}},
]


def anthropic_fake(responses: list[Any]) -> tuple[Any, FakeEndpoint]:
    endpoint = FakeEndpoint(responses)
    return SimpleNamespace(messages=endpoint, beta=SimpleNamespace(messages=endpoint)), endpoint


def assert_anthropic_request_shape(call: dict[str, Any], model: str) -> None:
    assert call["model"] == model
    assert call["max_tokens"] == 1024
    assert "temperature" not in call and "thinking" not in call  # adaptive default; no sampling params
    assert call["output_config"] == {"effort": "low"}
    assert call["system"] == [
        {"type": "text", "text": "SYSTEM PROMPT", "cache_control": {"type": "ephemeral"}}
    ]
    for tool in call["tools"]:
        assert set(tool) <= {"name", "description", "input_schema", "strict", "cache_control"}
        assert tool["input_schema"]["type"] == "object"
    assert all("cache_control" not in t for t in call["tools"])  # AUDIT-AGT-F-05
    assert call["messages"][0]["role"] == "user"
    for msg in call["messages"]:
        assert msg["role"] in ("user", "assistant") and isinstance(msg["content"], list)


async def test_wp7_conf_anthropic_tool_loop_haiku(
    settings_factory: SettingsFactory, agent_context_factory: CtxFactory
) -> None:
    model = "claude-haiku-5-5"
    client, endpoint = anthropic_fake(
        [
            a_msg(
                TURN1_BLOCKS,
                "tool_use",
                model,
                input_tokens=100,
                output_tokens=20,
                cache_creation_input_tokens=50,
            ),
            a_error(anthropic.RateLimitError, 429, "rate_limit_error", {"retry-after": "2"}),
            a_error(
                anthropic.BadRequestError, 400, "tool_choice: type 'tool' is not supported for this model."
            ),
            a_msg(
                FINAL_BLOCKS,
                "tool_use",
                model,
                input_tokens=120,
                output_tokens=10,
                cache_read_input_tokens=50,
            ),
        ]
    )
    sleeps = Sleeps()
    provider = AnthropicProvider(settings_factory(), ModelTier.FAST, client=client, sleep=sleeps)
    assert provider.capabilities.forced_tool_choice is True  # Haiku 5.5 is not on the no-forced list

    result = await run_agent(
        spec(), task="find alpha", ctx=agent_context_factory(provider), on_failure=on_failure
    )

    assert result.output == "alpha" and result.status == AgentRunStatus.FORCED  # submitted on the forced turn
    assert (
        result.terminal_tool == "submit" and result.turns == 2 and result.tool_calls == 2
    )  # non-terminal calls only
    first, rate_limited, forced, downgraded = endpoint.calls
    for call in endpoint.calls:
        assert_anthropic_request_shape(call, model)
    # turn 1: every tool offered, auto choice with parallel calls allowed
    assert first["tool_choice"] == {"type": "auto"}
    assert [t["name"] for t in first["tools"]] == ["lookup", "submit"]
    assert first["messages"] == [{"role": "user", "content": [{"type": "text", "text": "find alpha"}]}]
    # 429 → retried with the same body after ~retry-after seconds
    assert rate_limited == forced
    assert len(sleeps.waits) == 1 and 1.0 <= sleeps.waits[0] <= 3.0
    # final turn: same tool list (AUDIT-AGT-F-14), submit forced by name; a 400 on tool_choice →
    # one retry with auto
    assert [t["name"] for t in forced["tools"]] == ["lookup", "submit"]
    assert forced["tool_choice"] == {"type": "tool", "name": "submit"}
    assert downgraded["tool_choice"] == {"type": "auto"}
    assert provider.capabilities.forced_tool_choice is False
    # the assistant turn is echoed verbatim (thinking signature included), then ONE user message
    # carries both tool_result blocks, in call order, the failed one with is_error
    assistant, results = downgraded["messages"][1], downgraded["messages"][2]
    assert assistant == {"role": "assistant", "content": TURN1_BLOCKS}
    assert results["role"] == "user"
    assert [b["type"] for b in results["content"]] == ["tool_result", "tool_result"]
    ok, bad = results["content"]
    assert ok == {
        "type": "tool_result",
        "tool_use_id": "toolu_01",
        "content": "value-of-alpha",
        "is_error": False,
    }
    assert bad["tool_use_id"] == "toolu_02" and bad["is_error"] is True
    assert "no such key: missing" in bad["content"]
    assert len(downgraded["messages"]) == 3
    # usage: summed over the two successful calls, cache read/write kept apart
    assert (result.usage.input_tokens, result.usage.output_tokens) == (220, 30)
    assert (result.usage.cache_read_tokens, result.usage.cache_write_tokens) == (50, 50)
    assert result.usage.total_tokens == 350


async def test_wp7_conf_anthropic_no_forced_choice_model_opus(
    settings_factory: SettingsFactory, agent_context_factory: CtxFactory
) -> None:
    """Opus 5.5 rejects forced tool_choice: the runtime asks for auto + an explicit instruction,
    and the server-side refusal fallback beta is sent (DESIGN §5.4, D-11)."""
    model = "claude-opus-5-5"
    client, endpoint = anthropic_fake(
        [
            a_msg(TURN1_BLOCKS, "tool_use", model, input_tokens=10, output_tokens=2),
            a_msg(FINAL_BLOCKS, "tool_use", model, input_tokens=12, output_tokens=3),
        ]
    )
    settings = settings_factory(llm_model_smart=model)
    provider = AnthropicProvider(settings, ModelTier.SMART, client=client, sleep=Sleeps())
    assert provider.capabilities.forced_tool_choice is False
    ctx = agent_context_factory(provider)
    result = await run_agent(spec(ModelTier.SMART), task="find alpha", ctx=ctx, on_failure=on_failure)
    assert result.output == "alpha"
    final = endpoint.calls[1]
    assert final["model"] == model
    assert final["betas"] == [SERVER_FALLBACK_BETA] and final["fallbacks"] == "default"
    assert final["output_config"] == {"effort": "medium"}
    assert final["tool_choice"] == {"type": "auto"}  # never {"type": "any"} / {"type": "tool"}
    # tool_result blocks first, then the instruction text — merged into ONE user message
    last = final["messages"][-1]
    assert last["role"] == "user"
    assert [b["type"] for b in last["content"]] == ["tool_result", "tool_result", "text"]
    assert last["content"][-1]["text"] == FINAL_INSTRUCTION.format(tool="submit")


# ---------------------------------------------------------------- OpenAI-compatible


def o_completion(message: dict[str, Any], finish: str, prompt: int, completion: int) -> ChatCompletion:
    return ChatCompletion.model_validate(
        {
            "id": "chatcmpl-x",
            "object": "chat.completion",
            "created": 1,
            "model": "llama-3.3-70b-versatile",
            "choices": [{"index": 0, "finish_reason": finish, "message": {"role": "assistant", **message}}],
            "usage": {
                "prompt_tokens": prompt,
                "completion_tokens": completion,
                "total_tokens": prompt + completion,
            },
        }
    )


def o_error(
    cls: type[Exception], code: int, message: str, headers: dict[str, str] | None = None
) -> Exception:
    return cls(  # type: ignore[call-arg]
        message, response=httpx2.Response(code, headers=headers or {}, request=OPENAI_REQ), body=None
    )


def o_call(call_id: str, name: str, args: dict[str, Any]) -> dict[str, Any]:
    return {"id": call_id, "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}


async def test_wp7_conf_openai_compat_tool_loop(
    settings_factory: SettingsFactory, agent_context_factory: CtxFactory
) -> None:
    turn1 = o_completion(
        {
            "content": None,
            "tool_calls": [
                o_call("call_1", "lookup", {"key": "alpha"}),
                o_call("call_2", "lookup", {"key": "missing"}),
            ],
        },
        "tool_calls",
        prompt=90,
        completion=15,
    )
    final = o_completion(
        {"content": None, "tool_calls": [o_call("call_3", "submit", {"answer": "alpha"})]},
        "tool_calls",
        110,
        8,
    )
    endpoint = FakeEndpoint(
        [
            turn1,
            o_error(openai.RateLimitError, 429, "Rate limit reached", {"retry-after": "1.5"}),
            o_error(openai.BadRequestError, 400, "tool_choice is not supported with this model"),
            final,
        ]
    )
    client = SimpleNamespace(chat=SimpleNamespace(completions=endpoint))
    sleeps = Sleeps()
    settings = settings_factory(
        llm_provider_fast="openai_compat", llm_model_fast="llama-3.3-70b-versatile", openai_compat_api_key="k"
    )
    provider = OpenAICompatProvider(settings, ModelTier.FAST, client=client, sleep=sleeps)

    result = await run_agent(
        spec(), task="find alpha", ctx=agent_context_factory(provider), on_failure=on_failure
    )

    assert result.output == "alpha" and result.status == AgentRunStatus.FORCED  # submitted on the forced turn
    first, rate_limited, forced, downgraded = endpoint.calls
    for call in endpoint.calls:
        assert call["model"] == "llama-3.3-70b-versatile" and call["max_tokens"] == 1024
        assert call["temperature"] == 0.2 and call["parallel_tool_calls"] is True
        assert call["messages"][0] == {"role": "system", "content": "SYSTEM PROMPT"}
        for tool in call["tools"]:
            assert tool["type"] == "function"
            assert set(tool["function"]) == {"name", "description", "parameters"}
    assert first["tool_choice"] == "auto"
    assert first["messages"][1] == {"role": "user", "content": "find alpha"}
    assert rate_limited == forced and len(sleeps.waits) == 1 and 0.5 <= sleeps.waits[0] <= 2.5
    assert forced["tool_choice"] == {"type": "function", "function": {"name": "submit"}}
    assert downgraded["tool_choice"] == "auto" and provider.capabilities.forced_tool_choice is False
    # assistant tool_calls echoed with JSON-string arguments; one `tool` message per call, in order
    assistant = downgraded["messages"][2]
    assert assistant["role"] == "assistant" and assistant["content"] is None
    assert assistant["tool_calls"] == [
        o_call("call_1", "lookup", {"key": "alpha"}),
        o_call("call_2", "lookup", {"key": "missing"}),
    ]
    tool_msgs = downgraded["messages"][3:5]
    assert tool_msgs[0] == {"role": "tool", "tool_call_id": "call_1", "content": "value-of-alpha"}
    assert tool_msgs[1]["tool_call_id"] == "call_2" and tool_msgs[1]["content"].startswith(ERROR_PREFIX)
    assert len(downgraded["messages"]) == 5
    assert (result.usage.input_tokens, result.usage.output_tokens) == (200, 23)
    assert result.usage.cache_read_tokens == 0 and result.usage.total_tokens == 223


async def test_wp7_conf_openai_compat_rate_limit_exhaustion_defaults(
    settings_factory: SettingsFactory, agent_context_factory: CtxFactory
) -> None:
    """429s beyond LLM_MAX_RETRIES end the agent with the conservative default, never a crash."""
    errors = [
        o_error(openai.RateLimitError, 429, "Rate limit reached", {"retry-after": "1"}) for _ in range(3)
    ]
    endpoint = FakeEndpoint(errors)
    settings = settings_factory(
        llm_provider_fast="openai_compat", openai_compat_api_key="k", llm_max_retries=2
    )
    provider = OpenAICompatProvider(
        settings,
        ModelTier.FAST,
        client=SimpleNamespace(chat=SimpleNamespace(completions=endpoint)),
        sleep=Sleeps(),
    )
    result = await run_agent(
        spec(), task="find alpha", ctx=agent_context_factory(provider), on_failure=on_failure
    )
    assert result.status == AgentRunStatus.DEFAULTED and result.output == "DEFAULT:provider_error"
    assert result.failure is not None and result.failure.error_flag.value == "llm_unavailable"
    assert len(endpoint.calls) == 3
