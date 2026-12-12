"""The agent loop (DESIGN §6.5 — normative). `run_agent` never raises except CancelledError."""

import asyncio
import json
import logging
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import ValidationError

from claimtrace_agent.models.common import ErrorFlag
from claimtrace_agent.models.llm import (
    AssistantMessage,
    ChatMessage,
    ChatRequest,
    ChatResponse,
    RequestMeta,
    StopReason,
    ToolCall,
    ToolChoice,
    ToolResult,
    Usage,
    UserMessage,
)
from claimtrace_agent.models.trace import (
    AgentFinishedData,
    AgentStartedData,
    LLMCallData,
    ToolCallData,
    ToolResultData,
    TraceEventType,
    ValidationErrorData,
)
from claimtrace_agent.providers.base import ProviderError, ProviderErrorKind
from claimtrace_agent.runtime.agent import (
    AgentContext,
    AgentFailure,
    AgentFailureReason,
    AgentResult,
    AgentRunStatus,
    AgentSpec,
    OutT,
)
from claimtrace_agent.runtime.tool import Tool, ToolContext, ToolOutput, ToolValidationError, truncate_content
from claimtrace_agent.tracing import TraceEmitter

logger = logging.getLogger(__name__)

# ---- fixed model-facing strings (byte-stable, DESIGN §6.5) ----
NUDGE = (
    "You replied without calling a tool. Continue the task using the available tools, "
    "and finish by calling `{tool}` with your final answer."
)
FINAL_INSTRUCTION = (
    "Your research/analysis budget is used up. Call `{tool}` now with your best final answer "
    "based on what you already have. Do not call any other tool."
)
MALFORMED_NUDGE = (
    "Your last tool call could not be parsed. Call the tool again with valid JSON arguments "
    "that match its schema."
)
# §0 AUDIT-AGT-F-10 — a reply cut off at max_output_tokens
MAX_TOKENS_NOTE = (
    "Your reply was cut off at the output limit and was not processed. Resubmit more concisely "
    "(shorter rationales and notes)."
)
MAX_TOKENS_BOOST = 1.5

VALIDATION_MESSAGE_MAX = 1500

_PROVIDER_FLAG: dict[ProviderErrorKind, ErrorFlag] = {
    ProviderErrorKind.RATE_LIMITED: ErrorFlag.LLM_UNAVAILABLE,
    ProviderErrorKind.QUOTA: ErrorFlag.LLM_UNAVAILABLE,
    ProviderErrorKind.UNAVAILABLE: ErrorFlag.LLM_UNAVAILABLE,
    ProviderErrorKind.TIMEOUT: ErrorFlag.LLM_UNAVAILABLE,
    ProviderErrorKind.AUTH: ErrorFlag.LLM_UNAVAILABLE,
    ProviderErrorKind.BAD_REQUEST: ErrorFlag.INTERNAL_ERROR,
    ProviderErrorKind.MALFORMED_TOOL_CALL: ErrorFlag.LLM_PARSE_ERROR,
}

_REASON_FLAG: dict[AgentFailureReason, ErrorFlag] = {
    AgentFailureReason.TIMEOUT: ErrorFlag.TIMEOUT,
    AgentFailureReason.PARSE_EXHAUSTED: ErrorFlag.LLM_PARSE_ERROR,
    AgentFailureReason.VALIDATION_EXHAUSTED: ErrorFlag.LLM_VALIDATION_ERROR,
    AgentFailureReason.REFUSAL: ErrorFlag.LLM_REFUSAL,
    AgentFailureReason.BUDGET_EXHAUSTED: ErrorFlag.BUDGET_EXHAUSTED,
    AgentFailureReason.TURN_CAP: ErrorFlag.BUDGET_EXHAUSTED,
    AgentFailureReason.TOOL_CALL_CAP: ErrorFlag.BUDGET_EXHAUSTED,
    AgentFailureReason.INTERNAL_ERROR: ErrorFlag.INTERNAL_ERROR,
}


