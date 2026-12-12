"""SSE encoder, bounded trace queue and stream runner (DESIGN §14.3)."""

import asyncio
import contextlib
import time
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable

from claimtrace_agent.models.api import ErrorEnvelope
from claimtrace_agent.models.domain import RequestFailure, VerificationResult
from claimtrace_agent.models.trace import TraceEvent, TraceEventType
from claimtrace_agent.tracing import TraceSink

Outcome = VerificationResult | RequestFailure
QUEUE_MAXSIZE = 1000
PING_FRAME = b": ping\n\n"

# DESIGN §14.3 — dropped first when the queue is full
LOW_PRIORITY: frozenset[TraceEventType] = frozenset({TraceEventType.TOOL_RESULT, TraceEventType.LLM_CALL})
# DESIGN §14.3 — never dropped
PROTECTED: frozenset[TraceEventType] = frozenset(
    {
        TraceEventType.RUN_STARTED,
        TraceEventType.RUN_FINISHED,
        TraceEventType.RUN_ERROR,
        TraceEventType.CLAIM_VERDICT,
        TraceEventType.CLAIMS_EXTRACTED,
    }
)


# DESIGN §14.3 — multi-line data is split into several `data:` lines
def format_sse(event: str, data: str, id: int | None = None) -> bytes:
    lines = [f"event: {event}"]
    if id is not None:
        lines.append(f"id: {id}")
    lines.extend(f"data: {line}" for line in data.splitlines() or [""])
    return ("\n".join(lines) + "\n\n").encode("utf-8")


class TraceEventQueue:  # DESIGN §14.3 — asyncio.Queue(maxsize=1000) semantics with priority drop
    # DESIGN §14.3
    def __init__(self, maxsize: int = QUEUE_MAXSIZE, *, include_internal: bool = False) -> None:
        self.maxsize = maxsize
        self.include_internal = include_internal
        self._items: deque[TraceEvent] = deque()
        self._signal = asyncio.Event()
        self.dropped = 0

    def __len__(self) -> int:
        return len(self._items)

    # DESIGN §14.3 — the TraceSink: never blocks, filters internal events
    def __call__(self, event: TraceEvent) -> None:
        if event.visibility != "public" and not self.include_internal:
            return
        if len(self._items) >= self.maxsize and not self._make_room(event):
            self.dropped += 1
            return
        self._items.append(event)
        self._signal.set()

    def _make_room(self, incoming: TraceEvent) -> bool:
        # DESIGN §14.3 — drop the oldest tool_result/llm_call first; then (only for a non-low-priority
        # newcomer) the oldest unprotected event; protected events are never dropped
        for pool in (LOW_PRIORITY, None):
            if pool is None and incoming.type in LOW_PRIORITY:
                return False
            for i, queued in enumerate(self._items):
                if (pool is not None and queued.type in pool) or (
                    pool is None and queued.type not in PROTECTED
                ):
                    del self._items[i]
                    self.dropped += 1
                    return True
        # nothing droppable: protected events still go in (bounded by the run's own size)
        return incoming.type in PROTECTED

    # DESIGN §14.3
    def drain(self) -> list[TraceEvent]:
        items = list(self._items)
        self._items.clear()
        self._signal.clear()
        return items

    # DESIGN §14.3 — wait for an event (True) or the timeout (False)
    async def wait(self, wait_s: float) -> bool:
        if self._items:
            return True
        try:
            await asyncio.wait_for(self._signal.wait(), timeout=wait_s)
        except TimeoutError:
            return False
        return True


# DESIGN §14.3 — one trace frame (`id:` = seq)
def trace_frame(event: TraceEvent) -> bytes:
    return format_sse("trace", event.model_dump_json(), id=event.seq)


# DESIGN §14.3 — the terminal frame: exactly one `result` or `error`
def terminal_frame(outcome: Outcome, to_envelope: Callable[[RequestFailure], ErrorEnvelope]) -> bytes:
    if isinstance(outcome, VerificationResult):
        return format_sse("result", outcome.model_dump_json())
    return format_sse("error", to_envelope(outcome).model_dump_json())


# DESIGN §14.3 — stream runner. `run(sink)` starts the work with the queue attached as a trace sink.
async def stream_verification(
    run: Callable[[TraceSink], Awaitable[Outcome]],
    *,
    to_envelope: Callable[[RequestFailure], ErrorEnvelope],
    is_disconnected: Callable[[], Awaitable[bool]],
    on_disconnect: Callable[[], None],
    on_finish: Callable[[Outcome | None], None] | None = None,
    include_internal: bool = False,
    ping_interval_s: float = 15.0,
    poll_interval_s: float = 0.5,
    queue: TraceEventQueue | None = None,
) -> AsyncIterator[bytes]:
    q = queue if queue is not None else TraceEventQueue(include_internal=include_internal)
    task: asyncio.Task[Outcome] = asyncio.ensure_future(run(q))
    outcome: Outcome | None = None
    disconnected = False
    last_sent = time.monotonic()
    try:
        while True:
            for event in q.drain():
                yield trace_frame(event)
                last_sent = time.monotonic()
            if task.done():
                for event in q.drain():  # events emitted right before completion
                    yield trace_frame(event)
                outcome = task.result()
                yield terminal_frame(outcome, to_envelope)
                return
            if await is_disconnected():
                disconnected = True
                return
            until_ping = ping_interval_s - (time.monotonic() - last_sent)
            if until_ping <= 0:
                yield PING_FRAME
                last_sent = time.monotonic()
                continue
            waiter = asyncio.ensure_future(q.wait(min(poll_interval_s, until_ping)))
            await asyncio.wait({task, waiter}, return_when=asyncio.FIRST_COMPLETED)
            if not waiter.done():
                waiter.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await waiter
    except (asyncio.CancelledError, GeneratorExit):
        # DESIGN §14.3 — the server cancelled the stream because the client went away
        disconnected = True
        raise
    finally:
        if not task.done():
            task.cancel()
            with contextlib.suppress(BaseException):
                await task
            if not disconnected:
                disconnected = True
        if disconnected:
            on_disconnect()
        if on_finish is not None:
            on_finish(outcome)
