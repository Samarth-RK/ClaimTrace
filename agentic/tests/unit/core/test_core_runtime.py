"""UT-RT-01..18 (DESIGN §18.1, §6.5): the agent loop."""

import asyncio
import itertools
import time
from collections.abc import Callable
from typing import Any

import pytest
from pydantic import BaseModel, Field

from claimtrace_agent.models.common import AgentName, ErrorFlag, ModelTier
from claimtrace_agent.models.llm import (
    AssistantMessage,
    ChatRequest,
    ChatResponse,
    ProviderState,
    StopReason,
    ToolCall,
    UserMessage,
)
from claimtrace_agent.models.trace import TraceEventType
from claimtrace_agent.providers.base import ProviderCapabilities, ProviderError, ProviderErrorKind
from claimtrace_agent.providers.scripted import (
    ScriptedProvider,
    ScriptStep,
    multi_tool_response,
    text_response,
    tool_call_response,
)
from claimtrace_agent.runtime import (
    FINAL_INSTRUCTION,
    MALFORMED_NUDGE,
    NUDGE,
    AgentContext,
    AgentFailure,
    AgentFailureReason,
    AgentRunStatus,
    AgentSpec,
    Tool,
    ToolContext,
    ToolOutput,
    ToolValidationError,
    failure_flag,
    run_agent,
)

# ---------------------------------------------------------------- test agent


class AnswerArgs(BaseModel):
    value: int = Field(ge=0)
    note: str | None = None


SEEN_FINAL_FLAGS: list[bool] = []


async def submit_handler(args: AnswerArgs, ctx: ToolContext) -> ToolOutput:
    SEEN_FINAL_FLAGS.append(ctx.final_turn)
    if args.value == 13:
        if not ctx.final_turn:
            raise ToolValidationError("13 is not allowed; choose another value")
        return ToolOutput(
            content="accepted with warnings: unlucky", payload=13, warnings=["unlucky"], summary="accepted"
        )
    return ToolOutput(content="accepted", payload=args.value, summary="accepted")


class EchoArgs(BaseModel):
    text: str
    delay: float = 0.0


CANCELLED: list[str] = []


async def echo_handler(args: EchoArgs, ctx: ToolContext) -> ToolOutput:
    try:
        await asyncio.sleep(args.delay)
    except asyncio.CancelledError:
        CANCELLED.append(args.text)
        raise
    return ToolOutput(content=f"echo:{args.text}", summary="echoed")


SUBMIT = Tool(
    name="submit_answer",
    description="Submit the final answer.",
    args_model=AnswerArgs,
    handler=submit_handler,
    terminal=True,
)
ECHO = Tool(name="echo", description="Echo text.", args_model=EchoArgs, handler=echo_handler)


def make_spec(**overrides: Any) -> AgentSpec[int]:
    params: dict[str, Any] = {
        "name": AgentName.RESEARCHER,
        "system_prompt": "You are a test agent.",
        "tools": (ECHO, SUBMIT),
        "tier": ModelTier.FAST,
        "max_turns": 4,
        "timeout_s": 5.0,
        "max_output_tokens": 512,
        "max_tool_calls": 4,
        "final_tool": "submit_answer",
    }
    params.update(overrides)
    return AgentSpec(**params)


def default_output(failure: AgentFailure, ctx: AgentContext) -> int:
    return -1


def submit(value: int, call_id: str | None = None) -> ChatResponse:
    return tool_call_response("submit_answer", {"value": value, "note": None}, call_id=call_id)


@pytest.fixture(autouse=True)
def _clear() -> None:
    SEEN_FINAL_FLAGS.clear()
    CANCELLED.clear()


CtxFactory = Callable[..., AgentContext]


# ---------------------------------------------------------------- tests


async def test_ut_rt_01_terminal_tool_ends_loop(agent_context_factory: CtxFactory) -> None:
    provider = ScriptedProvider([ScriptStep(response=submit(7))])
    result = await run_agent(
        make_spec(), task="go", ctx=agent_context_factory(provider), on_failure=default_output
    )
    assert result.status == AgentRunStatus.COMPLETED
    assert result.output == 7
    assert result.turns == 1
    assert result.terminal_tool == "submit_answer"
    assert result.failure is None
    assert result.usage.total_tokens == 120


