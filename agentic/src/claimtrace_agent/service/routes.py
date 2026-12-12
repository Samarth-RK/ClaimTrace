"""Routes (DESIGN §14.1 to §14.5): /api/verify, /api/verify/stream, /health, /ready, /metrics."""

import asyncio
import contextlib
import json
import logging
import secrets
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import ValidationError

from claimtrace_agent import __version__
from claimtrace_agent.config import Settings, search_keys_present, startup_validation
from claimtrace_agent.logging_setup import hash_text
from claimtrace_agent.models.api import HealthResponse, ReadyChecks, ReadyResponse, VerifyRequest
from claimtrace_agent.models.common import RequestErrorCode
from claimtrace_agent.models.domain import RequestFailure, VerificationResult
from claimtrace_agent.models.trace import CacheHitData, TraceEventType
from claimtrace_agent.providers.registry import ProviderRegistry
from claimtrace_agent.service.cache import CacheEntry, Outcome, ResultCache, make_cache_key
from claimtrace_agent.service.concurrency import RunGate, ServiceBusy
from claimtrace_agent.service.errors import (
    ERROR_MAP,
    envelope_response,
    failure_envelope,
    summarize_validation_error,
    validation_detail,
)
from claimtrace_agent.service.metrics import CONTENT_TYPE, ServiceMetrics
from claimtrace_agent.service.middleware import BodyTooLarge, read_limited_body
from claimtrace_agent.service.ratelimit import RateLimiter, client_ip, ip_hash
from claimtrace_agent.service.sse import TraceEventQueue, stream_verification
from claimtrace_agent.tracing import TraceEmitter, TraceSink, type_name

logger = logging.getLogger("claimtrace_agent.service")

Runner = Callable[..., Awaitable[VerificationResult | RequestFailure]]  # DESIGN §14.8
EP_VERIFY = "verify"
EP_STREAM = "verify_stream"

router = APIRouter()


@dataclass
class ServiceContext:  # DESIGN §14.8 — per-app state shared by all requests (one limiter, one cache)
    settings: Settings
    metrics: ServiceMetrics
    cache: ResultCache
    limiter: RateLimiter
    gate: RunGate
    fingerprint: str
    ip_salt: str
    get_runner: Callable[[], Runner]
    get_deps: Callable[[], Awaitable[Any]]
    ready_llm_problem: str | None = None
    ready_llm_checked: bool = False
    stream_poll_interval_s: float = 0.5
    _ready_lock: asyncio.Lock = field(default_factory=asyncio.Lock)


def _ctx(request: Request) -> ServiceContext:
    ctx: ServiceContext = request.app.state.ctx
    return ctx


def _rid(request: Request) -> str:
    return str(request.state.request_id)


# ---------------------------------------------------------------- request preparation


@dataclass
class Prepared:  # DESIGN §14.2 — a validated, rate-limited request
    request_id: str
    body: VerifyRequest
    key: str
    started: float
    include_internal: bool


@dataclass
class Plan:  # DESIGN §14.6 — how this request obtains its outcome
    kind: Literal["hit", "follow", "lead"]
    entry: CacheEntry | None = None
    future: "asyncio.Future[Outcome] | None" = None


async def _prepare(request: Request, ctx: ServiceContext, endpoint: str) -> Prepared | JSONResponse:
    # DESIGN §14.2/§14.4/§14.7 — body limit → JSON → model → log → rate limit
    rid = _rid(request)
    started = time.monotonic()
    settings = ctx.settings
    try:
        raw = await read_limited_body(request, settings.max_body_bytes)
    except BodyTooLarge:
        return _fail_early(
            ctx, endpoint, RequestErrorCode.VALIDATION_ERROR, rid, validation_detail(["body too large"])
        )
    try:
        payload = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        return _fail_early(
            ctx, endpoint, RequestErrorCode.VALIDATION_ERROR, rid, validation_detail(["malformed JSON"])
        )
    try:
        body = VerifyRequest.model_validate(payload)
    except ValidationError as exc:
        return _fail_early(
            ctx, endpoint, RequestErrorCode.VALIDATION_ERROR, rid, summarize_validation_error(exc)
        )

    ip = client_ip(
        request, trust_proxy_headers=settings.trust_proxy_headers, trusted_hops=settings.trusted_proxy_hops
    )
    ip_h = ip_hash(ip, ctx.ip_salt)
    text_sha, text_len = hash_text(body.highlighted_text)
    # DESIGN §16.3 — never the text, the URL path or the raw IP
    logger.info(
        "request_received",
        extra={
            "request_id": rid,
            "endpoint": endpoint,
            "text_sha256": text_sha,
            "text_len": text_len,
            "source_host": urlsplit(body.source_url).hostname or "",
            "ip_hash": ip_h,
        },
    )
    retry_after = ctx.limiter.hit(ip_h)
    if retry_after is not None:
        return _fail_early(ctx, endpoint, RequestErrorCode.RATE_LIMIT_EXCEEDED, rid, retry_after=retry_after)

    include_internal = bool(
        settings.expose_internal_trace and body.options is not None and body.options.include_internal_trace
    )
    max_claims = body.options.max_claims if body.options is not None else 6
    key = make_cache_key(
        body.highlighted_text,
        body.source_url,
        ctx.fingerprint,
        max_claims=max_claims,
        include_internal=include_internal,
    )
    return Prepared(rid, body, key, started, include_internal)


