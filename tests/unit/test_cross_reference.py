# §16.3 CrossReferenceAgent unit tests — UT-CRA-01…05 (spec gate)
# + UT-CRA-06…09 (audit-added: defensive guard coverage → 100% agent coverage)
import asyncio
import json
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.agents.cross_reference import cross_reference
from app.models import LLMProvider, RankedSource, SourceRole

now = datetime.now(timezone.utc)


@pytest.fixture
def mock_provider():
    return AsyncMock(spec=LLMProvider)


def make_ranked_source(
    url: str, credibility: float, role: SourceRole = SourceRole.SUPPORTING
) -> RankedSource:
    domain = url.split("/")[2]
    return RankedSource(
        url=url,
        title=f"Article from {domain}",
        snippet="Valid evidence snippet with sufficient length.",
        domain=domain,
        retrieved_at=now,
        published_at=None,
        credibility_score=credibility,
        relevance_score=8.0,
        recency_score=9.0,
        recency_estimated=False,
        composite_score=round(credibility * 0.5 + 8.0 * 0.3 + 9.0 * 0.2, 2),
        role=role,
        summary="Valid evidence snippet with sufficient length.",
        domain_unknown=False,
    )


def conflict_response(
    claim_a_id: str,
    claim_b_id: str,
    url_a: str,
    url_b: str,
    severity: float = 0.7,
) -> MagicMock:
    return MagicMock(
        content=json.dumps(
            {
                "conflict_pairs": [
                    {
                        "claim_a_id": claim_a_id,
                        "claim_b_id": claim_b_id,
                        "source_a_url": url_a,
                        "source_b_url": url_b,
                        "conflict_description": "Source A supports the claim; Source B directly contradicts it.",
                        "severity": severity,
                    }
                ]
            }
        )
    )


def no_conflict_response() -> MagicMock:
    return MagicMock(content=json.dumps({"conflict_pairs": []}))


# UT-CRA-01: cross-claim contradiction, both cred > 7 → 1 ConflictPair returned
@pytest.mark.asyncio
async def test_cra_01_cross_claim_contradiction_detected(mock_provider):
    url_a = "https://reuters.com/article/1"
    url_b = "https://apnews.com/article/2"
    claim_sources = {
        "claim-1": [
            make_ranked_source(url_a, credibility=8.0, role=SourceRole.SUPPORTING)
        ],
        "claim-2": [
            make_ranked_source(url_b, credibility=7.5, role=SourceRole.CONTRADICTING)
        ],
    }
    with patch(
        "app.agents.cross_reference.call_llm_with_retry", new_callable=AsyncMock
    ) as mock_llm:
        mock_llm.return_value = conflict_response(
            "claim-1", "claim-2", url_a, url_b, severity=0.8
        )
        result = await cross_reference(claim_sources, mock_provider)

    assert len(result) == 1
    assert result[0].claim_a_id == "claim-1"
    assert result[0].claim_b_id == "claim-2"
    assert result[0].source_a_url == url_a
    assert result[0].source_b_url == url_b


# UT-CRA-02: no contradictions across claims → empty list returned
@pytest.mark.asyncio
async def test_cra_02_no_contradictions_returns_empty(mock_provider):
    claim_sources = {
        "claim-1": [
            make_ranked_source("https://reuters.com/article/1", credibility=8.0)
        ],
        "claim-2": [
            make_ranked_source("https://apnews.com/article/2", credibility=7.5)
        ],
    }
    with patch(
        "app.agents.cross_reference.call_llm_with_retry", new_callable=AsyncMock
    ) as mock_llm:
        mock_llm.return_value = no_conflict_response()
        result = await cross_reference(claim_sources, mock_provider)

    assert result == []