async def test_ut_rt_02_non_terminal_tools_run_concurrently(agent_context_factory: CtxFactory) -> None:
    provider = ScriptedProvider(
        [
            ScriptStep(
                response=multi_tool_response(
                    [("echo", {"text": "a", "delay": 0.2}), ("echo", {"text": "b", "delay": 0.2})]
                )
            ),
            ScriptStep(response=submit(1)),
        ]
    )
    start = time.monotonic()
    result = await run_agent(
        make_spec(), task="go", ctx=agent_context_factory(provider), on_failure=default_output
    )
    elapsed = time.monotonic() - start
    assert result.status == AgentRunStatus.COMPLETED
    assert elapsed < 0.35
    assert result.tool_calls == 2
    last = provider.requests[1].messages[-1]
    assert isinstance(last, UserMessage)
    calls = provider.requests[1].messages[-2]
    assert isinstance(calls, AssistantMessage)
    assert [r.tool_call_id for r in last.tool_results] == [c.id for c in calls.tool_calls]
    assert [r.content for r in last.tool_results] == ["echo:a", "echo:b"]


async def test_ut_rt_03_invalid_args_then_correction(agent_context_factory: CtxFactory) -> None:
    provider = ScriptedProvider(
        [
            ScriptStep(response=tool_call_response("submit_answer", {"value": -1, "note": None})),
            ScriptStep(response=submit(2)),
        ]
    )
    result = await run_agent(
        make_spec(), task="go", ctx=agent_context_factory(provider), on_failure=default_output
    )
    assert result.status == AgentRunStatus.COMPLETED and result.output == 2
    feedback = provider.requests[1].messages[-1]
    assert isinstance(feedback, UserMessage)
    assert feedback.tool_results[0].is_error
    assert "value" in feedback.tool_results[0].content
    assert "greater than or equal" in feedback.tool_results[0].content


async def test_ut_rt_04_tool_validation_error_continues(agent_context_factory: CtxFactory) -> None:
    provider = ScriptedProvider([ScriptStep(response=submit(13)), ScriptStep(response=submit(5))])
    ctx = agent_context_factory(provider)
    result = await run_agent(make_spec(), task="go", ctx=ctx, on_failure=default_output)
    assert result.output == 5 and result.status == AgentRunStatus.COMPLETED
    feedback = provider.requests[1].messages[-1]
    assert isinstance(feedback, UserMessage)
    assert feedback.tool_results[0].is_error
    assert "13 is not allowed" in feedback.tool_results[0].content
    assert any(e.type == TraceEventType.VALIDATION_ERROR for e in ctx.trace.events)


async def test_ut_rt_05_text_only_nudges_then_forced(agent_context_factory: CtxFactory) -> None:
    provider = ScriptedProvider(
        [
            ScriptStep(response=text_response("thinking")),
            ScriptStep(response=text_response("still thinking")),
            ScriptStep(response=submit(3)),
        ]
    )
    spec = make_spec(max_turns=6)
    result = await run_agent(spec, task="go", ctx=agent_context_factory(provider), on_failure=default_output)
    nudge = NUDGE.format(tool="submit_answer")
    assert provider.requests[1].messages[-1] == UserMessage(content=nudge)
    assert provider.requests[2].messages[-1] == UserMessage(content=nudge)
    assert provider.requests[1].tool_choice.mode == "auto"
    assert provider.requests[2].tool_choice.mode == "tool"
    assert result.status == AgentRunStatus.FORCED and result.output == 3