def _fail_early(
    ctx: ServiceContext,
    endpoint: str,
    code: RequestErrorCode,
    rid: str,
    detail: str | None = None,
    *,
    retry_after: int | None = None,
) -> JSONResponse:
    # DESIGN §14.3 — pre-run failures are plain JSON envelopes on both endpoints
    ctx.metrics.record_request(endpoint, ERROR_MAP[code].status)
    return envelope_response(code, rid, detail=detail, retry_after_seconds=retry_after)


async def _plan(ctx: ServiceContext, prep: Prepared) -> Plan | RequestErrorCode:
    # DESIGN §14.6/§14.7 — cache hit → follower of an identical in-flight run → leader (holds the gate)
    entry = ctx.cache.get(prep.key)
    if entry is not None:
        ctx.metrics.cache_hits.inc()
        return Plan("hit", entry=entry)
    ctx.metrics.cache_misses.inc()
    future = ctx.cache.inflight(prep.key)
    if future is not None:
        return Plan("follow", future=future)
    try:
        await ctx.gate.acquire()
    except ServiceBusy:
        return RequestErrorCode.SERVICE_BUSY
    future = ctx.cache.inflight(prep.key)  # someone became leader while we queued
    if future is not None:
        ctx.gate.release()
        return Plan("follow", future=future)
    ctx.cache.begin(prep.key)
    return Plan("lead")


def _as_hit(value: Outcome, request_id: str, source_url: str) -> Outcome:
    # DESIGN §14.2 — cached result: cache_hit=true, the new request's id, the original trace summary.
    # §0 AUDIT-SEC-M-1: the requester's own source_url replaces the leader's (no per-user data
    # crosses requests; the key only shares the host).
    if isinstance(value, VerificationResult):
        return value.model_copy(
            update={"cache_hit": True, "request_id": request_id, "source_url": source_url}
        )
    return value


async def _run_pipeline(ctx: ServiceContext, prep: Prepared, trace: TraceEmitter) -> Outcome:
    # DESIGN §10.1 / §14.8 — the runner "never raises"; anything it does raise is internal_error
    try:
        runner = ctx.get_runner()
        deps = await ctx.get_deps()
        return await runner(
            prep.body.highlighted_text,
            prep.body.source_url,
            deps=deps,
            trace=trace,
            options=prep.body.options,
        )
    except Exception as exc:
        logger.error("run_failed", extra={"request_id": prep.request_id, "exc_type": type_name(exc)})
        return RequestFailure(code=RequestErrorCode.INTERNAL_ERROR, detail="Unexpected server error.")


async def _lead(ctx: ServiceContext, prep: Prepared, trace: TraceEmitter) -> Outcome:
    # DESIGN §14.6 — leader: run, cache, wake followers, record metrics; gate released in all cases
    try:
        outcome = await _run_pipeline(ctx, prep, trace)
    except BaseException:
        ctx.cache.abandon(prep.key)
        raise
    finally:
        ctx.gate.release()
    ctx.cache.finish(prep.key, outcome)
    ctx.metrics.record_run(outcome, trace.events)
    return outcome


