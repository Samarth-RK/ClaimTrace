# §16.3 EvidenceRankingAgent — UT-RNK-01 through UT-RNK-12
import json
import pytest
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

from app.models import (
    Claim,
    ClaimType,
    LLMProvider,
    LLMResponse,
    RankedSource,
    RawSource,
    SourceRole,
)
from app.utils.domain_tiers import get_domain_credibility
from app.utils.recency import (
    compute_composite_score,
    get_recency_score,
    get_weight_vector,
)
from app.agents.evidence_ranking import _reserve_opposing_slot, rank_evidence

now = datetime.now(timezone.utc)

# ── Helpers ─────────────────────────────────────────────────────────────────


def make_claim(claim_type: ClaimType = ClaimType.ECONOMIC) -> Claim:
    return Claim(
        id="claim-1",
        text="The unemployment rate fell to 3.7% in October 2023.",
        type=claim_type,
        verifiable=True,
        verbatim_span="unemployment rate fell to 3.7%",
    )


def make_raw_source(
    domain: str = "reuters.com",
    i: int = 1,
    snippet: str | None = None,
    published_at: datetime | None = None,
) -> RawSource:
    return RawSource(
        url=f"https://{domain}/article/{i}",
        title=f"Article {i} from {domain}",
        snippet=snippet
        or "This is a valid evidence snippet with sufficient length to pass filtering.",
        domain=domain,
        retrieved_at=now,
        published_at=published_at,
    )


def make_llm_response(content: str) -> LLMResponse:
    return LLMResponse(
        content=content,
        provider="mock",
        model="gemini-2.5-flash",
        input_tokens=50,
        output_tokens=20,
    )


def make_llm_response_for_sources(
    sources: list[RawSource],
    role: str = "SUPPORTING",
    relevance: float = 8.0,
) -> LLMResponse:
    items = [
        {"url": str(s.url), "relevance_score": relevance, "role": role} for s in sources
    ]
    return make_llm_response(json.dumps(items))


# ── Deterministic tests (no mocks) ──────────────────────────────────────────


# UT-RNK-01: bls.gov → credibility_score ∈ [9.0, 10.0]
def test_rnk_01_bls_gov_score():
    score, unknown = get_domain_credibility("bls.gov")
    assert 9.0 <= score <= 10.0
    assert not unknown


# UT-RNK-02: reddit.com → credibility_score ∈ [0.0, 1.5]; excluded from top-5
def test_rnk_02_reddit_low_score():
    score, unknown = get_domain_credibility("reddit.com")
    assert score <= 1.5
    assert not unknown
    assert score < 3.0  # confirms FR-19 filter will exclude it


# UT-RNK-03: reuters.com → credibility_score ∈ [7.0, 8.5]
def test_rnk_03_reuters_score():
    score, unknown = get_domain_credibility("reuters.com")
    assert 7.0 <= score <= 8.5
    assert not unknown


# UT-RNK-04: HISTORICAL claim, source age 10 years → recency_score = 10.0 (age suppressed)
def test_rnk_04_historical_recency_suppressed():
    old_date = now - timedelta(days=365 * 10)
    score, estimated = get_recency_score(old_date, now, ClaimType.HISTORICAL)
    assert score == 10.0
    assert not estimated


# UT-RNK-05: ECONOMIC claim, source age 18 months → recency_score reduced by ~30%
def test_rnk_05_economic_18_months_penalty():
    date_18mo = now - timedelta(days=18 * 30)
    score, _ = get_recency_score(date_18mo, now, ClaimType.ECONOMIC)
    # 30% penalty from 10.0 → ~7.0
    assert 6.0 <= score <= 8.0


# UT-RNK-06: ECONOMIC claim, source age 30 months → recency_score reduced by ~60%
def test_rnk_06_economic_30_months_penalty():
    date_30mo = now - timedelta(days=30 * 30)
    score, _ = get_recency_score(date_30mo, now, ClaimType.ECONOMIC)
    # 60% penalty from 10.0 → ~4.0
    assert 3.0 <= score <= 5.0


# UT-RNK-07: SCIENTIFIC claim, age 48 months → no penalty (within 5-year window)
def test_rnk_07_scientific_48_months_no_penalty():
    date_48mo = now - timedelta(days=48 * 30)
    score, _ = get_recency_score(date_48mo, now, ClaimType.SCIENTIFIC)
    assert score == 10.0


# UT-RNK-08: composite score formula — default weights (ECONOMIC)
def test_rnk_08_composite_score_formula():
    score = compute_composite_score(8.0, 7.0, 9.0, ClaimType.ECONOMIC)
    # (8.0 * 0.5) + (7.0 * 0.3) + (9.0 * 0.2) = 4.0 + 2.1 + 1.8 = 7.9
    assert abs(score - 7.9) < 0.01


# ── Agent tests (mocked LLM) ─────────────────────────────────────────────────