async def test_ut_rt_06_turn_cap_forces_pinned_terminal(agent_context_factory: CtxFactory) -> None:
    provider = ScriptedProvider(
        [
            ScriptStep(response=tool_call_response("echo", {"text": "x", "delay": 0})),
            ScriptStep(response=submit(4)),
        ]
    )
    result = await run_agent(
        make_spec(max_turns=2), task="go", ctx=agent_context_factory(provider), on_failure=default_output
    )
    final_req = provider.requests[1]
    assert final_req.tool_choice.mode == "tool"
    assert final_req.tool_choice.tool_name == "submit_answer"
    # AUDIT-AGT-F-14 — the tool list stays constant (cache prefix); the choice pins the terminal
    assert [t.name for t in final_req.tools] == ["echo", "submit_answer"]
    assert [t.name for t in provider.requests[0].tools] == ["echo", "submit_answer"]
    assert result.status == AgentRunStatus.FORCED


async def test_ut_rt_07_unforced_capability_uses_instruction_and_lenient(
    agent_context_factory: CtxFactory,
) -> None:
    caps = ProviderCapabilities(
        forced_tool_choice=False,
        parallel_tool_calls=True,
        prompt_caching=False,
        sends_temperature=False,
        max_output_tokens_cap=1000,
    )
    provider = ScriptedProvider(
        [ScriptStep(response=text_response('Here it is: {"value": 9, "note": null}'))]
    )
    provider.capabilities = caps
    ctx = agent_context_factory(provider)
    result = await run_agent(make_spec(max_turns=1), task="go", ctx=ctx, on_failure=default_output)
    req = provider.requests[0]
    assert req.tool_choice.mode == "auto"
    assert [t.name for t in req.tools] == ["echo", "submit_answer"]  # AUDIT-AGT-F-14
    assert req.messages[-1] == UserMessage(content=FINAL_INSTRUCTION.format(tool="submit_answer"))
    assert result.status == AgentRunStatus.FORCED and result.output == 9
    finished = [e for e in ctx.trace.events if e.type == TraceEventType.AGENT_FINISHED][-1]
    assert finished.data["lenient_text_submit"] is True


class _DowngradingProvider:
    """Accepts forced tool choice per capabilities, but the 'API' rejects it at call time:
    the response comes back downgraded and the capability flips (as the real providers do)."""

    name = "fake"
    model = "fake-model"

    def __init__(self, responses: list[ChatResponse]) -> None:
        self.capabilities = ProviderCapabilities(
            forced_tool_choice=True,
            parallel_tool_calls=True,
            prompt_caching=False,
            sends_temperature=False,
            max_output_tokens_cap=1000,
        )
        self.responses = responses
        self.requests: list[ChatRequest] = []

    async def complete(self, request: ChatRequest) -> ChatResponse:
        self.requests.append(request)
        if request.tool_choice.mode == "tool":
            self.capabilities = self.capabilities.model_copy(update={"forced_tool_choice": False})
            return self.responses.pop(0).model_copy(update={"forced_choice_downgraded": True})
        return self.responses.pop(0)

    async def aclose(self) -> None:
        return None


async def test_ut_rt_07b_rejected_pinned_choice_retries_with_instruction(
    agent_context_factory: CtxFactory,
) -> None:
    provider = _DowngradingProvider([text_response("hmm"), submit(11)])
    result = await run_agent(
        make_spec(max_turns=1, max_forced_attempts=1),
        task="go",
        ctx=agent_context_factory(provider),
        on_failure=default_output,
    )
    assert result.status == AgentRunStatus.FORCED and result.output == 11
    second = provider.requests[1]
    assert second.tool_choice.mode == "auto"
    assert second.messages[-1] == UserMessage(content=FINAL_INSTRUCTION.format(tool="submit_answer"))


