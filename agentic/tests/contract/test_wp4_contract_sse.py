"""CT-11, CT-12 (DESIGN §18.4, §14.3): SSE stream contract."""

import json
from collections.abc import Callable
from types import ModuleType
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from claimtrace_agent.models.api import ErrorEnvelope
from claimtrace_agent.models.common import RequestErrorCode
from claimtrace_agent.models.domain import VerificationResult
from claimtrace_agent.models.trace import TraceEvent

pytestmark = pytest.mark.contract

AppFactory = Callable[..., FastAPI]
ClientFactory = Callable[..., httpx.AsyncClient]


async def _stream(c: httpx.AsyncClient, body: dict[str, Any]) -> httpx.Response:
    return await c.post("/api/verify/stream", json=body)


async def test_ct_11_frames_ids_terminal_public_only(client: httpx.AsyncClient, svc: ModuleType) -> None:
    resp = await _stream(client, svc.make_body())
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "text/event-stream; charset=utf-8"
    assert resp.headers["cache-control"] == "no-cache"
    assert resp.headers["x-accel-buffering"] == "no"
    assert resp.headers["x-request-id"]
    frames = svc.parse_sse(resp.text)
    trace_frames = [f for f in frames if f["event"] == "trace"]
    terminal = [f for f in frames if f["event"] in ("result", "error")]
    assert len(terminal) == 1 and frames[-1] is terminal[0] and terminal[0]["event"] == "result"
    assert terminal[0]["id"] is None
    events = [TraceEvent.model_validate_json(f["data"]) for f in trace_frames]
    ids = [f["id"] for f in trace_frames]
    assert ids == [e.seq for e in events]
    assert ids == sorted(ids) and len(set(ids)) == len(ids)
    assert all(e.visibility == "public" for e in events)
    assert all(e.request_id == resp.headers["x-request-id"] for e in events)
    types = [e.type.value for e in events]
    assert types[0] == "run_started" and types[-1] == "run_finished"
    assert "stage_started" not in types  # the only internal event in the script
    result = VerificationResult.model_validate_json(terminal[0]["data"])
    assert result.request_id == resp.headers["x-request-id"]
    # every raw block is a well-formed frame: "event:" first, then optional "id:", then data lines
    for block in [b for b in resp.text.split("\n\n") if b.strip()]:
        assert block.startswith(("event: ", ": "))


async def test_ct_11_internal_trace_requires_both_flags(
    make_app: AppFactory, client_for: ClientFactory, svc: ModuleType
) -> None:
    async with client_for(make_app(expose_internal_trace=True)) as c:
        resp = await _stream(c, svc.make_body(include_internal_trace=True))
        types = [json.loads(f["data"])["type"] for f in svc.parse_sse(resp.text) if f["event"] == "trace"]
        assert "stage_started" in types
    async with client_for(make_app(expose_internal_trace=False)) as c:
        resp = await _stream(c, svc.make_body(include_internal_trace=True))
        types = [json.loads(f["data"])["type"] for f in svc.parse_sse(resp.text) if f["event"] == "trace"]
        assert "stage_started" not in types


async def test_ct_11_cache_hit_path(make_app: AppFactory, client_for: ClientFactory, svc: ModuleType) -> None:
    runner = svc.FakeRunner()
    app = make_app(runner=runner)
    async with client_for(app) as c:
        first = await c.post("/api/verify", json=svc.make_body())
        resp = await _stream(c, svc.make_body())
    frames = svc.parse_sse(resp.text)
    assert [f["event"] for f in frames] == ["trace", "result"]
    event = TraceEvent.model_validate_json(frames[0]["data"])
    assert event.type.value == "cache_hit"
    assert event.data["age_s"] >= 0
    result = VerificationResult.model_validate_json(frames[1]["data"])
    assert result.cache_hit is True
    assert result.request_id == resp.headers["x-request-id"] != first.json()["request_id"]
    assert len(runner.calls) == 1


async def test_ct_11_stream_result_is_cached_for_json(
    make_app: AppFactory, client_for: ClientFactory, svc: ModuleType
) -> None:
    runner = svc.FakeRunner()
    async with client_for(make_app(runner=runner)) as c:
        await _stream(c, svc.make_body())
        again = await c.post("/api/verify", json=svc.make_body())
    assert again.json()["cache_hit"] is True
    assert len(runner.calls) == 1


@pytest.mark.parametrize(
    ("code", "status"),
    [
        (RequestErrorCode.NO_CLAIMS, 422),
        (RequestErrorCode.LANGUAGE_NOT_SUPPORTED, 422),
        (RequestErrorCode.LLM_UNAVAILABLE, 503),
    ],
)
async def test_ct_12_post_start_error_is_error_event(
    make_app: AppFactory, client_for: ClientFactory, svc: ModuleType, code: RequestErrorCode, status: int
) -> None:
    app = make_app(runner=svc.FakeRunner(outcome=svc.failure(code)))
    async with client_for(app) as c:
        resp = await _stream(c, svc.make_body())
    assert resp.status_code == 200
    frames = svc.parse_sse(resp.text)
    assert frames[-1]["event"] == "error"
    assert sum(f["event"] in ("result", "error") for f in frames) == 1
    env = ErrorEnvelope.model_validate_json(frames[-1]["data"])
    assert env.error == code
    assert env.request_id == resp.headers["x-request-id"]
    assert svc.SECRET_TEXT not in frames[-1]["data"]
    if code == RequestErrorCode.LLM_UNAVAILABLE:
        assert env.retry_after_seconds == 30


async def test_ct_12_runner_crash_is_internal_error_event(
    make_app: AppFactory, client_for: ClientFactory, svc: ModuleType
) -> None:
    app = make_app(runner=svc.FakeRunner(raise_exc=RuntimeError("x")))
    async with client_for(app) as c:
        resp = await _stream(c, svc.make_body())
    frames = svc.parse_sse(resp.text)
    assert frames[-1]["event"] == "error"
    assert json.loads(frames[-1]["data"])["error"] == "internal_error"


@pytest.mark.parametrize(
    ("body", "headers", "status", "code"),
    [
        ({"highlighted_text": "short", "source_url": "https://a.example.com"}, {}, 422, "validation_error"),
        (None, {"Origin": "https://evil.example.com"}, 403, "forbidden_origin"),
    ],
)
async def test_ct_12_pre_start_error_is_json_envelope(
    client: httpx.AsyncClient, svc: ModuleType, body: Any, headers: dict[str, str], status: int, code: str
) -> None:
    resp = await client.post("/api/verify/stream", json=body or svc.make_body(), headers=headers)
    assert resp.status_code == status
    assert resp.headers["content-type"].startswith("application/json")
    assert resp.json()["error"] == code
