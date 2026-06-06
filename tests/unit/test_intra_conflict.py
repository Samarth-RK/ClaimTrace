# §16.3 IntraClaimConflictAgent unit tests — UT-ICA-01 through UT-ICA-06
import asyncio
import json
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.agents.intra_claim_conflict import detect_intra_conflict
from app.models import Claim, ClaimType, LLMProvider, RankedSource, SourceRole

now = datetime.now(timezone.utc)


@pytest.fixture
def mock_provider():
    return AsyncMock(spec=LLMProvider)


def make_claim():
    return Claim(
        id="claim-1",
        text="The unemployment rate fell to 3.7% in October 2023.",
        type=ClaimType.ECONOMIC,
        verifiable=True,
        verbatim_span="unemployment rate fell to 3.7%",
    )


def make_ranked_source(url, credibility, role=SourceRole.SUPPORTING):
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


def no_conflict_response():
    return MagicMock(
        content=json.dumps(
            {"intra_conflict": False, "severity": 0.0, "conflict_pairs": []}
        )
    )


def conflict_response(url_a, url_b, severity=0.7):
    return MagicMock(
        content=json.dumps(
            {
                "intra_conflict": True,
                "severity": severity,
                "conflict_pairs": [
                    {
                        "source_a_url": url_a,
                        "source_b_url": url_b,
                        "conflict_description": "Source A supports the claim; Source B directly contradicts it with different figures.",
                    }
                ],
            }
        )
    )


# UT-ICA-01: two sources with cred > 6.0 contradict → intra_conflict=True, severity ≥ 0.5
@pytest.mark.asyncio
async def test_ica_01_conflict_detected(mock_provider):
    sources = [
        make_ranked_source(
            "https://reuters.com/article/1", credibility=7.5, role=SourceRole.SUPPORTING
        ),
        make_ranked_source(
            "https://apnews.com/article/1",
            credibility=7.5,
            role=SourceRole.CONTRADICTING,
        ),
    ]
    with patch(
        "app.agents.intra_claim_conflict.call_llm_with_retry", new_callable=AsyncMock
    ) as mock_llm:
        mock_llm.return_value = conflict_response(
            "https://reuters.com/article/1",
            "https://apnews.com/article/1",
            severity=0.7,
        )
        result = await detect_intra_conflict(make_claim(), sources, mock_provider)
    assert result.intra_conflict is True
    assert result.severity >= 0.5
    assert len(result.conflict_pairs) == 1


# UT-ICA-02: all sources agree → intra_conflict=False, severity=0.0
@pytest.mark.asyncio
async def test_ica_02_no_conflict(mock_provider):
    sources = [
        make_ranked_source(
            "https://reuters.com/article/1", credibility=7.5, role=SourceRole.SUPPORTING
        ),
        make_ranked_source(
            "https://apnews.com/article/1", credibility=7.5, role=SourceRole.SUPPORTING
        ),
        make_ranked_source(
            "https://bbc.com/article/1", credibility=7.5, role=SourceRole.SUPPORTING
        ),
    ]
    with patch(
        "app.agents.intra_claim_conflict.call_llm_with_retry", new_callable=AsyncMock
    ) as mock_llm:
        mock_llm.return_value = no_conflict_response()
        result = await detect_intra_conflict(make_claim(), sources, mock_provider)
    assert result.intra_conflict is False
    assert result.severity == 0.0
    assert result.conflict_pairs == []


# UT-ICA-03: all sources have cred ≤ 5.9 → intra_conflict=False; LLM NOT called
@pytest.mark.asyncio
async def test_ica_03_low_credibility_not_flagged(mock_provider):
    sources = [
        make_ranked_source(
            "https://blog1.com/article/1", credibility=4.5, role=SourceRole.SUPPORTING
        ),
        make_ranked_source(
            "https://blog2.com/article/1",
            credibility=5.5,
            role=SourceRole.CONTRADICTING,
        ),
    ]
    with patch(
        "app.agents.intra_claim_conflict.call_llm_with_retry", new_callable=AsyncMock
    ) as mock_llm:
        result = await detect_intra_conflict(make_claim(), sources, mock_provider)
    # Fewer than 2 eligible sources (cred > 6.0) → LLM must not be called
    mock_llm.assert_not_called()
    assert result.intra_conflict is False
    assert result.severity == 0.0