async def _execute(ctx: ServiceContext, prep: Prepared, plan: Plan, trace: TraceEmitter) -> Outcome:
    # DESIGN §14.3/§14.6 — produce the outcome for a plan, emitting `cache_hit` on hits/follows
    if plan.kind == "lead":
        return await _lead(ctx, prep, trace)
    if plan.kind == "hit":
        assert plan.entry is not None  # noqa: S101
        trace.emit(TraceEventType.CACHE_HIT, data=CacheHitData(age_s=plan.entry.age_s(ctx.cache.now())))
        return _as_hit(plan.entry.value, prep.request_id, prep.body.source_url)
    assert plan.future is not None  # noqa: S101
    try:
        value = await asyncio.shield(plan.future)
    except asyncio.CancelledError:
        current = asyncio.current_task()
        if not plan.future.cancelled() or (current is not None and current.cancelling()):
            raise
        # the leader was abandoned (e.g. its SSE client left): run ourselves
        try:
            await ctx.gate.acquire()
        except ServiceBusy:
            return RequestFailure(code=RequestErrorCode.SERVICE_BUSY, detail="Server is busy.")
        ctx.cache.begin(prep.key)
        return await _lead(ctx, prep, trace)
    trace.emit(TraceEventType.CACHE_HIT, data=CacheHitData(age_s=0))
    return _as_hit(value, prep.request_id, prep.body.source_url)


def _status_of(outcome: Outcome | None) -> int:
    if outcome is None:
        return 499
    if isinstance(outcome, VerificationResult):
        return 200
    return ERROR_MAP[outcome.code].status


def _log_finished(prep: Prepared, outcome: Outcome | None, status: int) -> None:
    # DESIGN §16.3 — counts and enums only
    extra: dict[str, Any] = {
        "request_id": prep.request_id,
        "status": status,
        "duration_ms": int((time.monotonic() - prep.started) * 1000),
        "cache_hit": False,
    }
    if isinstance(outcome, VerificationResult):
        usage = outcome.trace.usage
        extra.update(
            claims=outcome.claims_processed,
            verdicts=[v.verdict.value for v in outcome.verdicts],
            llm_calls=outcome.trace.llm_calls,
            tokens=usage.input_tokens + usage.output_tokens,
            cost_usd=outcome.trace.estimated_cost_usd,
            cache_hit=outcome.cache_hit,
        )
    elif isinstance(outcome, RequestFailure):
        extra["error"] = outcome.code.value
    logger.info("request_finished", extra=extra)


class _GuardedStreamingResponse(StreamingResponse):  # DESIGN §14.3 — gate/in-flight cleanup guard
    """Runs `on_abort` when the response ends; it is a no-op once the stream body has started
    (the generator's own `finally` handles cleanup then)."""

    # DESIGN §14.3
    def __init__(self, content: Any, *, on_abort: Callable[[], None], **kwargs: Any) -> None:
        super().__init__(content, **kwargs)
        self._on_abort = on_abort

    # DESIGN §14.3
    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            self._on_abort()


# ---------------------------------------------------------------- endpoints


@router.post("/api/verify", response_model=None)
async def verify(request: Request) -> JSONResponse:  # DESIGN §14.2
    ctx = _ctx(request)
    prep = await _prepare(request, ctx, EP_VERIFY)
    if isinstance(prep, JSONResponse):
        return prep
    plan = await _plan(ctx, prep)
    if isinstance(plan, RequestErrorCode):
        _log_finished(prep, None, ERROR_MAP[plan].status)
        return _fail_early(ctx, EP_VERIFY, plan, prep.request_id)
    trace = TraceEmitter(prep.request_id)
    outcome = await _execute(ctx, prep, plan, trace)
    status = _status_of(outcome)
    ctx.metrics.record_request(EP_VERIFY, status, time.monotonic() - prep.started)
    _log_finished(prep, outcome, status)
    if isinstance(outcome, VerificationResult):
        return JSONResponse(outcome.model_dump(mode="json"))
    return envelope_response(outcome.code, prep.request_id)