async def test_ut_rt_08_budget_exhaustion(agent_context_factory: CtxFactory, budget_factory: Any) -> None:
    provider = ScriptedProvider([ScriptStep(response=submit(1))])
    result = await run_agent(
        make_spec(),
        task="go",
        ctx=agent_context_factory(provider, budget=budget_factory(max_llm_calls=0)),
        on_failure=default_output,
    )
    assert result.status == AgentRunStatus.DEFAULTED
    assert result.failure is not None and result.failure.error_flag == ErrorFlag.BUDGET_EXHAUSTED
    assert result.output == -1 and provider.requests == []

    provider2 = ScriptedProvider(
        [
            ScriptStep(response=tool_call_response("echo", {"text": "a", "delay": 0})),
            ScriptStep(response=submit(2)),
        ]
    )
    ctx2 = agent_context_factory(provider2, budget=budget_factory(max_llm_calls=2, warn_fraction=0.5))
    result2 = await run_agent(make_spec(max_turns=6), task="go", ctx=ctx2, on_failure=default_output)
    assert provider2.requests[1].tool_choice.mode == "tool"  # near exhaustion forced the final turn
    assert result2.status == AgentRunStatus.FORCED
    warnings = [e for e in ctx2.trace.events if e.type == TraceEventType.BUDGET_WARNING]
    assert [w.data["dimension"] for w in warnings] == ["llm_calls"]


async def test_ut_rt_09_agent_timeout_cancels_tools(agent_context_factory: CtxFactory) -> None:
    provider = ScriptedProvider(
        [ScriptStep(response=tool_call_response("echo", {"text": "slow", "delay": 5}))]
    )
    start = time.monotonic()
    result = await run_agent(
        make_spec(timeout_s=0.2), task="go", ctx=agent_context_factory(provider), on_failure=default_output
    )
    assert time.monotonic() - start < 2
    assert result.status == AgentRunStatus.DEFAULTED
    assert result.failure is not None
    assert result.failure.reason == AgentFailureReason.TIMEOUT
    assert result.failure.error_flag == ErrorFlag.TIMEOUT
    assert CANCELLED == ["slow"]


async def test_ut_rt_10_on_failure_gets_scratch(agent_context_factory: CtxFactory) -> None:
    provider = ScriptedProvider([ScriptStep(error=ProviderError(ProviderErrorKind.UNAVAILABLE, "down"))])
    scratch = {"partial": [1, 2]}

    def partial(failure: AgentFailure, ctx: AgentContext) -> int:
        assert failure.reason == AgentFailureReason.PROVIDER_ERROR
        return sum(ctx.scratch["partial"])

    result = await run_agent(
        make_spec(), task="go", ctx=agent_context_factory(provider, scratch=scratch), on_failure=partial
    )
    assert result.output == 3
    assert result.failure is not None and result.failure.error_flag == ErrorFlag.LLM_UNAVAILABLE


async def test_ut_rt_11_cancelled_error_propagates(agent_context_factory: CtxFactory) -> None:
    provider = ScriptedProvider([ScriptStep(response=submit(1), delay_s=5)])
    task = asyncio.create_task(
        run_agent(make_spec(), task="go", ctx=agent_context_factory(provider), on_failure=default_output)
    )
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


async def test_ut_rt_12_history_append_only(agent_context_factory: CtxFactory) -> None:
    state = ProviderState(
        provider="scripted", model="scripted-1", blocks=[{"type": "thinking", "sig": "abc"}]
    )
    first = tool_call_response("echo", {"text": "a", "delay": 0}).model_copy(update={"provider_state": state})
    provider = ScriptedProvider(
        [
            ScriptStep(response=first),
            ScriptStep(response=text_response("pause")),
            ScriptStep(response=submit(5)),
        ]
    )
    await run_agent(make_spec(), task="go", ctx=agent_context_factory(provider), on_failure=default_output)
    dumps = [[msg.model_dump() for msg in r.messages] for r in provider.requests]
    for earlier, later in itertools.pairwise(dumps):
        assert later[: len(earlier)] == earlier
        assert len(later) > len(earlier)
    echoed = provider.requests[1].messages[1]
    assert isinstance(echoed, AssistantMessage)
    assert echoed.provider_state == state


