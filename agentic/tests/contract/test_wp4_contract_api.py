"""CT-01..10, CT-14 (DESIGN §18.4): JSON API contract against an injected fake runner."""

import asyncio
import json
from collections.abc import Callable
from types import ModuleType
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from claimtrace_agent.models.api import ErrorEnvelope, HealthResponse, ReadyResponse
from claimtrace_agent.models.common import ClaimType, ErrorFlag, RequestErrorCode
from claimtrace_agent.models.domain import VerificationResult

pytestmark = pytest.mark.contract

EXT_ORIGIN = "chrome-extension://abcdefghijklmnop"
AppFactory = Callable[..., FastAPI]
ClientFactory = Callable[..., httpx.AsyncClient]


def assert_envelope(resp: httpx.Response, status: int, code: str) -> dict[str, Any]:
    assert resp.status_code == status, resp.text
    body = resp.json()
    ErrorEnvelope.model_validate(body)
    assert body["error"] == code
    assert set(body) == {"error", "detail", "request_id", "retry_after_seconds"}
    assert body["request_id"] == resp.headers["x-request-id"]
    return body


async def test_ct_01_verify_returns_verification_result(client: httpx.AsyncClient, svc: ModuleType) -> None:
    resp = await client.post("/api/verify", json=svc.make_body())
    assert resp.status_code == 200
    result = VerificationResult.model_validate(resp.json())
    assert resp.headers["x-request-id"]
    assert result.request_id == resp.headers["x-request-id"]
    assert result.cache_hit is False


async def test_ct_01b_client_request_id_is_honoured(client: httpx.AsyncClient, svc: ModuleType) -> None:
    resp = await client.post("/api/verify", json=svc.make_body(), headers={"X-Request-ID": "client-req-0001"})
    assert resp.headers["x-request-id"] == "client-req-0001"
    assert resp.json()["request_id"] == "client-req-0001"
    bad = await client.post("/api/verify", json=svc.make_body("x" * 30), headers={"X-Request-ID": "bad id!"})
    assert bad.headers["x-request-id"] != "bad id!"


async def test_ct_02_health_shape(client: httpx.AsyncClient) -> None:
    resp = await client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "version": "2.0.0", "schema_version": "agentic-1"}
    HealthResponse.model_validate(resp.json())


async def test_ct_02_ready_with_scripted_config(
    make_app: AppFactory, client_for: ClientFactory, tmp_path: Any
) -> None:
    script = tmp_path / "script.json"
    script.write_text("[]", encoding="utf-8")
    app = make_app(
        llm_provider_fast="scripted",
        llm_provider_smart="scripted",
        anthropic_api_key=None,
        scripted_fixture_path=str(script),
        serper_api_key=None,
        snapshot_mode="replay",
    )
    async with client_for(app) as c:
        resp = await c.get("/ready")
    assert resp.status_code == 200, resp.text
    body = ReadyResponse.model_validate(resp.json())
    assert body.status == "ready"
    assert body.checks.config and body.checks.llm and body.checks.search
    assert body.reason is None


async def test_ct_02_ready_reports_missing_keys(make_app: AppFactory, client_for: ClientFactory) -> None:
    app = make_app(anthropic_api_key=None, serper_api_key=None)
    async with client_for(app) as c:
        resp = await c.get("/ready")
    assert resp.status_code == 503
    body = ReadyResponse.model_validate(resp.json())
    assert body.status == "not_ready"
    assert body.checks.llm is False
    assert body.checks.search is False
    assert body.checks.config is False
    assert body.reason and "ANTHROPIC_API_KEY" in body.reason
    assert "sk-ant" not in resp.text


async def test_ct_02_ready_search_only_missing(make_app: AppFactory, client_for: ClientFactory) -> None:
    app = make_app(serper_api_key=None)
    async with client_for(app) as c:
        resp = await c.get("/ready")
    body = resp.json()
    assert resp.status_code == 503
    assert body["checks"] == {"config": False, "llm": True, "search": False}
    assert "search backend key" in body["reason"]


