# §16.4 Integration tests — IT-01, IT-02, IT-09
# All external calls (LLM + Serper + Brave) are mocked.
import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.models import ClaimType, LLMProvider
from app.orchestrator import run_pipeline


@pytest.fixture
def mock_provider():
    return AsyncMock(spec=LLMProvider)


# IT-01: 3 claims → retrieval called exactly 3 times with distinct claim ids
@pytest.mark.asyncio
async def test_it_01_retrieval_called_per_claim(mock_provider):
    text = "The unemployment rate fell to 3.7% in October 2023. Global CO2 levels reached 421 ppm. World War II ended in 1945."
    call_log = []

    async def mock_retrieve(claim, provider, serper_api_key, brave_api_key=None):
        call_log.append(claim.id)
        return []

    with (
        patch(
            "app.orchestrator.extract_claims", new_callable=AsyncMock
        ) as mock_extract,
        patch("app.orchestrator.retrieve_evidence", side_effect=mock_retrieve),
        patch("app.orchestrator.rank_evidence", new_callable=AsyncMock) as mock_rank,
        patch(
            "app.orchestrator.analyse_context", new_callable=AsyncMock
        ) as mock_context,
        patch(
            "app.orchestrator.get_config",
            return_value={"SERPER_API_KEY": "key", "BRAVE_API_KEY": None},
        ),
    ):
        mock_extract.return_value = [
            MagicMock(
                id=f"claim-{i}",
                text=f"Claim {i}",
                type=ClaimType.ECONOMIC,
                verifiable=True,
                verbatim_span=f"Claim {i}",
            )
            for i in range(3)
        ]
        mock_rank.return_value = []
        mock_context.return_value = None
        await run_pipeline(text, "https://example.com", mock_provider)

    assert len(call_log) == 3
    assert len(set(call_log)) == 3  # all distinct claim ids


# IT-02: extraction returns empty list → retrieval never called; pipeline returns no-claims state
@pytest.mark.asyncio
async def test_it_02_no_claims_retrieval_not_called(mock_provider):
    text = "I think we should invest more in renewable energy."

    with (
        patch(
            "app.orchestrator.extract_claims", new_callable=AsyncMock
        ) as mock_extract,
        patch(
            "app.orchestrator.retrieve_evidence", new_callable=AsyncMock
        ) as mock_retrieve,
        patch(
            "app.orchestrator.get_config",
            return_value={"SERPER_API_KEY": "key", "BRAVE_API_KEY": None},
        ),
    ):
        mock_extract.return_value = []
        result = await run_pipeline(text, "https://example.com", mock_provider)

    mock_retrieve.assert_not_called()
    assert result["claims"] == []
    assert result["claim_results"] == []


# IT-09: claim 2 of 3 times out → it gets error="timeout"; claims 1 and 3 succeed
@pytest.mark.asyncio
async def test_it_09_single_claim_timeout_isolated(mock_provider):
    text = "Claim one. Claim two. Claim three."

    call_count = {"n": 0}

    async def mock_retrieve(claim, provider, serper_api_key, brave_api_key=None):
        n = call_count["n"]
        call_count["n"] += 1
        if n == 1:  # second claim (index 1) times out
            await asyncio.sleep(10)  # exceeds 8s hard timeout in _process_single_claim
        return []

    with (
        patch(
            "app.orchestrator.extract_claims", new_callable=AsyncMock
        ) as mock_extract,
        patch("app.orchestrator.retrieve_evidence", side_effect=mock_retrieve),
        patch("app.orchestrator.rank_evidence", new_callable=AsyncMock) as mock_rank,
        patch(
            "app.orchestrator.analyse_context", new_callable=AsyncMock
        ) as mock_context,
        patch(
            "app.orchestrator.get_config",
            return_value={"SERPER_API_KEY": "key", "BRAVE_API_KEY": None},
        ),
    ):
        mock_extract.return_value = [
            MagicMock(
                id=f"claim-{i}",
                text=f"Claim {i}",
                type=ClaimType.ECONOMIC,
                verifiable=True,
                verbatim_span=f"Claim {i}",
            )
            for i in range(3)
        ]
        mock_rank.return_value = []
        mock_context.return_value = None
        result = await run_pipeline(text, "https://example.com", mock_provider)

    claim_results = result["claim_results"]
    assert len(claim_results) == 3

    # Claim at index 1 must have timed out
    assert claim_results[1]["error"] == "timeout"

    # Claims 0 and 2 must have succeeded (error is None)
    assert claim_results[0]["error"] is None
    assert claim_results[2]["error"] is None