async def test_ut_rt_13_every_call_id_answered(agent_context_factory: CtxFactory) -> None:
    # (a) calls in the same turn as an accepted terminal call are skipped but answered in the trace
    provider = ScriptedProvider(
        [
            ScriptStep(
                response=multi_tool_response(
                    [
                        ("echo", {"text": "x", "delay": 0}),
                        ("submit_answer", {"value": 1, "note": None}),
                        ("submit_answer", {"value": 2, "note": None}),
                    ]
                )
            )
        ]
    )
    ctx = agent_context_factory(provider)
    result = await run_agent(make_spec(), task="go", ctx=ctx, on_failure=default_output)
    assert result.output == 1
    resp_calls = [e for e in ctx.trace.events if e.type == TraceEventType.TOOL_CALL]
    results = [e for e in ctx.trace.events if e.type == TraceEventType.TOOL_RESULT]
    call_ids = {e.data["call_id"] for e in resp_calls}
    assert {e.data["call_id"] for e in results} == call_ids and len(call_ids) == 3
    assert sum(1 for e in results if e.data["skipped"]) == 2

    # (b) calls over max_tool_calls get error results; every id answered in one message
    provider2 = ScriptedProvider(
        [
            ScriptStep(response=multi_tool_response([("echo", {"text": t, "delay": 0}) for t in "abc"])),
            ScriptStep(response=submit(1)),
        ]
    )
    result2 = await run_agent(
        make_spec(max_tool_calls=1, max_turns=6),
        task="go",
        ctx=agent_context_factory(provider2),
        on_failure=default_output,
    )
    answer = provider2.requests[1].messages[-1]
    asked = provider2.requests[1].messages[-2]
    assert isinstance(answer, UserMessage) and isinstance(asked, AssistantMessage)
    assert [r.tool_call_id for r in answer.tool_results] == [c.id for c in asked.tool_calls]
    assert [r.is_error for r in answer.tool_results] == [False, True, True]
    assert "tool-call budget exhausted" in answer.tool_results[1].content
    assert result2.tool_calls == 1
    assert provider2.requests[1].tool_choice.mode == "tool"  # tool-call cap forces the final turn


async def test_ut_rt_14_malformed_tool_call(agent_context_factory: CtxFactory) -> None:
    malformed = ProviderError(ProviderErrorKind.MALFORMED_TOOL_CALL, "tool_use_failed")
    provider = ScriptedProvider([ScriptStep(error=malformed), ScriptStep(response=submit(8))])
    result = await run_agent(
        make_spec(), task="go", ctx=agent_context_factory(provider), on_failure=default_output
    )
    assert result.output == 8
    assert provider.requests[1].messages[-1] == UserMessage(content=MALFORMED_NUDGE)

    provider2 = ScriptedProvider([ScriptStep(error=malformed) for _ in range(5)])
    result2 = await run_agent(
        make_spec(), task="go", ctx=agent_context_factory(provider2), on_failure=default_output
    )
    assert result2.status == AgentRunStatus.DEFAULTED
    assert result2.failure is not None
    assert result2.failure.reason == AgentFailureReason.PARSE_EXHAUSTED
    assert result2.failure.error_flag == ErrorFlag.LLM_PARSE_ERROR


async def test_ut_rt_14b_unparseable_terminal_args_exhaust_as_parse_error(
    agent_context_factory: CtxFactory,
) -> None:
    bad = ChatResponse(
        tool_calls=[
            ToolCall(id="c1", name="submit_answer", raw_arguments="{oops", parse_error="Expecting value")
        ],
        stop_reason=StopReason.TOOL_USE,
        provider="scripted",
        model="scripted-1",
    )
    provider = ScriptedProvider([ScriptStep(response=bad.model_copy(deep=True)) for _ in range(3)])
    result = await run_agent(
        make_spec(max_turns=2), task="go", ctx=agent_context_factory(provider), on_failure=default_output
    )
    assert result.failure is not None
    assert result.failure.error_flag == ErrorFlag.LLM_PARSE_ERROR
    first_feedback = provider.requests[1].messages[-1]
    assert isinstance(first_feedback, UserMessage)
    assert first_feedback.tool_results[0].content.startswith("Arguments were not valid JSON")