# UT-CRA-03: same URL appears in both claims' source sets → self-conflict pair rejected
@pytest.mark.asyncio
async def test_cra_03_same_url_both_claims_deduped(mock_provider):
    shared_url = "https://reuters.com/article/shared"
    claim_sources = {
        "claim-1": [make_ranked_source(shared_url, credibility=8.0)],
        "claim-2": [make_ranked_source(shared_url, credibility=8.0)],
    }
    # LLM hallucinates a self-conflict: same URL on both sides
    self_conflict = MagicMock(
        content=json.dumps(
            {
                "conflict_pairs": [
                    {
                        "claim_a_id": "claim-1",
                        "claim_b_id": "claim-2",
                        "source_a_url": shared_url,
                        "source_b_url": shared_url,
                        "conflict_description": "Source conflicts with itself.",
                        "severity": 0.7,
                    }
                ]
            }
        )
    )
    with patch(
        "app.agents.cross_reference.call_llm_with_retry", new_callable=AsyncMock
    ) as mock_llm:
        mock_llm.return_value = self_conflict
        result = await cross_reference(claim_sources, mock_provider)

    # Same URL on both sides — rejected by url_a == url_b guard
    assert result == []


# UT-CRA-04: severity_final = severity_llm × (mean_credibility / 10.0) → 0.8 × 0.75 = 0.60
@pytest.mark.asyncio
async def test_cra_04_severity_weighted_by_mean_credibility(mock_provider):
    url_a = "https://reuters.com/article/1"
    url_b = "https://apnews.com/article/2"
    # Both sources cred=7.5 → mean=7.5 → weight=0.75; LLM severity=0.8 → final=0.60
    claim_sources = {
        "claim-1": [make_ranked_source(url_a, credibility=7.5)],
        "claim-2": [make_ranked_source(url_b, credibility=7.5)],
    }
    with patch(
        "app.agents.cross_reference.call_llm_with_retry", new_callable=AsyncMock
    ) as mock_llm:
        mock_llm.return_value = conflict_response(
            "claim-1", "claim-2", url_a, url_b, severity=0.8
        )
        result = await cross_reference(claim_sources, mock_provider)

    assert len(result) == 1
    # 0.8 × (7.5 / 10.0) = 0.60
    assert abs(result[0].severity - 0.60) < 1e-3


# UT-CRA-05: asyncio.timeout fires → conservative empty list returned; no exception propagated
@pytest.mark.asyncio
async def test_cra_05_timeout_returns_empty(mock_provider):
    claim_sources = {
        "claim-1": [
            make_ranked_source("https://reuters.com/article/1", credibility=8.0)
        ],
        "claim-2": [
            make_ranked_source("https://apnews.com/article/2", credibility=7.5)
        ],
    }
    with patch(
        "app.agents.cross_reference.call_llm_with_retry", new_callable=AsyncMock
    ) as mock_llm:
        mock_llm.side_effect = asyncio.TimeoutError()
        result = await cross_reference(claim_sources, mock_provider)

    assert result == []


# UT-CRA-06 (audit-added): pairs citing a URL not in the input set are rejected
# (covers the source_a_url and source_b_url hallucination guards, §8.6).
@pytest.mark.asyncio
async def test_cra_06_hallucinated_urls_rejected(mock_provider):
    url_a = "https://reuters.com/article/1"
    url_b = "https://apnews.com/article/2"
    claim_sources = {
        "claim-1": [make_ranked_source(url_a, credibility=8.0)],
        "claim-2": [make_ranked_source(url_b, credibility=8.0)],
    }
    # Pair 1 hallucinates source_a_url; pair 2 hallucinates source_b_url.
    bad = MagicMock(
        content=json.dumps(
            {
                "conflict_pairs": [
                    {
                        "claim_a_id": "claim-1",
                        "claim_b_id": "claim-2",
                        "source_a_url": "https://fake-hallucinated.com/x/1",
                        "source_b_url": url_b,
                        "conflict_description": "Fake A.",
                        "severity": 0.9,
                    },
                    {
                        "claim_a_id": "claim-1",
                        "claim_b_id": "claim-2",
                        "source_a_url": url_a,
                        "source_b_url": "https://fake-hallucinated.com/x/2",
                        "conflict_description": "Fake B.",
                        "severity": 0.9,
                    },
                ]
            }
        )
    )
    with patch(
        "app.agents.cross_reference.call_llm_with_retry", new_callable=AsyncMock
    ) as mock_llm:
        mock_llm.return_value = bad
        result = await cross_reference(claim_sources, mock_provider)

    assert result == []


