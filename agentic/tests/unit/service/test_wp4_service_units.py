"""UT-SVC-01..05 (DESIGN §18.4) + cache / run-gate unit checks."""

import asyncio
import json
from collections.abc import Callable
from datetime import UTC, datetime
from types import ModuleType
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from starlette.requests import Request

from claimtrace_agent.logging_setup import salted_hash
from claimtrace_agent.models.api import ErrorEnvelope
from claimtrace_agent.models.common import ErrorFlag, RequestErrorCode
from claimtrace_agent.models.domain import RequestFailure
from claimtrace_agent.models.trace import TraceEvent, TraceEventType
from claimtrace_agent.service.cache import ResultCache, make_cache_key
from claimtrace_agent.service.concurrency import RunGate, ServiceBusy
from claimtrace_agent.service.metrics import ServiceMetrics
from claimtrace_agent.service.ratelimit import RateLimiter, client_ip, ip_hash
from claimtrace_agent.service.sse import TraceEventQueue, format_sse, stream_verification
from claimtrace_agent.tracing import TraceEmitter

pytestmark = pytest.mark.unit

AppFactory = Callable[..., FastAPI]
ClientFactory = Callable[..., httpx.AsyncClient]


def _event(seq: int, type_: TraceEventType, visibility: str = "public") -> TraceEvent:
    return TraceEvent(
        seq=seq,
        ts=datetime(2026, 12, 11, tzinfo=UTC),
        request_id="r",
        type=type_,
        visibility=visibility,  # type: ignore[arg-type]
    )