# DESIGN §6.6 — failure → error flag mapping
def failure_flag(reason: AgentFailureReason, provider_kind: ProviderErrorKind | None = None) -> ErrorFlag:
    if reason == AgentFailureReason.PROVIDER_ERROR:
        if provider_kind is None:
            return ErrorFlag.LLM_UNAVAILABLE
        return _PROVIDER_FLAG[provider_kind]
    return _REASON_FLAG[reason]


class _Fail(Exception):
    # internal control flow: stop the loop with a failure reason
    def __init__(
        self, reason: AgentFailureReason, detail: str = "", provider_kind: ProviderErrorKind | None = None
    ) -> None:
        super().__init__(reason.value)
        self.reason = reason
        self.detail = detail
        self.provider_kind = provider_kind


@dataclass
class _Accepted:
    call: ToolCall
    output: ToolOutput


@dataclass
class _RunState:
    turn: int = 0
    nudges: int = 0
    forced_attempts: int = 0
    tool_calls: int = 0
    usage: Usage = field(default_factory=Usage)
    messages: list[ChatMessage] = field(default_factory=list)
    forcing_reason: AgentFailureReason | None = None
    last_reject: Literal["parse", "validation"] | None = None
    lenient: bool = False
    downgrade_refunded: bool = False
    max_tokens_boosted: bool = False
    per_tool: Counter[str] = field(default_factory=Counter)


def _args_preview(name: str, args: dict[str, Any]) -> dict[str, Any]:
    # DESIGN §7.3 / §16.1 — query+purpose for web_search; source_id+domain for fetch_page;
    # domain list for credibility; keys-only otherwise
    if name == "web_search":
        return {k: args[k] for k in ("query", "purpose") if k in args}
    if name == "fetch_page":
        return {k: args[k] for k in ("source_id", "source_ids", "domain") if k in args}
    if name == "lookup_source_credibility":
        return {k: args[k] for k in ("domain", "domains") if k in args}
    return {"keys": sorted(args.keys())}


def _format_validation_error(exc: ValidationError) -> str:
    # DESIGN §6.2 — compact `loc: msg` lines, ≤1500 chars
    lines = []
    for err in exc.errors():
        loc = ".".join(str(p) for p in err.get("loc", ())) or "(root)"
        lines.append(f"{loc}: {err.get('msg', 'invalid')}")
    return ("Invalid arguments:\n" + "\n".join(lines))[:VALIDATION_MESSAGE_MAX]


def _extract_json_object(text: str) -> dict[str, Any] | None:
    # DESIGN §6.5 rule 3 — lenient fallback: a JSON object in a final-turn text reply
    candidates = [text.strip()]
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end > start:
        candidates.append(text[start : end + 1])
    for candidate in candidates:
        try:
            value = json.loads(candidate)
        except ValueError:
            continue
        if isinstance(value, dict):
            return value
    return None