# UT-CRA-09 (audit-added): fewer than 2 claims with non-empty source sets → the LLM is
# never called and an empty list is returned (sparse-input guard, §8.6 / FR-23).
@pytest.mark.asyncio
async def test_cra_09_sparse_input_skips_llm(mock_provider):
    claim_sources = {
        "claim-1": [
            make_ranked_source("https://reuters.com/article/1", credibility=8.0)
        ],
        "claim-2": [],  # second claim has no surviving sources
    }
    with patch(
        "app.agents.cross_reference.call_llm_with_retry", new_callable=AsyncMock
    ) as mock_llm:
        result = await cross_reference(claim_sources, mock_provider)

    mock_llm.assert_not_called()
    assert result == []


# UT-CRA-07 (audit-added): a pair referencing an unknown claim_id is rejected (§8.6).
@pytest.mark.asyncio
async def test_cra_07_invalid_claim_id_rejected(mock_provider):
    url_a = "https://reuters.com/article/1"
    url_b = "https://apnews.com/article/2"
    claim_sources = {
        "claim-1": [make_ranked_source(url_a, credibility=8.0)],
        "claim-2": [make_ranked_source(url_b, credibility=8.0)],
    }
    bad = MagicMock(
        content=json.dumps(
            {
                "conflict_pairs": [
                    {
                        "claim_a_id": "claim-99",  # unknown claim
                        "claim_b_id": "claim-2",
                        "source_a_url": url_a,
                        "source_b_url": url_b,
                        "conflict_description": "Cites a claim that does not exist.",
                        "severity": 0.9,
                    }
                ]
            }
        )
    )
    with patch(
        "app.agents.cross_reference.call_llm_with_retry", new_callable=AsyncMock
    ) as mock_llm:
        mock_llm.return_value = bad
        result = await cross_reference(claim_sources, mock_provider)

    assert result == []


# UT-CRA-08 (audit-added): two distinct URLs with identical claim-membership are an
# intra-claim mislabel, not a cross-claim conflict → rejected by the dedup guard (§8.6).
@pytest.mark.asyncio
async def test_cra_08_identical_membership_rejected(mock_provider):
    url_a = "https://reuters.com/article/1"
    url_b = "https://reuters.com/article/2"  # also only in claim-1
    claim_sources = {
        "claim-1": [
            make_ranked_source(url_a, credibility=8.0, role=SourceRole.SUPPORTING),
            make_ranked_source(url_b, credibility=8.0, role=SourceRole.CONTRADICTING),
        ],
        "claim-2": [
            make_ranked_source("https://apnews.com/article/3", credibility=8.0)
        ],
    }
    # LLM mislabels two of claim-1's own sources as a cross-claim pair.
    bad = MagicMock(
        content=json.dumps(
            {
                "conflict_pairs": [
                    {
                        "claim_a_id": "claim-1",
                        "claim_b_id": "claim-2",
                        "source_a_url": url_a,
                        "source_b_url": url_b,
                        "conflict_description": "Both sources belong to claim-1 only.",
                        "severity": 0.9,
                    }
                ]
            }
        )
    )
    with patch(
        "app.agents.cross_reference.call_llm_with_retry", new_callable=AsyncMock
    ) as mock_llm:
        mock_llm.return_value = bad
        result = await cross_reference(claim_sources, mock_provider)

    assert result == []