class FakeClock:
    def __init__(self, t: float = 1000.0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t


# ---------------------------------------------------------------- UT-SVC-01


def test_ut_svc_01_format_sse_splits_multiline_data() -> None:
    assert format_sse("trace", '{"a":1}', id=7) == b'event: trace\nid: 7\ndata: {"a":1}\n\n'
    assert format_sse("result", "line1\nline2\r\nline3") == (
        b"event: result\ndata: line1\ndata: line2\ndata: line3\n\n"
    )
    assert format_sse("error", "") == b"event: error\ndata: \n\n"


# ---------------------------------------------------------------- UT-SVC-02


def test_ut_svc_02_overflow_drops_low_priority_first() -> None:
    q = TraceEventQueue(maxsize=4)
    q(_event(0, TraceEventType.RUN_STARTED))
    q(_event(1, TraceEventType.LLM_CALL))
    q(_event(2, TraceEventType.TOOL_CALL))
    q(_event(3, TraceEventType.TOOL_RESULT))
    q(_event(4, TraceEventType.CLAIMS_EXTRACTED))  # full → drops oldest llm_call (seq 1)
    q(_event(5, TraceEventType.CLAIM_VERDICT))  # drops tool_result (seq 3)
    q(_event(6, TraceEventType.AGENT_STARTED))  # no low-priority left → drops tool_call (seq 2)
    q(_event(7, TraceEventType.LLM_CALL))  # low-priority newcomer with no low-priority to evict → dropped
    q(_event(8, TraceEventType.RUN_FINISHED))  # protected: drops agent_started (seq 6)
    q(_event(9, TraceEventType.RUN_ERROR))  # protected and nothing droppable: still enqueued
    seqs = [e.seq for e in q.drain()]
    assert seqs == [0, 4, 5, 8, 9]
    assert q.dropped == 5


def test_ut_svc_02_internal_events_filtered_unless_enabled() -> None:
    public_only = TraceEventQueue()
    public_only(_event(0, TraceEventType.STAGE_STARTED, "internal"))
    assert len(public_only) == 0
    everything = TraceEventQueue(include_internal=True)
    everything(_event(0, TraceEventType.STAGE_STARTED, "internal"))
    assert len(everything) == 1


# ---------------------------------------------------------------- UT-SVC-03


async def test_ut_svc_03_disconnect_poll_cancels_run_task() -> None:
    cancelled = asyncio.Event()
    disconnects: list[int] = []
    polls = 0

    async def run(sink: Any) -> Any:
        trace = TraceEmitter("r", [sink])
        trace.emit(TraceEventType.RUN_STARTED)
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            cancelled.set()
            raise

    async def is_disconnected() -> bool:
        nonlocal polls
        polls += 1
        return polls >= 3

    frames = [
        f
        async for f in stream_verification(
            run,
            to_envelope=lambda f: ErrorEnvelope(error=f.code, detail="d", request_id="r"),
            is_disconnected=is_disconnected,
            on_disconnect=lambda: disconnects.append(1),
            poll_interval_s=0.01,
        )
    ]
    assert frames and frames[0].startswith(b"event: trace\nid: 0\n")
    assert not any(b"event: result" in f or b"event: error" in f for f in frames)
    assert cancelled.is_set()
    assert disconnects == [1]


async def test_ut_svc_03_generator_close_cancels_run_task() -> None:
    cancelled = asyncio.Event()
    disconnects: list[int] = []

    async def run(sink: Any) -> Any:
        TraceEmitter("r", [sink]).emit(TraceEventType.RUN_STARTED)
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            cancelled.set()
            raise

    async def never() -> bool:
        return False

    gen = stream_verification(
        run,
        to_envelope=lambda f: ErrorEnvelope(error=f.code, detail="d", request_id="r"),
        is_disconnected=never,
        on_disconnect=lambda: disconnects.append(1),
        poll_interval_s=0.01,
    )
    first = await gen.__anext__()
    assert first.startswith(b"event: trace")
    await gen.aclose()  # what the server does when the client goes away
    assert cancelled.is_set()
    assert disconnects == [1]


async def test_ut_svc_03_ping_when_idle() -> None:
    release = asyncio.Event()

    async def run(sink: Any) -> Any:
        await release.wait()
        return RequestFailure(code=RequestErrorCode.NO_CLAIMS, detail="x")

    async def never() -> bool:
        return False

    out: list[bytes] = []
    async for frame in stream_verification(
        run,
        to_envelope=lambda f: ErrorEnvelope(error=f.code, detail="d", request_id="r"),
        is_disconnected=never,
        on_disconnect=lambda: None,
        ping_interval_s=0.03,
        poll_interval_s=0.01,
    ):
        out.append(frame)
        if frame == b": ping\n\n":
            release.set()
    assert b": ping\n\n" in out
    assert out[-1].startswith(b"event: error")


async def test_ut_svc_03_route_disconnect_cancels_and_cleans_up(
    make_app: AppFactory, svc: ModuleType
) -> None:
    """Raw ASGI client that disconnects mid-stream: the run is cancelled, the gate slot and the
    in-flight entry are released, and claimtrace_sse_disconnects_total is incremented."""
    runner = svc.FakeRunner(release=asyncio.Event())
    app = make_app(runner=runner)
    ctx = app.state.ctx
    body = json.dumps(svc.make_body()).encode()
    sent: list[dict[str, Any]] = []
    body_sent = False
    disconnect = asyncio.Event()

    async def receive() -> dict[str, Any]:
        nonlocal body_sent
        if not body_sent:
            body_sent = True
            return {"type": "http.request", "body": body, "more_body": False}
        await disconnect.wait()
        return {"type": "http.disconnect"}

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)
        if message["type"] == "http.response.body" and b"event: trace" in message.get("body", b""):
            disconnect.set()

    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/api/verify/stream",
        "raw_path": b"/api/verify/stream",
        "query_string": b"",
        "headers": [(b"content-type", b"application/json"), (b"host", b"testserver")],
        "client": ("203.0.113.5", 1234),
        "server": ("testserver", 80),
    }
    await asyncio.wait_for(app(scope, receive, send), 5)
    assert runner.cancelled == 1
    assert ctx.gate.in_flight == 0
    assert not ctx.cache._inflight
    assert ctx.metrics.registry.get_sample_value("claimtrace_sse_disconnects_total") == 1.0
    assert len(ctx.cache) == 0


# ---------------------------------------------------------------- UT-SVC-04


