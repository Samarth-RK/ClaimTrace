"""Trace event bus (DESIGN §6.7): TraceEmitter, TraceSink, TraceCollector."""

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal, Protocol

from pydantic import BaseModel

from claimtrace_agent.models.common import AgentName, Stage
from claimtrace_agent.models.trace import TraceEvent, TraceEventType

logger = logging.getLogger(__name__)


class TraceSink(Protocol):  # DESIGN §6.7 — must not block
    def __call__(self, event: TraceEvent) -> None: ...


class TraceCollector:  # DESIGN §4 — simple list sink (e.g. for tests or post-run recording)
    # DESIGN §6.7
    def __init__(self) -> None:
        self.events: list[TraceEvent] = []

    # DESIGN §6.7
    def __call__(self, event: TraceEvent) -> None:
        self.events.append(event)


def _utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass
class _Shared:
    # DESIGN §6.7 — state shared by an emitter and all its children (one per request)
    request_id: str
    sinks: list[TraceSink]
    now: Callable[[], datetime]
    events: list[TraceEvent] = field(default_factory=list)
    next_seq: int = 0
    sink_errors: int = 0


class TraceEmitter:  # DESIGN §6.7
    # DESIGN §6.7
    def __init__(
        self,
        request_id: str,
        sinks: Sequence[TraceSink] = (),
        *,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._shared = _Shared(request_id=request_id, sinks=list(sinks), now=now or _utc_now)
        self._stage: Stage | None = None
        self._agent: AgentName | None = None
        self._claim_id: str | None = None

    @property
    def request_id(self) -> str:
        return self._shared.request_id

    # DESIGN §6.7 — all events (in-memory collector always on)
    @property
    def events(self) -> list[TraceEvent]:
        return list(self._shared.events)

    # DESIGN §6.7 — number of sink exceptions swallowed
    @property
    def sink_errors(self) -> int:
        return self._shared.sink_errors

    # DESIGN §6.7 — attach a sink after creation (e.g. the SSE queue sink)
    def add_sink(self, sink: TraceSink) -> None:
        self._shared.sinks.append(sink)

    # DESIGN §6.7 — same seq counter, default fields bound
    def child(
        self,
        *,
        stage: Stage | None = None,
        agent: AgentName | None = None,
        claim_id: str | None = None,
    ) -> "TraceEmitter":
        c = TraceEmitter.__new__(TraceEmitter)
        c._shared = self._shared
        c._stage = stage if stage is not None else self._stage
        c._agent = agent if agent is not None else self._agent
        c._claim_id = claim_id if claim_id is not None else self._claim_id
        return c

    # DESIGN §6.7 — never raises
    def emit(
        self,
        type: TraceEventType,
        *,
        stage: Stage | None = None,
        agent: AgentName | None = None,
        claim_id: str | None = None,
        turn: int | None = None,
        data: BaseModel | None = None,
        visibility: Literal["public", "internal"] = "public",
    ) -> TraceEvent:
        shared = self._shared
        event = TraceEvent(
            seq=shared.next_seq,
            ts=shared.now(),
            request_id=shared.request_id,
            type=type,
            stage=stage if stage is not None else self._stage,
            agent=agent if agent is not None else self._agent,
            claim_id=claim_id if claim_id is not None else self._claim_id,
            turn=turn,
            visibility=visibility,
            data=data.model_dump(mode="json") if data is not None else {},
        )
        shared.next_seq += 1
        shared.events.append(event)
        for sink in shared.sinks:
            try:
                sink(event)
            except Exception as exc:  # DESIGN §6.7 — sink errors are swallowed and counted
                shared.sink_errors += 1
                logger.debug("trace_sink_error", extra={"exc_type": type_name(exc)})
        return event


def type_name(exc: BaseException) -> str:
    # DESIGN §16.1 — log exception class names only
    return exc.__class__.__name__
