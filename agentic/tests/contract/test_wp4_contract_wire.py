"""WP5 wire-format requirements (docs/amendments/WP5.md Q1/Q2; DESIGN §14.2, §14.3, §14.4).

Q1: every field is present on the wire (no exclude_none / exclude_defaults) in the JSON
response, the SSE `result` frame and `trace` frames. Q2: the SSE `error` frame is an ErrorEnvelope.
Check: re-dumping a validated payload must reproduce it exactly; a missing key would be filled
by its default on re-dump and the comparison would fail.
"""

import json
from collections.abc import Callable
from types import ModuleType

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


def test_wp5_q1_wire_helper_detects_missing_keys(svc: ModuleType) -> None:
    full = svc.make_result().model_dump(mode="json")
    pruned = svc.make_result().model_dump(mode="json")
    del pruned["cache_hit"]  # what exclude_defaults / exclude_none would drop
    del pruned["verdicts"][0]["reasoning_chain"]["arbiter_note"]
    assert VerificationResult.model_validate(full).model_dump(mode="json") == full
    assert VerificationResult.model_validate(pruned).model_dump(mode="json") != pruned


async def test_wp5_q1_json_response_has_every_field(client: httpx.AsyncClient, svc: ModuleType) -> None:
    body = (await client.post("/api/verify", json=svc.make_body())).json()
    assert body == VerificationResult.model_validate(body).model_dump(mode="json")
    verdict = body["verdicts"][0]
    for nullable in ("context_gap", "missing_context", "context", "intra_conflict"):
        assert nullable in verdict and verdict[nullable] is None
    assert verdict["reasoning_chain"]["arbiter_note"] is None
    assert body["verdicts"][0]["queries"][0]["error"] is None


async def test_wp5_q1_sse_result_and_trace_frames_have_every_field(
    client: httpx.AsyncClient, svc: ModuleType
) -> None:
    frames = svc.parse_sse((await client.post("/api/verify/stream", json=svc.make_body())).text)
    result = json.loads(frames[-1]["data"])
    assert frames[-1]["event"] == "result"
    assert result == VerificationResult.model_validate(result).model_dump(mode="json")
    traces = [json.loads(f["data"]) for f in frames if f["event"] == "trace"]
    assert traces
    for event in traces:
        assert event == TraceEvent.model_validate(event).model_dump(mode="json")
        assert {"stage", "agent", "claim_id", "turn", "visibility", "data"} <= set(event)
    run_started = next(e for e in traces if e["type"] == "run_started")
    assert run_started["agent"] is None and run_started["turn"] is None  # nulls kept
    tool_result = next(e for e in traces if e["type"] == "tool_result")
    assert tool_result["data"]["skipped"] is False  # payload defaults kept


async def test_wp5_q2_sse_error_frame_is_error_envelope(
    make_app: AppFactory, client_for: ClientFactory, svc: ModuleType
) -> None:
    app = make_app(runner=svc.FakeRunner(outcome=svc.failure(RequestErrorCode.NO_CLAIMS)))
    async with client_for(app) as c:
        resp = await c.post("/api/verify/stream", json=svc.make_body())
    frame = svc.parse_sse(resp.text)[-1]
    assert frame["event"] == "error"
    payload = json.loads(frame["data"])
    assert payload == ErrorEnvelope.model_validate(payload).model_dump(mode="json")
    assert set(payload) == {"error", "detail", "request_id", "retry_after_seconds"}
    assert payload["retry_after_seconds"] is None
    assert payload["error"] == "no_claims"
    assert payload["request_id"] == resp.headers["x-request-id"]