class _Runner:
    # DESIGN §6.5 — one agent run
    def __init__(
        self,
        spec: AgentSpec[Any],
        task: str,
        ctx: AgentContext,
    ) -> None:
        self.spec = spec
        self.ctx = ctx
        self.trace: TraceEmitter = ctx.trace.child(agent=spec.name, claim_id=ctx.claim_id)
        self.tools: dict[str, Tool[Any]] = {t.name: t for t in spec.tools}
        self.has_non_terminal = any(not t.terminal for t in spec.tools)
        self.state = _RunState(messages=[UserMessage(content=task)])
        # §0 AUDIT-COR-M-2 — open tool calls and the in-flight LLM call, closed on cancellation
        self.open_calls: dict[str, ToolCall] = {}
        self.in_flight: tuple[float, bool] | None = None
        if spec.final_tool not in self.tools or not self.tools[spec.final_tool].terminal:
            raise ValueError(f"AgentSpec.final_tool {spec.final_tool!r} must name a terminal tool")

    # ---- per-turn helpers ----

    def _forcing_reason(self) -> AgentFailureReason | None:
        s, spec, budget = self.state, self.spec, self.ctx.budget
        if s.turn >= spec.max_turns:
            return AgentFailureReason.TURN_CAP
        if budget.near_exhaustion:
            return AgentFailureReason.BUDGET_EXHAUSTED
        if s.nudges >= spec.max_nudges:
            return AgentFailureReason.VALIDATION_EXHAUSTED
        if self.has_non_terminal and s.tool_calls >= spec.max_tool_calls:
            return AgentFailureReason.TOOL_CALL_CAP
        return None

    def _exhausted_reason(self) -> AgentFailureReason:
        # DESIGN §6.6 — PARSE_EXHAUSTED when the last rejection failed JSON parsing
        if self.state.last_reject == "parse":
            return AgentFailureReason.PARSE_EXHAUSTED
        if self.state.last_reject == "validation":
            return AgentFailureReason.VALIDATION_EXHAUSTED
        return self.state.forcing_reason or AgentFailureReason.VALIDATION_EXHAUSTED

    def _tool_ctx(self, final: bool) -> ToolContext:
        return ToolContext(
            request_id=self.ctx.request_id,
            agent=self.spec.name,
            claim_id=self.ctx.claim_id,
            turn=self.state.turn,
            trace=self.trace,
            scratch=self.ctx.scratch,
            budget=self.ctx.budget,
            final_turn=final,
        )

    async def _run_handler(self, tool: Tool[Any], args: Any, final: bool) -> ToolOutput:
        # DESIGN §6.2 step 5 — handler with timeout; errors become error results
        try:
            async with asyncio.timeout(tool.timeout_s):
                out = await tool.handler(args, self._tool_ctx(final))
        except TimeoutError:
            return ToolOutput(content="tool timed out", is_error=True, summary="timed out")
        except ToolValidationError as exc:
            return ToolOutput(content=str(exc), is_error=True, summary="rejected")
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning(
                "tool_internal_error",
                extra={"agent": self.spec.name.value, "tool": tool.name, "exc_type": type(exc).__name__},
            )
            return ToolOutput(content="internal tool error", is_error=True, summary="internal error")
        return out.model_copy(update={"content": truncate_content(out.content)})

    async def _validate_and_run(self, call: ToolCall, final: bool) -> ToolOutput:
        # DESIGN §6.2 — validation order: parse error, unknown name, max_calls, schema, handler
        if call.parse_error is not None:
            return ToolOutput(
                content=f"Arguments were not valid JSON: {call.parse_error}"[:VALIDATION_MESSAGE_MAX],
                is_error=True,
                summary="invalid JSON arguments",
            )
        tool = self.tools.get(call.name)
        if tool is None:
            return ToolOutput(
                content=f"Unknown tool {call.name!r}. Valid tools: {', '.join(sorted(self.tools))}.",
                is_error=True,
                summary="unknown tool",
            )
        if tool.max_calls is not None and self.state.per_tool[tool.name] >= tool.max_calls:
            return ToolOutput(
                content=f"limit reached: `{tool.name}` may be called at most {tool.max_calls} times.",
                is_error=True,
                summary="limit reached",
            )
        self.state.per_tool[tool.name] += 1
        try:
            args = tool.args_model.model_validate(call.arguments)
        except ValidationError as exc:
            return ToolOutput(
                content=_format_validation_error(exc), is_error=True, summary="invalid arguments"
            )
        return await self._run_handler(tool, args, final)

    def _emit_call(self, call: ToolCall) -> None:
        self.open_calls[call.id] = call
        preview = _args_preview(call.name, call.arguments)
        tool = self.tools.get(call.name)
        if tool is not None and tool.trace_preview is not None:
            # DESIGN §0 wp7.6 — e.g. fetch_page adds the ledger domain for its source id
            try:
                extra = tool.trace_preview(call.arguments, self.ctx.scratch)
            except Exception:
                extra = {}
            preview.update({k: v for k, v in extra.items() if k not in preview})
        self.trace.emit(
            TraceEventType.TOOL_CALL,
            turn=self.state.turn,
            data=ToolCallData(tool=call.name, call_id=call.id, args_preview=preview),
        )

    def _emit_result(
        self, call: ToolCall, out: ToolOutput, latency_ms: int, *, skipped: bool = False
    ) -> None:
        self.open_calls.pop(call.id, None)
        self.trace.emit(
            TraceEventType.TOOL_RESULT,
            turn=self.state.turn,
            data=ToolResultData(
                tool=call.name,
                call_id=call.id,
                ok=not out.is_error,
                summary=out.summary[:160],
                latency_ms=latency_ms,
                skipped=skipped,
            ),
        )

    def _emit_validation(self, call: ToolCall, out: ToolOutput, final: bool) -> None:
        self.trace.emit(
            TraceEventType.VALIDATION_ERROR,
            turn=self.state.turn,
            data=ValidationErrorData(tool=call.name, message=out.content[:300], final_turn=final),
        )

    async def _run_terminal(self, call: ToolCall, final: bool) -> ToolOutput:
        self._emit_call(call)
        t0 = time.monotonic()
        out = await self._validate_and_run(call, final)
        self._emit_result(call, out, int((time.monotonic() - t0) * 1000))
        if out.is_error:
            self.state.last_reject = "parse" if call.parse_error is not None else "validation"
            self._emit_validation(call, out, final)
        return out

    async def _run_non_terminal(
        self, calls: list[ToolCall], final: bool
    ) -> dict[str, tuple[ToolOutput, bool]]:
        # DESIGN §6.5 — concurrent execution bounded by max_parallel_tools; results keyed by id
        results: dict[str, tuple[ToolOutput, bool]] = {}
        runnable: list[ToolCall] = []
        for call in calls:
            self._emit_call(call)
            if final:
                out = ToolOutput(
                    content=f"Only `{self.spec.final_tool}` may be called now.",
                    is_error=True,
                    summary="not allowed on final turn",
                )
                results[call.id] = (out, False)
                self._emit_result(call, out, 0)
                continue
            if call.parse_error is None and call.name in self.tools:
                if self.state.tool_calls >= self.spec.max_tool_calls:
                    out = ToolOutput(
                        content=f"tool-call budget exhausted — call {self.spec.final_tool} now",
                        is_error=True,
                        summary="tool-call budget exhausted",
                    )
                    results[call.id] = (out, False)
                    self._emit_result(call, out, 0)
                    continue
                self.state.tool_calls += 1
            runnable.append(call)

        sem = asyncio.Semaphore(max(1, self.spec.max_parallel_tools))

        async def one(call: ToolCall) -> None:
            async with sem:
                t0 = time.monotonic()
                out = await self._validate_and_run(call, final)
                results[call.id] = (out, False)
                self._emit_result(call, out, int((time.monotonic() - t0) * 1000))

        if runnable:
            async with asyncio.TaskGroup() as group:
                for call in runnable:
                    group.create_task(one(call))
        return results

    async def _try_lenient(self, text: str | None) -> _Accepted | None:
        # DESIGN §6.5 rule 3
        if not text:
            return None
        obj = _extract_json_object(text)
        if obj is None:
            return None
        tool = self.tools[self.spec.final_tool]
        try:
            tool.args_model.model_validate(obj)
        except ValidationError:
            return None
        call = ToolCall(id=f"lenient_{self.state.turn}", name=tool.name, arguments=obj)
        out = await self._run_terminal(call, True)
        if out.is_error:
            return None
        self.state.lenient = True
        return _Accepted(call=call, output=out)

    # §0 AUDIT-COR-M-2 — called when the run is cancelled or timed out from outside: the reserved,
    # in-flight LLM call is traced (usage unknown → zero, stop_reason other) so trace llm_calls
    # equal budget reservations, and every open tool call gets a failed tool_result.
    def close_open(self, why: str) -> None:
        if self.in_flight is not None:
            t0, forced = self.in_flight
            self.in_flight = None
            self.trace.emit(
                TraceEventType.LLM_CALL,
                turn=self.state.turn,
                data=LLMCallData(
                    model=self.ctx.provider.model,
                    stop_reason=StopReason.OTHER,
                    usage=Usage(),
                    latency_ms=int((time.monotonic() - t0) * 1000),
                    tool_call_names=[],
                    forced=forced,
                ),
            )
        for call in list(self.open_calls.values()):
            self._emit_result(call, ToolOutput(content=why, is_error=True, summary=why), 0)

    # ---- the loop (DESIGN §6.5) ----

    async def run(self) -> tuple[_Accepted, bool]:
        s, spec, ctx = self.state, self.spec, self.ctx
        while True:
            s.turn += 1
            reason = self._forcing_reason()
            final = reason is not None
            if final and s.forcing_reason is None:
                s.forcing_reason = reason
            if final and s.forced_attempts >= spec.max_forced_attempts:
                raise _Fail(self._exhausted_reason(), "forced attempts exhausted")
            if not ctx.budget.try_reserve_llm_call():
                raise _Fail(AgentFailureReason.BUDGET_EXHAUSTED, "request LLM-call budget exhausted")
            ctx.budget.emit_warnings(self.trace)

            # §0 AUDIT-AGT-F-14 — the tool list is the same on every turn (tools render first in the
            # cache prefix); a forced turn pins the terminal through tool_choice/FINAL_INSTRUCTION,
            # and any other call on it is answered "Only `final_tool` may be called now".
            tools = list(spec.tools)
            if final:
                s.forced_attempts += 1
                if ctx.provider.capabilities.forced_tool_choice:
                    choice = ToolChoice(mode="tool", tool_name=spec.final_tool)
                else:
                    choice = ToolChoice(mode="auto")
                    s.messages.append(UserMessage(content=FINAL_INSTRUCTION.format(tool=spec.final_tool)))
            else:
                choice = ToolChoice(mode="auto")

            request = ChatRequest(
                tier=spec.tier,
                system=spec.system_prompt,
                messages=list(s.messages),
                tools=[t.spec() for t in tools],
                tool_choice=choice,
                max_output_tokens=(
                    int(spec.max_output_tokens * MAX_TOKENS_BOOST)
                    if s.max_tokens_boosted
                    else spec.max_output_tokens
                ),
                temperature=spec.temperature,
                parallel_tool_calls=True,
                cache_prefix=True,
                metadata=RequestMeta(
                    request_id=ctx.request_id, agent=spec.name, claim_id=ctx.claim_id, turn=s.turn
                ),
            )
            self.in_flight = (time.monotonic(), final)
            try:
                resp: ChatResponse = await ctx.provider.complete(request)
            except ProviderError as exc:
                self.in_flight = None
                if exc.kind == ProviderErrorKind.MALFORMED_TOOL_CALL:
                    s.last_reject = "parse"
                    if s.nudges < spec.max_nudges:
                        s.nudges += 1
                        s.messages.append(UserMessage(content=MALFORMED_NUDGE))
                        continue
                    raise _Fail(
                        AgentFailureReason.PARSE_EXHAUSTED,
                        "malformed tool calls exhausted",
                        ProviderErrorKind.MALFORMED_TOOL_CALL,
                    ) from exc
                raise _Fail(
                    AgentFailureReason.PROVIDER_ERROR,
                    f"{exc.kind.value} status={exc.status}",
                    exc.kind,
                ) from exc

            self.in_flight = None
            s.usage = s.usage + resp.usage
            ctx.budget.record_usage(resp.usage)
            ctx.budget.emit_warnings(self.trace)
            self.trace.emit(
                TraceEventType.LLM_CALL,
                turn=s.turn,
                data=LLMCallData(
                    model=resp.model,
                    stop_reason=resp.stop_reason,
                    usage=resp.usage,
                    latency_ms=resp.latency_ms,
                    tool_call_names=[c.name for c in resp.tool_calls],
                    forced=final,
                    downgraded=resp.forced_choice_downgraded,
                ),
            )
            s.messages.append(
                AssistantMessage(
                    text=resp.text, tool_calls=resp.tool_calls, provider_state=resp.provider_state
                )
            )
            if resp.stop_reason == StopReason.REFUSAL:
                raise _Fail(AgentFailureReason.REFUSAL, "model refused")
            if resp.stop_reason == StopReason.MAX_TOKENS:
                # §0 AUDIT-AGT-F-10 — truncated output: never executed or validated as complete,
                # not counted as a nudge; every call id is answered; the cap rises once (1.5x)
                s.max_tokens_boosted = True
                cut = ToolOutput(
                    content="cut off at the output limit; not executed", is_error=True, summary="cut off"
                )
                for call in resp.tool_calls:
                    self._emit_call(call)
                    self._emit_result(call, cut, 0)
                s.messages.append(
                    UserMessage(
                        content=MAX_TOKENS_NOTE,
                        tool_results=[
                            ToolResult(tool_call_id=c.id, name=c.name, content=cut.content, is_error=True)
                            for c in resp.tool_calls
                        ],
                    )
                )
                continue

            # DESIGN R4 / D-11 — the provider downgraded a pinned choice at call time: the next
            # forced attempt (now with FINAL_INSTRUCTION) does not count against the cap.
            refund = final and choice.mode == "tool" and resp.forced_choice_downgraded

            if not resp.tool_calls:
                if final:
                    lenient = await self._try_lenient(resp.text)
                    if lenient is not None:
                        return lenient, True
                if refund and not s.downgrade_refunded:
                    s.downgrade_refunded = True
                    s.forced_attempts -= 1
                s.nudges += 1
                s.messages.append(UserMessage(content=NUDGE.format(tool=spec.final_tool)))
                continue
            s.nudges = 0

            outputs: dict[str, tuple[ToolOutput, bool]] = {}
            accepted: _Accepted | None = None
            # on a forced final turn only the pinned terminal tool counts as terminal
            terminal_calls = [
                c
                for c in resp.tool_calls
                if c.name in self.tools
                and self.tools[c.name].terminal
                and (not final or c.name == spec.final_tool)
            ]
            terminal_ids = {c.id for c in terminal_calls}
            for call in terminal_calls:
                if accepted is not None:
                    outputs[call.id] = (ToolOutput(content="skipped", is_error=True, summary="skipped"), True)
                    continue
                out = await self._run_terminal(call, final)
                outputs[call.id] = (out, False)
                if not out.is_error:
                    accepted = _Accepted(call=call, output=out)
            non_terminal = [c for c in resp.tool_calls if c.id not in terminal_ids]

            if accepted is not None:
                # DESIGN §6.5 — non-terminal calls in the same turn are NOT executed (traced as skipped)
                for call in resp.tool_calls:
                    if call.id in outputs and outputs[call.id][1]:
                        self._emit_call(call)
                        self._emit_result(call, outputs[call.id][0], 0, skipped=True)
                for call in non_terminal:
                    self._emit_call(call)
                    self._emit_result(
                        call, ToolOutput(content="skipped", is_error=True, summary="skipped"), 0, skipped=True
                    )
                return accepted, final

            outputs.update(await self._run_non_terminal(non_terminal, final))
            if refund and not s.downgrade_refunded:
                s.downgrade_refunded = True
                s.forced_attempts -= 1
            # DESIGN §6.5 rule 2 — one message, every call id answered, original order
            s.messages.append(
                UserMessage(
                    tool_results=[
                        ToolResult(
                            tool_call_id=c.id,
                            name=c.name,
                            content=outputs[c.id][0].content,
                            is_error=outputs[c.id][0].is_error,
                        )
                        for c in resp.tool_calls
                    ]
                )
            )