@pytest.mark.parametrize(
    "payload",
    [
        {"highlighted_text": "too short", "source_url": "https://a.example.com/x"},
        {"highlighted_text": "A long enough sentence about things.", "source_url": "ftp://a.example.com"},
        {"highlighted_text": "A long enough sentence about things.", "source_url": "not a url"},
        {"source_url": "https://a.example.com/x"},
        {
            "highlighted_text": "A long enough sentence about things.",
            "source_url": "https://a.example.com/x",
            "options": {"max_claims": 9},
        },
        [1, 2, 3],
    ],
)
async def test_ct_03_validation_error_envelope(client: httpx.AsyncClient, payload: Any) -> None:
    resp = await client.post("/api/verify", json=payload)
    body = assert_envelope(resp, 422, "validation_error")
    assert body["detail"].startswith("Request body is invalid: ")
    assert len(body["detail"]) <= len("Request body is invalid: ") + 200


async def test_ct_03_validation_detail_never_echoes_text(client: httpx.AsyncClient) -> None:
    resp = await client.post(
        "/api/verify", json={"highlighted_text": "secretword", "source_url": "javascript:x"}
    )
    body = assert_envelope(resp, 422, "validation_error")
    assert "secretword" not in resp.text and "javascript" not in body["detail"]
    assert "highlighted_text" in body["detail"]


async def test_ct_03_malformed_json(client: httpx.AsyncClient) -> None:
    resp = await client.post(
        "/api/verify", content=b"{not json", headers={"content-type": "application/json"}
    )
    body = assert_envelope(resp, 422, "validation_error")
    assert "malformed JSON" in body["detail"]


async def test_ct_03_body_over_8kb(client: httpx.AsyncClient, svc: ModuleType) -> None:
    body = svc.make_body()
    body["padding"] = "x" * 9000
    resp = await client.post("/api/verify", content=json.dumps(body).encode())
    assert_envelope(resp, 422, "validation_error")

    async def chunks() -> Any:  # no Content-Length: limit enforced while streaming
        for _ in range(10):
            yield b"x" * 1000

    resp2 = await client.post("/api/verify", content=chunks())
    assert_envelope(resp2, 422, "validation_error")


@pytest.mark.parametrize(
    ("method", "path", "kwargs"),
    [
        ("POST", "/api/verify", {"json": {}}),
        ("POST", "/api/verify/stream", {"json": {}}),
        ("POST", "/api/verify", {"content": b"]["}),
        ("GET", "/api/verify", {}),
        ("GET", "/nope", {}),
        ("POST", "/health", {}),
        ("POST", "/api/verify", {"json": {"x": 1}, "headers": {"Origin": "https://evil.example.com"}}),
    ],
)
async def test_ct_04_never_bare_detail(
    client: httpx.AsyncClient, method: str, path: str, kwargs: Any
) -> None:
    resp = await client.request(method, path, **kwargs)
    assert resp.status_code >= 400
    body = resp.json()
    assert set(body) != {"detail"}
    ErrorEnvelope.model_validate(body)


@pytest.mark.parametrize(
    ("method", "path", "status"),
    [("GET", "/nope", 404), ("GET", "/api/verify", 405), ("POST", "/health", 405)],
)
async def test_ct_04_routing_errors_are_not_found(
    client: httpx.AsyncClient, method: str, path: str, status: int
) -> None:
    # DESIGN §0 wp7.1 — 404/405 use the not_found code and keep their HTTP status
    resp = await client.request(method, path)
    body = assert_envelope(resp, status, "not_found")
    assert body["retry_after_seconds"] is None


async def test_ct_04_runner_exception_is_internal_error(
    make_app: AppFactory, client_for: ClientFactory, svc: ModuleType
) -> None:
    app = make_app(runner=svc.FakeRunner(raise_exc=RuntimeError("boom " + svc.SECRET_TEXT)))
    async with client_for(app) as c:
        resp = await c.post("/api/verify", json=svc.make_body())
    body = assert_envelope(resp, 500, "internal_error")
    assert body["detail"] == "Unexpected server error."
    assert svc.SECRET_TEXT not in resp.text


async def test_ct_04_unhandled_route_exception_is_internal_error(
    make_app: AppFactory, client_for: ClientFactory
) -> None:
    app = make_app()

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("kaboom")

    async with client_for(app) as c:
        resp = await c.get("/boom")
    assert_envelope(resp, 500, "internal_error")