def test_ut_svc_04_record_run_increments_every_metric(svc: ModuleType) -> None:
    m = ServiceMetrics()
    trace = TraceEmitter("r")
    svc.emit_script(trace)
    result = svc.make_result(degradations=["search_partial"])
    result.verdicts[0].error_flag = ErrorFlag.TIMEOUT
    m.record_request("verify", 200, 3.0)
    m.cache_hits.inc()
    m.cache_misses.inc()
    m.sse_disconnects.inc()
    m.set_in_flight(2)
    m.record_run(result, trace.events)
    g = m.registry.get_sample_value
    assert g("claimtrace_requests_total", {"endpoint": "verify", "status": "200"}) == 1
    assert g("claimtrace_request_duration_seconds_count", {"endpoint": "verify"}) == 1
    assert g("claimtrace_cache_hits_total") == 1
    assert g("claimtrace_cache_misses_total") == 1
    assert g("claimtrace_verdict_total", {"verdict": "VERIFIED", "basis": "evidence_supports"}) == 1
    assert g("claimtrace_rule_agreement_total", {"agrees": "true"}) == 1
    assert (
        g(
            "claimtrace_llm_calls_total",
            {"agent": "researcher", "model": "claude-haiku-5-5", "outcome": "tool_use"},
        )
        == 1
    )
    assert g("claimtrace_llm_tokens_total", {"model": "claude-haiku-5-5", "kind": "input"}) == 500
    assert g("claimtrace_llm_tokens_total", {"model": "claude-haiku-5-5", "kind": "output"}) == 100
    assert g("claimtrace_tool_calls_total", {"tool": "web_search", "outcome": "ok"}) == 1
    assert g("claimtrace_agent_runs_total", {"agent": "researcher", "status": "completed"}) == 1
    assert g("claimtrace_degradations_total", {"flag": "search_partial"}) == 1
    assert g("claimtrace_error_flags_total", {"flag": "timeout"}) == 1
    assert g("claimtrace_search_backend_calls_total", {"backend": "serper", "outcome": "ok"}) == 1
    assert g("claimtrace_search_backend_calls_total", {"backend": "none", "outcome": "error"}) == 1
    assert g("claimtrace_sse_disconnects_total") == 1
    assert g("claimtrace_estimated_cost_usd_total") == pytest.approx(0.05)
    assert g("claimtrace_runs_in_flight") == 2
    text = m.render().decode()
    for name in (
        "claimtrace_requests_total",
        "claimtrace_request_duration_seconds",
        "claimtrace_cache_hits_total",
        "claimtrace_cache_misses_total",
        "claimtrace_verdict_total",
        "claimtrace_rule_agreement_total",
        "claimtrace_llm_calls_total",
        "claimtrace_llm_tokens_total",
        "claimtrace_tool_calls_total",
        "claimtrace_agent_runs_total",
        "claimtrace_degradations_total",
        "claimtrace_error_flags_total",
        "claimtrace_search_backend_calls_total",
        "claimtrace_sse_disconnects_total",
        "claimtrace_estimated_cost_usd_total",
        "claimtrace_runs_in_flight",
    ):
        assert name in text


def test_ut_svc_04_failure_records_trace_counters_only(svc: ModuleType) -> None:
    m = ServiceMetrics()
    trace = TraceEmitter("r")
    svc.emit_script(trace)
    m.record_run(RequestFailure(code=RequestErrorCode.NO_CLAIMS, detail="x"), trace.events)
    assert (
        m.registry.get_sample_value("claimtrace_tool_calls_total", {"tool": "web_search", "outcome": "ok"})
        == 1
    )
    assert (
        m.registry.get_sample_value(
            "claimtrace_verdict_total", {"verdict": "VERIFIED", "basis": "evidence_supports"}
        )
        is None
    )


async def test_ut_svc_04_endpoints_update_metrics(
    make_app: AppFactory, client_for: ClientFactory, svc: ModuleType
) -> None:
    app = make_app()
    async with client_for(app) as c:
        await c.post("/api/verify", json=svc.make_body())
        await c.post("/api/verify", json=svc.make_body())
        await c.post("/api/verify/stream", json=svc.make_body(svc.SECRET_TEXT + " s"))
        await c.post("/api/verify", json={})
        text = (await c.get("/metrics")).text
    g = app.state.ctx.metrics.registry.get_sample_value
    assert g("claimtrace_requests_total", {"endpoint": "verify", "status": "200"}) == 2
    assert g("claimtrace_requests_total", {"endpoint": "verify", "status": "422"}) == 1
    assert g("claimtrace_requests_total", {"endpoint": "verify_stream", "status": "200"}) == 1
    assert g("claimtrace_cache_hits_total") == 1
    assert g("claimtrace_cache_misses_total") == 2
    assert g("claimtrace_request_duration_seconds_count", {"endpoint": "verify_stream"}) == 1
    assert g("claimtrace_runs_in_flight") == 0
    assert 'claimtrace_verdict_total{basis="evidence_supports",verdict="VERIFIED"} 2.0' in text


async def test_ut_svc_04_metrics_token_protection(make_app: AppFactory, client_for: ClientFactory) -> None:
    async with client_for(make_app(metrics_token="metrics-secret-token")) as c:  # noqa: S106
        assert (await c.get("/metrics")).status_code == 401
        wrong = await c.get("/metrics", headers={"Authorization": "Bearer nope"})
        assert wrong.status_code == 401
        ErrorEnvelope.model_validate(wrong.json())
        assert wrong.json()["error"] == "unauthorized"  # DESIGN §0 wp7.1
        ok = await c.get("/metrics", headers={"Authorization": "Bearer metrics-secret-token"})
        assert ok.status_code == 200
        assert "claimtrace_requests_total" in ok.text
    async with client_for(make_app()) as open_client:  # no token configured → open
        assert (await open_client.get("/metrics")).status_code == 200