@router.post("/api/verify/stream", response_model=None)
async def verify_stream(request: Request) -> Response:  # DESIGN §14.3
    ctx = _ctx(request)
    prep = await _prepare(request, ctx, EP_STREAM)
    if isinstance(prep, JSONResponse):
        return prep
    plan = await _plan(ctx, prep)
    if isinstance(plan, RequestErrorCode):
        _log_finished(prep, None, ERROR_MAP[plan].status)
        return _fail_early(ctx, EP_STREAM, plan, prep.request_id)
    trace = TraceEmitter(prep.request_id)
    ctx.metrics.record_request(EP_STREAM, 200)
    lead_plan = plan
    started = False

    async def run(sink: TraceSink) -> Outcome:
        nonlocal started
        started = True
        trace.add_sink(sink)
        return await _execute(ctx, prep, lead_plan, trace)

    def on_abort() -> None:
        # DESIGN §14.3 F28 — client left before the stream body ever started
        if started:
            return
        if lead_plan.kind == "lead":
            ctx.cache.abandon(prep.key)
            ctx.gate.release()
        ctx.metrics.sse_disconnects.inc()
        _log_finished(prep, None, 499)

    def on_disconnect() -> None:
        ctx.metrics.sse_disconnects.inc()

    def on_finish(outcome: Outcome | None) -> None:
        ctx.metrics.duration.labels(endpoint=EP_STREAM).observe(time.monotonic() - prep.started)
        _log_finished(prep, outcome, _status_of(outcome))

    stream = stream_verification(
        run,
        to_envelope=lambda failure: failure_envelope(failure, prep.request_id),
        is_disconnected=request.is_disconnected,
        on_disconnect=on_disconnect,
        on_finish=on_finish,
        ping_interval_s=ctx.settings.sse_ping_interval_s,
        poll_interval_s=ctx.stream_poll_interval_s,
        queue=TraceEventQueue(include_internal=prep.include_internal),
    )
    return _GuardedStreamingResponse(
        stream,
        on_abort=on_abort,
        media_type="text/event-stream; charset=utf-8",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"},
    )


@router.get("/health", response_model=None)
async def health() -> JSONResponse:  # DESIGN §14.5 — no I/O
    return JSONResponse(HealthResponse(version=__version__).model_dump(mode="json"))


async def _llm_problem(ctx: ServiceContext) -> str | None:
    # DESIGN §14.5 — every tier's provider constructs with a key (or is scripted/cassette); no network
    async with ctx._ready_lock:
        if not ctx.ready_llm_checked:
            registry = ProviderRegistry(ctx.settings)
            try:
                ctx.ready_llm_problem = registry.check()
            except Exception as exc:
                ctx.ready_llm_problem = f"provider construction failed ({type_name(exc)})"
            finally:
                with contextlib.suppress(Exception):
                    await registry.aclose()
            ctx.ready_llm_checked = True
        return ctx.ready_llm_problem


@router.get("/ready", response_model=None)
async def ready(request: Request) -> JSONResponse:  # DESIGN §14.5
    ctx = _ctx(request)
    settings = ctx.settings
    problems = startup_validation(settings)
    llm_problem = await _llm_problem(ctx)
    search_ok = settings.snapshot_mode == "replay" or search_keys_present(settings)
    checks = ReadyChecks(config=not problems, llm=llm_problem is None, search=search_ok)
    reason: str | None = None
    if problems:
        # DESIGN §14.5, §0 wp7.8 — first problem in full, plus how many more the log lists
        more = f" (+{len(problems) - 1} more config problem(s) in the config_problem log lines)"
        reason = f"config: {problems[0]}" + (more if len(problems) > 1 else "")
    elif llm_problem is not None:
        reason = f"llm: {llm_problem}"
    elif not search_ok:
        reason = (
            "search: no usable search backend key (SERPER/TAVILY/BRAVE_API_KEY) and SNAPSHOT_MODE!=replay"
        )
    ok = reason is None
    body = ReadyResponse(
        status="ready" if ok else "not_ready", version=__version__, checks=checks, reason=reason
    )
    return JSONResponse(body.model_dump(mode="json"), status_code=200 if ok else 503)


@router.get("/metrics", response_model=None)
async def metrics(request: Request) -> Response:  # DESIGN §14.1 — bearer METRICS_TOKEN when set
    ctx = _ctx(request)
    token = ctx.settings.metrics_token
    if token is not None:
        supplied = request.headers.get("authorization", "")
        expected = f"Bearer {token.get_secret_value()}"
        if not secrets.compare_digest(supplied.encode(), expected.encode()):
            return envelope_response(RequestErrorCode.UNAUTHORIZED, _rid(request))
    return Response(ctx.metrics.render(), media_type=CONTENT_TYPE)