async def test_ct_05_no_claims(make_app: AppFactory, client_for: ClientFactory, svc: ModuleType) -> None:
    app = make_app(runner=svc.FakeRunner(outcome=svc.failure(RequestErrorCode.NO_CLAIMS)))
    async with client_for(app) as c:
        resp = await c.post("/api/verify", json=svc.make_body())
    body = assert_envelope(resp, 422, "no_claims")
    assert body["detail"] == "No checkable factual claims were found in the selected text."
    assert svc.SECRET_TEXT not in resp.text


async def test_ct_06_language_not_supported(
    make_app: AppFactory, client_for: ClientFactory, svc: ModuleType
) -> None:
    app = make_app(runner=svc.FakeRunner(outcome=svc.failure(RequestErrorCode.LANGUAGE_NOT_SUPPORTED)))
    async with client_for(app) as c:
        resp = await c.post("/api/verify", json=svc.make_body())
    body = assert_envelope(resp, 422, "language_not_supported")
    assert body["detail"] == "Only English text is supported."


async def test_ct_07_llm_unavailable(
    make_app: AppFactory, client_for: ClientFactory, svc: ModuleType
) -> None:
    app = make_app(runner=svc.FakeRunner(outcome=svc.failure(RequestErrorCode.LLM_UNAVAILABLE)))
    async with client_for(app) as c:
        resp = await c.post("/api/verify", json=svc.make_body())
    body = assert_envelope(resp, 503, "llm_unavailable")
    assert body["retry_after_seconds"] == 30
    assert resp.headers["retry-after"] == "30"


async def test_ct_08_rate_limit_21st_request(
    make_app: AppFactory, client_for: ClientFactory, svc: ModuleType
) -> None:
    app = make_app()
    async with client_for(app) as c:
        for i in range(20):
            ok = await c.post("/api/verify", json=svc.make_body(f"{svc.SECRET_TEXT} variant {i}"))
            assert ok.status_code == 200
        resp = await c.post("/api/verify", json=svc.make_body())
        body = assert_envelope(resp, 429, "rate_limit_exceeded")
        assert body["retry_after_seconds"] is not None and 1 <= body["retry_after_seconds"] <= 3600
        assert resp.headers["retry-after"] == str(body["retry_after_seconds"])
        # the stream endpoint shares the same limiter (pre-start JSON envelope)
        resp_s = await c.post("/api/verify/stream", json=svc.make_body())
        assert_envelope(resp_s, 429, "rate_limit_exceeded")
    async with client_for(app, ip="198.51.100.9") as other:  # a different IP is unaffected
        assert (await other.post("/api/verify", json=svc.make_body())).status_code == 200


async def test_ct_09_forbidden_origin(client: httpx.AsyncClient, svc: ModuleType) -> None:
    resp = await client.post(
        "/api/verify", json=svc.make_body(), headers={"Origin": "https://evil.example.com"}
    )
    body = assert_envelope(resp, 403, "forbidden_origin")
    assert body["detail"] == "Origin not allowed."
    pre = await client.options(
        "/api/verify",
        headers={"Origin": "https://evil.example.com", "Access-Control-Request-Method": "POST"},
    )
    assert pre.status_code == 403
    assert "access-control-allow-origin" not in pre.headers