# ---------------------------------------------------------------- UT-SVC-05


def test_ut_svc_05_sliding_window_with_fake_clock() -> None:
    clock = FakeClock()
    rl = RateLimiter(3, clock=clock)
    assert [rl.hit("a") for _ in range(3)] == [None, None, None]
    clock.t += 100
    assert rl.hit("a") == 3500  # oldest hit (t=1000) expires at t=4600
    assert rl.hit("b") is None  # independent key
    clock.t = 1000 + 3600  # the three t=1000 hits expired
    assert [rl.hit("a") for _ in range(3)] == [None, None, None]
    assert rl.hit("a") == 3600
    clock.t += 10_000
    for _ in range(300):  # prune pass drops long-idle keys
        rl.hit("c")
    assert rl.tracked_keys <= 2


def test_ut_svc_05_salted_hash() -> None:
    h = ip_hash("203.0.113.7", "salt-a")
    assert h == salted_hash("203.0.113.7", "salt-a")
    assert len(h) == 16 and "203.0.113.7" not in h
    assert ip_hash("203.0.113.7", "salt-b") != h


def _request(headers: dict[str, str], host: str = "10.0.0.9") -> Request:
    raw = [(k.lower().encode(), v.encode()) for k, v in headers.items()]
    return Request({"type": "http", "headers": raw, "client": (host, 1)})


def test_ut_svc_05_forwarded_for_only_when_trusted() -> None:
    req = _request({"X-Forwarded-For": "198.51.100.1, 10.0.0.1"})
    assert client_ip(req, trust_proxy_headers=False) == "10.0.0.9"
    # §0 AUDIT-SEC-H-1: the right-most (proxy-appended) entry, never the client-supplied left one
    assert client_ip(req, trust_proxy_headers=True) == "10.0.0.1"
    assert client_ip(_request({}), trust_proxy_headers=True) == "10.0.0.9"


async def test_ut_svc_05_single_shared_limiter_across_requests(
    make_app: AppFactory, client_for: ClientFactory, svc: ModuleType
) -> None:
    app = make_app(rate_limit_per_hour=2, trust_proxy_headers=True)
    limiter = app.state.ctx.limiter
    async with client_for(app) as c:
        h = {"X-Forwarded-For": "198.51.100.50"}
        assert (await c.post("/api/verify", json=svc.make_body(), headers=h)).status_code == 200
        assert (await c.post("/api/verify/stream", json=svc.make_body(), headers=h)).status_code == 200
        assert (await c.post("/api/verify", json=svc.make_body(), headers=h)).status_code == 429
        other = {"X-Forwarded-For": "198.51.100.51"}
        assert (await c.post("/api/verify", json=svc.make_body(), headers=other)).status_code == 200
    assert app.state.ctx.limiter is limiter
    assert limiter.tracked_keys == 2


# ---------------------------------------------------------------- cache / gate


def test_cache_lru_and_ttl(svc: ModuleType) -> None:
    clock = FakeClock()
    cache = ResultCache(max_entries=2, ttl_s=10, clock=clock)
    for k in ("a", "b"):
        assert cache.put(k, svc.make_result())
    assert cache.get("a") is not None  # a is now most recent
    cache.put("c", svc.make_result())
    assert cache.get("b") is None and cache.get("a") is not None
    clock.t += 11
    assert cache.get("a") is None
    neg = RequestFailure(code=RequestErrorCode.LANGUAGE_NOT_SUPPORTED, detail="x")
    assert cache.ttl_for(neg) == 3600
    assert cache.ttl_for(RequestFailure(code=RequestErrorCode.SERVICE_BUSY, detail="x")) is None


def test_cache_key_normalises_text_and_host() -> None:
    k1 = make_cache_key("The  “quoted” claim — here", "https://www.example.com/a?x=1", "fp")
    k2 = make_cache_key('the "quoted" claim - here', "http://example.com/b", "fp")
    assert k1 == k2
    assert make_cache_key("the claim", "https://example.com", "fp2") != make_cache_key(
        "the claim", "https://example.com", "fp"
    )


async def test_run_gate_times_out_and_tracks_in_flight() -> None:
    seen: list[int] = []
    gate = RunGate(1, 0.02, on_change=seen.append)
    await gate.acquire()
    with pytest.raises(ServiceBusy):
        await gate.acquire()
    gate.release()
    await gate.acquire()
    gate.release()
    assert seen == [1, 0, 1, 0]
    assert gate.in_flight == 0