async def test_ut_rt_15_refusal(agent_context_factory: CtxFactory) -> None:
    refusal = ChatResponse(stop_reason=StopReason.REFUSAL, provider="scripted", model="scripted-1")
    provider = ScriptedProvider([ScriptStep(response=refusal)])
    result = await run_agent(
        make_spec(), task="go", ctx=agent_context_factory(provider), on_failure=default_output
    )
    assert result.status == AgentRunStatus.DEFAULTED
    assert result.failure is not None and result.failure.error_flag == ErrorFlag.LLM_REFUSAL


@pytest.mark.parametrize(
    ("reason", "kind", "flag"),
    [
        (AgentFailureReason.TIMEOUT, None, ErrorFlag.TIMEOUT),
        (AgentFailureReason.PROVIDER_ERROR, ProviderErrorKind.RATE_LIMITED, ErrorFlag.LLM_UNAVAILABLE),
        (AgentFailureReason.PROVIDER_ERROR, ProviderErrorKind.QUOTA, ErrorFlag.LLM_UNAVAILABLE),
        (AgentFailureReason.PROVIDER_ERROR, ProviderErrorKind.UNAVAILABLE, ErrorFlag.LLM_UNAVAILABLE),
        (AgentFailureReason.PROVIDER_ERROR, ProviderErrorKind.TIMEOUT, ErrorFlag.LLM_UNAVAILABLE),
        (AgentFailureReason.PROVIDER_ERROR, ProviderErrorKind.AUTH, ErrorFlag.LLM_UNAVAILABLE),
        (AgentFailureReason.PROVIDER_ERROR, ProviderErrorKind.BAD_REQUEST, ErrorFlag.INTERNAL_ERROR),
        (
            AgentFailureReason.PARSE_EXHAUSTED,
            ProviderErrorKind.MALFORMED_TOOL_CALL,
            ErrorFlag.LLM_PARSE_ERROR,
        ),
        (AgentFailureReason.VALIDATION_EXHAUSTED, None, ErrorFlag.LLM_VALIDATION_ERROR),
        (AgentFailureReason.REFUSAL, None, ErrorFlag.LLM_REFUSAL),
        (AgentFailureReason.BUDGET_EXHAUSTED, None, ErrorFlag.BUDGET_EXHAUSTED),
        (AgentFailureReason.TURN_CAP, None, ErrorFlag.BUDGET_EXHAUSTED),
        (AgentFailureReason.TOOL_CALL_CAP, None, ErrorFlag.BUDGET_EXHAUSTED),
        (AgentFailureReason.INTERNAL_ERROR, None, ErrorFlag.INTERNAL_ERROR),
    ],
)
def test_ut_rt_16_failure_flag_mapping(
    reason: AgentFailureReason, kind: ProviderErrorKind | None, flag: ErrorFlag
) -> None:
    assert failure_flag(reason, kind) == flag


async def test_ut_rt_16b_validation_exhausted_end_to_end(agent_context_factory: CtxFactory) -> None:
    provider = ScriptedProvider(
        [
            ScriptStep(response=tool_call_response("submit_answer", {"value": -5, "note": None}))
            for _ in range(4)
        ]
    )
    result = await run_agent(
        make_spec(max_turns=2), task="go", ctx=agent_context_factory(provider), on_failure=default_output
    )
    assert result.failure is not None
    assert result.failure.reason == AgentFailureReason.VALIDATION_EXHAUSTED
    assert result.failure.error_flag == ErrorFlag.LLM_VALIDATION_ERROR
    assert len(provider.requests) == 3  # 1 normal + max_forced_attempts (2) forced turns


async def test_ut_rt_17_final_turn_flag_and_warnings(agent_context_factory: CtxFactory) -> None:
    provider = ScriptedProvider([ScriptStep(response=submit(13))])
    result = await run_agent(
        make_spec(max_turns=1), task="go", ctx=agent_context_factory(provider), on_failure=default_output
    )
    assert SEEN_FINAL_FLAGS == [True]
    assert result.status == AgentRunStatus.FORCED
    assert result.consistency_warnings == ["unlucky"]