# UT-ICA-04: two sources with cred > 8.0 directly contradict → severity ≥ 0.8
@pytest.mark.asyncio
async def test_ica_04_authoritative_conflict_high_severity(mock_provider):
    sources = [
        make_ranked_source(
            "https://who.int/article/1", credibility=9.5, role=SourceRole.SUPPORTING
        ),
        make_ranked_source(
            "https://cdc.gov/article/1", credibility=9.0, role=SourceRole.CONTRADICTING
        ),
    ]
    with patch(
        "app.agents.intra_claim_conflict.call_llm_with_retry", new_callable=AsyncMock
    ) as mock_llm:
        mock_llm.return_value = conflict_response(
            "https://who.int/article/1", "https://cdc.gov/article/1", severity=0.85
        )
        result = await detect_intra_conflict(make_claim(), sources, mock_provider)
    assert result.severity >= 0.8


# UT-ICA-05: agent timeout → conservative default returned; no exception propagated
@pytest.mark.asyncio
async def test_ica_05_timeout_returns_conservative_default(mock_provider):
    sources = [
        make_ranked_source("https://reuters.com/article/1", credibility=7.5),
        make_ranked_source("https://apnews.com/article/1", credibility=7.5),
    ]
    with patch(
        "app.agents.intra_claim_conflict.call_llm_with_retry", new_callable=AsyncMock
    ) as mock_llm:
        mock_llm.side_effect = asyncio.TimeoutError()
        result = await detect_intra_conflict(make_claim(), sources, mock_provider)
    assert result.intra_conflict is False
    assert result.severity == 0.0
    assert result.conflict_pairs == []


# UT-ICA-06: LLM returns a SourcePair URL not in the input → pair rejected from output
@pytest.mark.asyncio
async def test_ica_06_hallucinated_url_pair_rejected(mock_provider):
    sources = [
        make_ranked_source(
            "https://reuters.com/article/1", credibility=7.5, role=SourceRole.SUPPORTING
        ),
        make_ranked_source(
            "https://apnews.com/article/1",
            credibility=7.5,
            role=SourceRole.CONTRADICTING,
        ),
    ]
    hallucinated_response = MagicMock(
        content=json.dumps(
            {
                "intra_conflict": True,
                "severity": 0.7,
                "conflict_pairs": [
                    {
                        "source_a_url": "https://reuters.com/article/1",
                        "source_b_url": "https://fake-hallucinated-source.com/article/999",
                        "conflict_description": "Hallucinated source contradicts Reuters.",
                    }
                ],
            }
        )
    )
    with patch(
        "app.agents.intra_claim_conflict.call_llm_with_retry", new_callable=AsyncMock
    ) as mock_llm:
        mock_llm.return_value = hallucinated_response
        result = await detect_intra_conflict(make_claim(), sources, mock_provider)
    # The hallucinated pair must be rejected
    assert len(result.conflict_pairs) == 0


# UT-ICA-07: out-of-range severity is clamped to [0,1]; source_a hallucination also rejected
@pytest.mark.asyncio
async def test_ica_07_severity_clamped_and_source_a_rejected(mock_provider):
    sources = [
        make_ranked_source(
            "https://reuters.com/article/1", credibility=7.5, role=SourceRole.SUPPORTING
        ),
        make_ranked_source(
            "https://apnews.com/article/1",
            credibility=7.5,
            role=SourceRole.CONTRADICTING,
        ),
    ]
    # severity 1.7 is out of range (must clamp to 1.0); source_a_url is hallucinated
    # (must reject the pair), so the result degrades to the conservative default.
    bad_response = MagicMock(
        content=json.dumps(
            {
                "intra_conflict": True,
                "severity": 1.7,
                "conflict_pairs": [
                    {
                        "source_a_url": "https://fake-hallucinated-source.com/article/999",
                        "source_b_url": "https://apnews.com/article/1",
                        "conflict_description": "Hallucinated source A contradicts AP.",
                    }
                ],
            }
        )
    )
    with patch(
        "app.agents.intra_claim_conflict.call_llm_with_retry", new_callable=AsyncMock
    ) as mock_llm:
        mock_llm.return_value = bad_response
        result = await detect_intra_conflict(make_claim(), sources, mock_provider)
    # source_a_url not in input → pair rejected → all pairs gone → conservative default
    assert result.intra_conflict is False
    assert result.severity == 0.0
    assert result.conflict_pairs == []
