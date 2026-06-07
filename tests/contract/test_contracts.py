# §16.5 Contract tests — CT-01 through CT-06
import pytest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

from httpx import ASGITransport, AsyncClient

from app.main import app
from app.models import (
    ClaimVerdict,
    RankedSource,
    ReasoningChain,
    SourceRole,
    VerificationResult,
    Verdict,
)

_NOW = datetime.now(timezone.utc)


def _make_source() -> RankedSource:
    return RankedSource(
        url="https://reuters.com/article/1",
        title="Reuters article",
        snippet="Valid evidence snippet.",
        domain="reuters.com",
        retrieved_at=_NOW,
        published_at=None,
        credibility_score=7.5,
        relevance_score=8.0,
        recency_score=9.0,
        recency_estimated=False,
        composite_score=7.95,
        role=SourceRole.SUPPORTING,
        summary="Valid evidence snippet.",
        domain_unknown=False,
    )


def _make_mock_result() -> VerificationResult:
    chain = ReasoningChain(
        step_extraction="ECONOMIC claim",
        step_retrieval="10 sources retrieved",
        step_ranking="top 5 selected",
        step_context="No context gap",
        step_conflict="severity=0.0",
        step_metrics="support=0.8",
        step_verdict="VERIFIED rule fired",
        arbiter_note=None,
    )
    verdict = ClaimVerdict(
        claim_id="claim-1",
        claim_text="The unemployment rate fell to 3.7%.",
        verdict=Verdict.VERIFIED,
        confidence=0.75,
        verdict_rule="VERIFIED rule fired",
        reasoning_chain=chain,
        sources=[_make_source()],
        context_gap=None,
        error_flag=None,
    )
    return VerificationResult(
        request_id="req-1",
        source_url="https://example.com",
        claims_processed=1,
        verdicts=[verdict],
        inter_claim_conflicts=[],
        pipeline_duration_ms=2400,
        timestamp=_NOW,
    )


@pytest.fixture
def ext_headers():
    return {"Origin": "chrome-extension://test-extension-id"}


# CT-01: POST /api/verify 200 response schema matches §6.1
@pytest.mark.asyncio
async def test_ct_01_verify_200_schema(ext_headers):
    mock_result = _make_mock_result()
    mock_cache = MagicMock()
    mock_cache.get = AsyncMock(return_value=None)
    mock_cache.set = AsyncMock()
    mock_cache.make_key = MagicMock(return_value="key")

    with (
        patch("app.main.run_pipeline", new_callable=AsyncMock) as mock_pipeline,
        patch("app.main.get_cache", return_value=mock_cache),
        patch.dict(
            "os.environ",
            {"ALLOWED_EXTENSION_ORIGIN": "chrome-extension://test-extension-id"},
        ),
    ):
        mock_pipeline.return_value = mock_result
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.post(
                "/api/verify",
                json={
                    "highlighted_text": "The unemployment rate fell to 3.7% in October 2023.",
                    "source_url": "https://example.com",
                },
                headers=ext_headers,
            )

    assert response.status_code == 200
    data = response.json()
    assert "request_id" in data
    assert "verdicts" in data
    assert "claims_processed" in data
    assert "pipeline_duration_ms" in data
    assert "inter_claim_conflicts" in data
    assert isinstance(data["verdicts"], list)
    assert len(data["verdicts"]) >= 1
    v = data["verdicts"][0]
    assert v["verdict"] in [
        "VERIFIED",
        "FALSE",
        "DISPUTED",
        "MISLEADING_CONTEXT",
        "UNVERIFIABLE",
    ]
    assert "confidence" in v
    assert "reasoning_chain" in v
    assert "sources" in v


# CT-02: POST /api/verify with text < 20 chars → 422 with §6.1 error envelope
@pytest.mark.asyncio
async def test_ct_02_validation_error_422(ext_headers):
    with patch.dict(
        "os.environ",
        {"ALLOWED_EXTENSION_ORIGIN": "chrome-extension://test-extension-id"},
    ):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.post(
                "/api/verify",
                json={
                    "highlighted_text": "Too short",
                    "source_url": "https://example.com",
                },
                headers=ext_headers,
            )
    assert response.status_code == 422
    # §6.1 — body carries a machine-readable `error` code (not just `detail`)
    data = response.json()
    assert data["error"] == "validation_error"
    assert "detail" in data
    assert "request_id" in data


# CT-03: Rate limiting → 429 with Retry-After header (soft check — depends on env)
@pytest.mark.asyncio
async def test_ct_03_rate_limit_shape(ext_headers):
    mock_cache = MagicMock()
    mock_cache.get = AsyncMock(return_value=None)
    mock_cache.set = AsyncMock()
    mock_cache.make_key = MagicMock(return_value="key")

    with (
        patch("app.main.run_pipeline", new_callable=AsyncMock) as mock_pipeline,
        patch("app.main.get_cache", return_value=mock_cache),
        patch.dict(
            "os.environ",
            {"ALLOWED_EXTENSION_ORIGIN": "chrome-extension://test-extension-id"},
        ),
    ):
        mock_pipeline.return_value = _make_mock_result()
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            body = {
                "highlighted_text": "The unemployment rate fell to 3.7% in October 2023.",
                "source_url": "https://example.com",
            }
            await client.post("/api/verify", json=body, headers=ext_headers)
            response = await client.post("/api/verify", json=body, headers=ext_headers)

    # If rate limit triggered, response must include retry_after info
    if response.status_code == 429:
        data = response.json()
        assert "retry_after_seconds" in data or "Retry-After" in response.headers