async def test_ut_rt_18_trace_event_order(agent_context_factory: CtxFactory) -> None:
    provider = ScriptedProvider(
        [
            ScriptStep(response=tool_call_response("echo", {"text": "a", "delay": 0})),
            ScriptStep(response=submit(1)),
        ]
    )
    ctx = agent_context_factory(provider, claim_id="c1")
    await run_agent(make_spec(), task="go", ctx=ctx, on_failure=default_output)
    events = ctx.trace.events
    assert [e.type for e in events] == [
        TraceEventType.AGENT_STARTED,
        TraceEventType.LLM_CALL,
        TraceEventType.TOOL_CALL,
        TraceEventType.TOOL_RESULT,
        TraceEventType.LLM_CALL,
        TraceEventType.TOOL_CALL,
        TraceEventType.TOOL_RESULT,
        TraceEventType.AGENT_FINISHED,
    ]
    seqs = [e.seq for e in events]
    assert seqs == sorted(seqs) and len(set(seqs)) == len(seqs)
    assert all(e.agent == AgentName.RESEARCHER and e.claim_id == "c1" for e in events)
    assert events[2].data["args_preview"] == {"keys": ["delay", "text"]}
    assert events[-1].data["status"] == "completed"


async def test_ut_rt_19_tool_output_truncated(agent_context_factory: CtxFactory) -> None:
    async def big(args: EchoArgs, ctx: ToolContext) -> ToolOutput:
        return ToolOutput(content="x" * 20000)

    big_tool = Tool(name="big", description="big output", args_model=EchoArgs, handler=big)
    provider = ScriptedProvider(
        [
            ScriptStep(response=tool_call_response("big", {"text": "a", "delay": 0})),
            ScriptStep(response=submit(1)),
        ]
    )
    await run_agent(
        make_spec(tools=(big_tool, SUBMIT)),
        task="go",
        ctx=agent_context_factory(provider),
        on_failure=default_output,
    )
    msg = provider.requests[1].messages[-1]
    assert isinstance(msg, UserMessage)
    assert len(msg.tool_results[0].content) == 8000
    assert msg.tool_results[0].content.endswith("…[truncated]")


async def test_audit_agt_f10_max_tokens_is_handled(agent_context_factory: CtxFactory) -> None:
    # AUDIT-AGT-F-10 — a reply cut off at the output limit is neither executed nor nudged: the
    # truncated call is answered with an error, the model is told to be concise, and the cap rises once
    from claimtrace_agent.models.llm import Usage
    from claimtrace_agent.runtime.loop import MAX_TOKENS_NOTE

    cut = ChatResponse(
        tool_calls=[ToolCall(id="cut1", name="submit_answer", arguments={})],
        stop_reason=StopReason.MAX_TOKENS,
        usage=Usage(input_tokens=10, output_tokens=512),
        provider="scripted",
        model="scripted-1",
    )
    cut_text = ChatResponse(
        text="Assessing S1, S2,", stop_reason=StopReason.MAX_TOKENS, provider="scripted", model="scripted-1"
    )
    provider = ScriptedProvider(
        [ScriptStep(response=cut), ScriptStep(response=cut_text), ScriptStep(response=submit(5))]
    )
    ctx = agent_context_factory(provider)
    result = await run_agent(make_spec(max_nudges=1), task="go", ctx=ctx, on_failure=default_output)
    assert result.status == AgentRunStatus.COMPLETED and result.output == 5
    second, third = provider.requests[1], provider.requests[2]
    assert provider.requests[0].max_output_tokens == 512
    assert second.max_output_tokens == 768 and third.max_output_tokens == 768  # raised once (1.5x)
    last = second.messages[-1]
    assert isinstance(last, UserMessage)
    assert [r.tool_call_id for r in last.tool_results] == ["cut1"] and last.tool_results[0].is_error
    assert last.content == MAX_TOKENS_NOTE
    assert third.messages[-1] == UserMessage(content=MAX_TOKENS_NOTE)
    # not validated as a submission, so no validation_error event and no forced turn
    assert not [e for e in ctx.trace.events if e.type == TraceEventType.VALIDATION_ERROR]
    assert all(r.tool_choice.mode == "auto" for r in provider.requests)