# DESIGN §6.5 — run one agent; never raises (except CancelledError)
async def run_agent(
    spec: AgentSpec[OutT],
    *,
    task: str,
    ctx: AgentContext,
    on_failure: Callable[[AgentFailure, AgentContext], OutT],
) -> AgentResult[OutT]:
    start = time.monotonic()
    runner = _Runner(spec, task, ctx)
    trace = runner.trace
    trace.emit(
        TraceEventType.AGENT_STARTED,
        data=AgentStartedData(
            agent=spec.name,
            tier=spec.tier,
            model=ctx.provider.model,
            max_turns=spec.max_turns,
            round=ctx.round,
        ),
    )

    def finish(
        status: AgentRunStatus,
        terminal_tool: str | None,
        failure: AgentFailure | None,
        reason: str | None = None,
    ) -> tuple[int, AgentFinishedData]:
        duration_ms = int((time.monotonic() - start) * 1000)
        data = AgentFinishedData(
            status=status.value,
            turns=runner.state.turn,
            tool_calls=runner.state.tool_calls,
            usage=runner.state.usage,
            duration_ms=duration_ms,
            failure_reason=failure.reason.value if failure else reason,
            terminal_tool=terminal_tool,
            lenient_text_submit=runner.state.lenient,
        )
        trace.emit(TraceEventType.AGENT_FINISHED, data=data)
        logger.debug(
            "agent_finished",
            extra={
                "request_id": ctx.request_id,
                "agent": spec.name.value,
                "claim_id": ctx.claim_id,
                "status": status.value,
                "turns": runner.state.turn,
                "tool_calls": runner.state.tool_calls,
                "duration_ms": duration_ms,
                "failure_reason": data.failure_reason,
            },
        )
        return duration_ms, data

    fail: _Fail | None = None
    try:
        timeout = max(min(spec.timeout_s, ctx.budget.seconds_left()), 0.0)
        async with asyncio.timeout(timeout):
            accepted, forced = await runner.run()
    except _Fail as exc:
        fail = exc
    except TimeoutError:
        runner.close_open("timed out")
        fail = _Fail(AgentFailureReason.TIMEOUT, "agent timed out")
    except asyncio.CancelledError:
        # §0 AUDIT-COR-M-2 — cancelled from outside (claim stage deadline, cross-claim wait_for):
        # still pair agent_started with agent_finished before propagating
        runner.close_open("cancelled")
        finish(AgentRunStatus.DEFAULTED, None, None, "cancelled")
        raise
    except Exception as exc:
        logger.warning(
            "agent_internal_error", extra={"agent": spec.name.value, "exc_type": type(exc).__name__}
        )
        fail = _Fail(AgentFailureReason.INTERNAL_ERROR, type(exc).__name__)

    if fail is not None:
        failure = AgentFailure(
            reason=fail.reason,
            detail=fail.detail[:300],
            error_flag=failure_flag(fail.reason, fail.provider_kind),
        )
        duration_ms, _ = finish(AgentRunStatus.DEFAULTED, None, failure)
        return AgentResult(
            output=on_failure(failure, ctx),
            status=AgentRunStatus.DEFAULTED,
            failure=failure,
            terminal_tool=None,
            turns=runner.state.turn,
            tool_calls=runner.state.tool_calls,
            usage=runner.state.usage,
            duration_ms=duration_ms,
        )

    status = AgentRunStatus.FORCED if forced else AgentRunStatus.COMPLETED
    duration_ms, _ = finish(status, accepted.call.name, None)
    output: OutT = accepted.output.payload
    return AgentResult(
        output=output,
        status=status,
        failure=None,
        terminal_tool=accepted.call.name,
        turns=runner.state.turn,
        tool_calls=runner.state.tool_calls,
        usage=runner.state.usage,
        duration_ms=duration_ms,
        consistency_warnings=list(accepted.output.warnings),
    )