# CT-04: POST /api/verify from non-extension origin → 403
@pytest.mark.asyncio
async def test_ct_04_forbidden_origin():
    with patch.dict(
        "os.environ",
        {"ALLOWED_EXTENSION_ORIGIN": "chrome-extension://test-extension-id"},
    ):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.post(
                "/api/verify",
                json={
                    "highlighted_text": "The unemployment rate fell to 3.7% in October 2023.",
                    "source_url": "https://example.com",
                },
                headers={"Origin": "https://evil.com"},
            )
    assert response.status_code == 403


# CT-05: GET /health and GET /ready → correct shapes
@pytest.mark.asyncio
async def test_ct_05_health_ready_shapes():
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        health = await client.get("/health")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"
        assert "version" in health.json()

        ready = await client.get("/ready")
        assert ready.status_code in [200, 503]
        assert "status" in ready.json()


# CT-07: cache hit returns the stored result with cache_hit=true (§6.1)
@pytest.mark.asyncio
async def test_ct_07_cache_hit_sets_flag(ext_headers):
    stored = _make_mock_result()  # cache_hit defaults to False
    mock_cache = MagicMock()
    mock_cache.get = AsyncMock(return_value=stored)
    mock_cache.set = AsyncMock()
    mock_cache.make_key = MagicMock(return_value="key")

    with (
        patch("app.main.run_pipeline", new_callable=AsyncMock) as mock_pipeline,
        patch("app.main.get_cache", return_value=mock_cache),
        patch.dict(
            "os.environ",
            {"ALLOWED_EXTENSION_ORIGIN": "chrome-extension://test-extension-id"},
        ),
    ):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.post(
                "/api/verify",
                json={
                    "highlighted_text": "The unemployment rate fell to 3.7% in October 2023.",
                    "source_url": "https://example.com",
                },
                headers=ext_headers,
            )

    assert response.status_code == 200
    assert response.json()["cache_hit"] is True
    mock_pipeline.assert_not_called()  # served from cache, no pipeline run


# CT-06: OpenAPI schema is generated and contains /api/verify
@pytest.mark.asyncio
async def test_ct_06_openapi_schema():
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get("/openapi.json")
    assert response.status_code == 200
    schema = response.json()
    assert "/api/verify" in schema["paths"]
    assert "post" in schema["paths"]["/api/verify"]


# CT-08: non-English input → 422 with error="language_not_supported" (§6.1, AC-19)
# The body must carry the machine-readable `error` code so the extension
# (api.ts reads body.error) can render the AC-19 English-only message.
@pytest.mark.asyncio
async def test_ct_08_language_not_supported_envelope(ext_headers):
    mock_cache = MagicMock()
    mock_cache.get = AsyncMock(return_value=None)
    mock_cache.set = AsyncMock()
    mock_cache.make_key = MagicMock(return_value="key")

    with (
        patch("app.main.run_pipeline", new_callable=AsyncMock) as mock_pipeline,
        patch("app.main.get_cache", return_value=mock_cache),
        patch.dict(
            "os.environ",
            {"ALLOWED_EXTENSION_ORIGIN": "chrome-extension://test-extension-id"},
        ),
    ):
        mock_pipeline.return_value = {"error": "language_not_supported"}
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.post(
                "/api/verify",
                json={
                    "highlighted_text": "Ceci est un texte en français de longueur suffisante.",
                    "source_url": "https://example.com",
                },
                headers=ext_headers,
            )

    assert response.status_code == 422
    data = response.json()
    assert data["error"] == "language_not_supported"
    assert "detail" in data
    assert "request_id" in data


# CT-09: no falsifiable claims → 422 with error="no_claims" (§6.1)
@pytest.mark.asyncio
async def test_ct_09_no_claims_envelope(ext_headers):
    mock_cache = MagicMock()
    mock_cache.get = AsyncMock(return_value=None)
    mock_cache.set = AsyncMock()
    mock_cache.make_key = MagicMock(return_value="key")

    with (
        patch("app.main.run_pipeline", new_callable=AsyncMock) as mock_pipeline,
        patch("app.main.get_cache", return_value=mock_cache),
        patch.dict(
            "os.environ",
            {"ALLOWED_EXTENSION_ORIGIN": "chrome-extension://test-extension-id"},
        ),
    ):
        mock_pipeline.return_value = {"error": "no_claims"}
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.post(
                "/api/verify",
                json={
                    "highlighted_text": "I think this is the best film ever made, honestly.",
                    "source_url": "https://example.com",
                },
                headers=ext_headers,
            )

    assert response.status_code == 422
    data = response.json()
    assert data["error"] == "no_claims"
    assert "detail" in data
    assert "request_id" in data


# CT-10: LLM provider down at extraction → 503 with error="llm_unavailable" (§6.1, NFR-8a)
@pytest.mark.asyncio
async def test_ct_10_llm_unavailable_envelope(ext_headers):
    mock_cache = MagicMock()
    mock_cache.get = AsyncMock(return_value=None)
    mock_cache.set = AsyncMock()
    mock_cache.make_key = MagicMock(return_value="key")

    with (
        patch("app.main.run_pipeline", new_callable=AsyncMock) as mock_pipeline,
        patch("app.main.get_cache", return_value=mock_cache),
        patch.dict(
            "os.environ",
            {"ALLOWED_EXTENSION_ORIGIN": "chrome-extension://test-extension-id"},
        ),
    ):
        mock_pipeline.return_value = {"error": "llm_unavailable"}
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.post(
                "/api/verify",
                json={
                    "highlighted_text": "The unemployment rate fell to 3.7 percent in October 2023.",
                    "source_url": "https://example.com",
                },
                headers=ext_headers,
            )

    # 503 (retriable upstream outage), not 422 — the extension shows a Retry.
    assert response.status_code == 503
    data = response.json()
    assert data["error"] == "llm_unavailable"
    assert "detail" in data
    assert "request_id" in data