async def test_ct_09_allowed_and_missing_origin(client: httpx.AsyncClient, svc: ModuleType) -> None:
    allowed = await client.post("/api/verify", json=svc.make_body(), headers={"Origin": EXT_ORIGIN})
    assert allowed.status_code == 200
    assert allowed.headers["access-control-allow-origin"] == EXT_ORIGIN
    assert "x-request-id" in allowed.headers["access-control-expose-headers"].lower()
    pre = await client.options(
        "/api/verify/stream",
        headers={
            "Origin": EXT_ORIGIN,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )
    assert pre.status_code == 200
    no_origin = await client.post("/api/verify", json=svc.make_body(svc.SECRET_TEXT + " again"))
    assert no_origin.status_code == 200
    health = await client.get("/health", headers={"Origin": "https://evil.example.com"})
    assert health.status_code == 200  # origin check applies to /api/* only


async def test_ct_09_dev_origin_only_in_dev(
    make_app: AppFactory, client_for: ClientFactory, svc: ModuleType
) -> None:
    headers = {"Origin": "http://localhost:5173"}
    async with client_for(make_app(env="dev")) as dev:
        assert (await dev.post("/api/verify", json=svc.make_body(), headers=headers)).status_code == 200
    async with client_for(make_app(env="test")) as test:
        assert (await test.post("/api/verify", json=svc.make_body(), headers=headers)).status_code == 403


async def test_ct_10_service_busy(make_app: AppFactory, client_for: ClientFactory, svc: ModuleType) -> None:
    release = asyncio.Event()
    release.set()
    runner = svc.FakeRunner(release=release)
    app = make_app(runner=runner, max_concurrent_runs=1, run_queue_timeout_s=0.05)
    cached = svc.make_body(svc.SECRET_TEXT + " cached")
    async with client_for(app) as c:
        assert (await c.post("/api/verify", json=cached)).status_code == 200  # prime the cache
        release.clear()
        runner.started.clear()
        first = asyncio.create_task(c.post("/api/verify", json=svc.make_body()))
        await asyncio.wait_for(runner.started.wait(), 2)
        assert app.state.ctx.gate.in_flight == 1
        busy = await c.post("/api/verify", json=svc.make_body(svc.SECRET_TEXT + " other"))
        body = assert_envelope(busy, 503, "service_busy")
        assert body["retry_after_seconds"] == 10
        assert busy.headers["retry-after"] == "10"
        busy_s = await c.post("/api/verify/stream", json=svc.make_body(svc.SECRET_TEXT + " other"))
        assert_envelope(busy_s, 503, "service_busy")
        # a cache hit bypasses the saturated gate
        hit = await c.post("/api/verify", json=cached)
        assert hit.status_code == 200 and hit.json()["cache_hit"] is True
        release.set()
        assert (await first).status_code == 200
    assert app.state.ctx.gate.in_flight == 0


async def test_ct_14_identical_request_is_cache_hit(
    make_app: AppFactory, client_for: ClientFactory, svc: ModuleType
) -> None:
    runner = svc.FakeRunner()
    app = make_app(runner=runner)
    async with client_for(app) as c:
        first = await c.post("/api/verify", json=svc.make_body())
        # same text modulo case/whitespace, same host, different path → same key
        second = await c.post(
            "/api/verify",
            json=svc.make_body("  " + svc.SECRET_TEXT.upper() + " ", "https://www.news.example.com/other"),
        )
    assert first.json()["cache_hit"] is False
    assert second.status_code == 200
    body = second.json()
    assert body["cache_hit"] is True
    assert body["request_id"] == second.headers["x-request-id"] != first.json()["request_id"]
    assert body["trace"] == first.json()["trace"]
    assert len(runner.calls) == 1


async def test_ct_14_different_fingerprint_misses(
    make_app: AppFactory, client_for: ClientFactory, svc: ModuleType
) -> None:
    app1 = make_app()
    app2 = make_app(llm_model_smart="claude-sonnet-5-5")
    assert app1.state.ctx.fingerprint != app2.state.ctx.fingerprint
    app2.state.ctx.cache = app1.state.ctx.cache  # shared storage: only the fingerprint differs
    async with client_for(app1) as c1:
        assert (await c1.post("/api/verify", json=svc.make_body())).json()["cache_hit"] is False
    async with client_for(app2) as c2:
        assert (await c2.post("/api/verify", json=svc.make_body())).json()["cache_hit"] is False
    assert len(app1.state.ctx.cache) == 2


async def test_ct_14_errored_results_not_cached(
    make_app: AppFactory, client_for: ClientFactory, svc: ModuleType
) -> None:
    runner = svc.FakeRunner(outcome=lambda rid: svc.make_result(rid, error_flag=ErrorFlag.TIMEOUT))
    app = make_app(runner=runner)
    async with client_for(app) as c:
        for _ in range(2):
            resp = await c.post("/api/verify", json=svc.make_body())
            assert resp.json()["cache_hit"] is False
    assert len(runner.calls) == 2
    snap = svc.FakeRunner(outcome=lambda rid: svc.make_result(rid, degradations=["snapshot_miss"]))
    app2 = make_app(runner=snap)
    async with client_for(app2) as c:
        await c.post("/api/verify", json=svc.make_body())
        await c.post("/api/verify", json=svc.make_body())
    assert len(snap.calls) == 2
    for code in (RequestErrorCode.LLM_UNAVAILABLE, RequestErrorCode.INTERNAL_ERROR):
        r = svc.FakeRunner(outcome=svc.failure(code))
        async with client_for(make_app(runner=r)) as c:
            await c.post("/api/verify", json=svc.make_body())
            await c.post("/api/verify", json=svc.make_body())
        assert len(r.calls) == 2


async def test_ct_14_negative_cache_for_no_claims(
    make_app: AppFactory, client_for: ClientFactory, svc: ModuleType
) -> None:
    runner = svc.FakeRunner(outcome=svc.failure(RequestErrorCode.NO_CLAIMS))
    app = make_app(runner=runner)
    async with client_for(app) as c:
        a = await c.post("/api/verify", json=svc.make_body())
        b = await c.post("/api/verify", json=svc.make_body())
    assert_envelope(a, 422, "no_claims")
    assert_envelope(b, 422, "no_claims")
    assert len(runner.calls) == 1
    entry = app.state.ctx.cache.get(next(iter(app.state.ctx.cache._entries)))
    assert entry.ttl == 3600


async def test_ct_14_historical_ttl(make_app: AppFactory, client_for: ClientFactory, svc: ModuleType) -> None:
    runner = svc.FakeRunner(outcome=lambda rid: svc.make_result(rid, claim_type=ClaimType.HISTORICAL))
    app = make_app(runner=runner)
    async with client_for(app) as c:
        await c.post("/api/verify", json=svc.make_body())
    (entry,) = app.state.ctx.cache._entries.values()
    assert entry.ttl == 86400


async def test_ct_14_inflight_dedup_runs_pipeline_once(
    make_app: AppFactory, client_for: ClientFactory, svc: ModuleType
) -> None:
    release = asyncio.Event()
    runner = svc.FakeRunner(release=release)
    app = make_app(runner=runner, max_concurrent_runs=1, run_queue_timeout_s=0.05)
    async with client_for(app) as c:
        first = asyncio.create_task(c.post("/api/verify", json=svc.make_body()))
        await asyncio.wait_for(runner.started.wait(), 2)
        second = asyncio.create_task(c.post("/api/verify", json=svc.make_body()))
        await asyncio.sleep(0.1)  # follower waits on the leader (and never needs the full gate)
        release.set()
        r1, r2 = await first, await second
    assert r1.status_code == r2.status_code == 200
    assert len(runner.calls) == 1
    assert r1.json()["cache_hit"] is False
    assert r2.json()["cache_hit"] is True
    assert r2.json()["request_id"] == r2.headers["x-request-id"]


async def test_ct_14_inflight_dedup_uncacheable_result_shared(
    make_app: AppFactory, client_for: ClientFactory, svc: ModuleType
) -> None:
    release = asyncio.Event()
    runner = svc.FakeRunner(release=release, outcome=svc.failure(RequestErrorCode.LLM_UNAVAILABLE))
    app = make_app(runner=runner)
    async with client_for(app) as c:
        first = asyncio.create_task(c.post("/api/verify", json=svc.make_body()))
        await asyncio.wait_for(runner.started.wait(), 2)
        second = asyncio.create_task(c.post("/api/verify", json=svc.make_body()))
        await asyncio.sleep(0.05)
        release.set()
        r1, r2 = await first, await second
    assert_envelope(r1, 503, "llm_unavailable")
    assert_envelope(r2, 503, "llm_unavailable")
    assert len(runner.calls) == 1
    assert len(app.state.ctx.cache) == 0


async def test_ct_14_runner_receives_deps_and_options(
    make_app: AppFactory, client_for: ClientFactory, svc: ModuleType
) -> None:
    deps = object()
    runner = svc.FakeRunner()
    app = make_app(runner=runner, deps=deps)
    async with client_for(app) as c:
        await c.post("/api/verify", json=svc.make_body(max_claims=2))
    (call,) = runner.calls
    assert call["deps"] is deps
    assert call["options"].max_claims == 2
    assert call["text"] == svc.SECRET_TEXT