# UT-RNK-09: 30 RawSources passed in → exactly 5 RankedSources returned
@pytest.mark.asyncio
async def test_rnk_09_top_5_returned():
    sources = [make_raw_source("reuters.com", i) for i in range(30)]
    mock_provider = AsyncMock(spec=LLMProvider)
    with patch(
        "app.agents.evidence_ranking.call_llm_with_retry", new_callable=AsyncMock
    ) as mock_llm:
        mock_llm.return_value = make_llm_response_for_sources(sources)
        result = await rank_evidence(make_claim(), sources, mock_provider)
    assert len(result) == 5


# UT-RNK-10: LLM returns a URL not in input RawSource set → rejected from output
@pytest.mark.asyncio
async def test_rnk_10_hallucinated_url_rejected():
    sources = [make_raw_source("reuters.com", i) for i in range(5)]
    mock_provider = AsyncMock(spec=LLMProvider)

    real_items = [
        {"url": str(s.url), "relevance_score": 8.0, "role": "SUPPORTING"}
        for s in sources
    ]
    hallucinated_item = {
        "url": "https://fake-hallucinated-site.com/article/999",
        "relevance_score": 9.5,
        "role": "SUPPORTING",
    }
    llm_response_with_fake = json.dumps(real_items + [hallucinated_item])

    with patch(
        "app.agents.evidence_ranking.call_llm_with_retry", new_callable=AsyncMock
    ) as mock_llm:
        mock_llm.return_value = make_llm_response(llm_response_with_fake)
        result = await rank_evidence(make_claim(), sources, mock_provider)

    output_urls = [str(s.url) for s in result]
    assert "https://fake-hallucinated-site.com/article/999" not in output_urls


# UT-RNK-11: LLM returns relevance_score=11.0 (out of range) → clamped to 10.0
@pytest.mark.asyncio
async def test_rnk_11_out_of_range_relevance_clamped():
    sources = [make_raw_source("reuters.com", i) for i in range(5)]
    mock_provider = AsyncMock(spec=LLMProvider)

    items = [
        {"url": str(s.url), "relevance_score": 11.0, "role": "SUPPORTING"}
        for s in sources
    ]
    with patch(
        "app.agents.evidence_ranking.call_llm_with_retry", new_callable=AsyncMock
    ) as mock_llm:
        mock_llm.return_value = make_llm_response(json.dumps(items))
        result = await rank_evidence(make_claim(), sources, mock_provider)

    assert all(0.0 <= s.relevance_score <= 10.0 for s in result)


# UT-RNK-12: HISTORICAL claim → composite score uses weights 0.65/0.35/0.00
def test_rnk_12_historical_weight_vector():
    weights = get_weight_vector(ClaimType.HISTORICAL)
    assert weights == (0.65, 0.35, 0.00)

    score = compute_composite_score(8.0, 7.0, 9.0, ClaimType.HISTORICAL)
    # (8.0 * 0.65) + (7.0 * 0.35) + (9.0 * 0.00) = 5.2 + 2.45 + 0.0 = 7.65
    assert abs(score - 7.65) < 0.01


# ── Step 2 (handoff Option 1): reserve a top-5 slot for an opposing source ───
def make_ranked(
    i: int, composite: float, role: SourceRole = SourceRole.SUPPORTING
) -> RankedSource:
    return RankedSource(
        url=f"https://example{i}.com/a",
        title=f"Source {i}",
        snippet="snippet of sufficient length to pass validation.",
        domain=f"example{i}.com",
        published_at=None,
        retrieved_at=now,
        credibility_score=composite,
        relevance_score=composite,
        recency_score=composite,
        composite_score=composite,
        role=role,
        recency_estimated=False,
        summary="summary",
        domain_unknown=False,
    )


def test_reserve_opposing_promotes_dissent_into_top5():
    # 5 strong SUPPORTING + 1 weak CONTRADICTING below the cut.
    ranked = [make_ranked(i, 9.0 - i * 0.1) for i in range(5)]
    contra = make_ranked(99, 4.0, SourceRole.CONTRADICTING)
    result = _reserve_opposing_slot(ranked + [contra])

    assert len(result) == 5
    assert contra in result, "opposing source must be promoted into the top-5"
    # The weakest original SUPPORTING source (composite 8.6) was displaced.
    assert ranked[4] not in result
    # Still sorted by composite descending.
    assert [s.composite_score for s in result] == sorted(
        (s.composite_score for s in result), reverse=True
    )


def test_reserve_opposing_noop_when_dissent_already_in_top5():
    ranked = [make_ranked(i, 9.0 - i) for i in range(4)]
    contra = make_ranked(50, 5.0, SourceRole.CONTRADICTING)  # makes the top-5
    result = _reserve_opposing_slot(ranked + [contra])
    assert result == (ranked + [contra])[:5]
    assert contra in result


def test_reserve_opposing_noop_when_no_dissent_exists():
    ranked = [make_ranked(i, 9.0 - i * 0.1) for i in range(7)]  # all SUPPORTING
    result = _reserve_opposing_slot(ranked)
    assert result == ranked[:5]
    assert all(s.role == SourceRole.SUPPORTING for s in result)
