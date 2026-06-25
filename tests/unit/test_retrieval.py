# §16.3 EvidenceRetrievalAgent — UT-ERA-01 through UT-ERA-08
import json

import pytest
from unittest.mock import AsyncMock, patch

from app.agents.evidence_retrieval import retrieve_evidence
from app.models import Claim, ClaimType, LLMProvider, LLMResponse
from app.utils.serper import SerperRateLimitError


def make_claim(**overrides):
    base = dict(
        id="claim-1",
        text="The unemployment rate fell to 3.7% in October 2023.",
        type=ClaimType.ECONOMIC,
        verifiable=True,
        verbatim_span="unemployment rate fell to 3.7%",
    )
    base.update(overrides)
    return Claim(**base)


def make_serper_result(
    i: int, snippet: str = "This is a valid snippet with enough characters."
):
    return {
        "link": f"https://reuters.com/article/{i}",
        "title": f"Reuters article {i}",
        "snippet": snippet,
        "date": None,
    }


QUERY_RESPONSE = json.dumps(
    [
        "unemployment rate October 2023",
        "unemployment rate site:bls.gov",
        "unemployment rate research study 2023",
    ]
)


@pytest.fixture
def mock_provider():
    return AsyncMock(spec=LLMProvider)


def make_llm_response(content: str) -> LLMResponse:
    return LLMResponse(
        content=content,
        provider="mock",
        model="gemini-2.5-flash",
        input_tokens=50,
        output_tokens=20,
    )


# UT-ERA-01: Serper returns 25 results → len(sources) >= 20
@pytest.mark.asyncio
async def test_era_01_returns_20_plus_sources(mock_provider):
    serper_results = [make_serper_result(i) for i in range(25)]
    with (
        patch(
            "app.agents.evidence_retrieval.call_llm_with_retry", new_callable=AsyncMock
        ) as mock_llm,
        patch(
            "app.agents.evidence_retrieval.search_serper", new_callable=AsyncMock
        ) as mock_serper,
    ):
        mock_llm.return_value = make_llm_response(QUERY_RESPONSE)
        mock_serper.return_value = serper_results
        result = await retrieve_evidence(make_claim(), mock_provider, "fake-serper-key")
    assert len(result) >= 20


# UT-ERA-02: 5 duplicate URLs → deduplicated output has no duplicate URLs
@pytest.mark.asyncio
async def test_era_02_deduplication(mock_provider):
    serper_results = [make_serper_result(i % 5) for i in range(5)]
    with (
        patch(
            "app.agents.evidence_retrieval.call_llm_with_retry", new_callable=AsyncMock
        ) as mock_llm,
        patch(
            "app.agents.evidence_retrieval.search_serper", new_callable=AsyncMock
        ) as mock_serper,
    ):
        mock_llm.return_value = make_llm_response(QUERY_RESPONSE)
        mock_serper.return_value = serper_results
        result = await retrieve_evidence(make_claim(), mock_provider, "fake-serper-key")
    urls = [str(s.url) for s in result]
    assert len(urls) == len(set(urls))


# UT-ERA-03: results with short/empty snippets → removed from output
@pytest.mark.asyncio
async def test_era_03_empty_snippets_removed(mock_provider):
    results_with_bad_snippets = [
        make_serper_result(1, snippet=""),
        make_serper_result(2, snippet="Too short"),
        make_serper_result(
            3,
            snippet="This is a valid snippet with enough characters to pass the filter.",
        ),
        make_serper_result(
            4,
            snippet="Another valid snippet that has enough characters to not be dropped.",
        ),
    ]
    with (
        patch(
            "app.agents.evidence_retrieval.call_llm_with_retry", new_callable=AsyncMock
        ) as mock_llm,
        patch(
            "app.agents.evidence_retrieval.search_serper", new_callable=AsyncMock
        ) as mock_serper,
    ):
        mock_llm.return_value = make_llm_response(QUERY_RESPONSE)
        mock_serper.return_value = results_with_bad_snippets
        result = await retrieve_evidence(make_claim(), mock_provider, "fake-serper-key")
    assert all(len(s.snippet) >= 20 for s in result)


# UT-ERA-04: Serper returns 429 → brave_search called (AC-8)
@pytest.mark.asyncio
async def test_era_04_serper_429_triggers_brave(mock_provider, monkeypatch):
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)  # isolate the Brave path
    brave_data = [
        {
            "url": f"https://bbc.com/article/{i}",
            "title": f"BBC {i}",
            "description": "Valid snippet with enough characters here for Brave result.",
        }
        for i in range(5)
    ]
    with (
        patch(
            "app.agents.evidence_retrieval.call_llm_with_retry", new_callable=AsyncMock
        ) as mock_llm,
        patch(
            "app.agents.evidence_retrieval.search_serper", new_callable=AsyncMock
        ) as mock_serper,
        patch(
            "app.agents.evidence_retrieval.search_brave", new_callable=AsyncMock
        ) as mock_brave,
    ):
        mock_llm.return_value = make_llm_response(QUERY_RESPONSE)
        mock_serper.side_effect = SerperRateLimitError("429")
        mock_brave.return_value = brave_data
        await retrieve_evidence(
            make_claim(),
            mock_provider,
            "fake-serper-key",
            brave_api_key="fake-brave-key",
        )
    assert mock_brave.called


# UT-ERA-05: Serper 429 + Brave 500 → empty list; no exception raised
@pytest.mark.asyncio
async def test_era_05_both_apis_fail_returns_empty(mock_provider, monkeypatch):
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)  # isolate the Brave path
    with (
        patch(
            "app.agents.evidence_retrieval.call_llm_with_retry", new_callable=AsyncMock
        ) as mock_llm,
        patch(
            "app.agents.evidence_retrieval.search_serper", new_callable=AsyncMock
        ) as mock_serper,
        patch(
            "app.agents.evidence_retrieval.search_brave", new_callable=AsyncMock
        ) as mock_brave,
    ):
        mock_llm.return_value = make_llm_response(QUERY_RESPONSE)
        mock_serper.side_effect = SerperRateLimitError("429")
        mock_brave.side_effect = Exception("Brave 500")
        result = await retrieve_evidence(
            make_claim(),
            mock_provider,
            "fake-serper-key",
            brave_api_key="fake-brave-key",
        )
    assert result == []


# UT-ERA-06: tracking params stripped from URLs
@pytest.mark.asyncio
async def test_era_06_tracking_params_stripped(mock_provider):
    dirty_results = [
        {
            "link": "https://reuters.com/article/1?utm_source=google&utm_medium=cpc&ref=homepage",
            "title": "Reuters article",
            "snippet": "Valid snippet with enough characters to pass the minimum length filter.",
            "date": None,
        }
    ]
    with (
        patch(
            "app.agents.evidence_retrieval.call_llm_with_retry", new_callable=AsyncMock
        ) as mock_llm,
        patch(
            "app.agents.evidence_retrieval.search_serper", new_callable=AsyncMock
        ) as mock_serper,
    ):
        mock_llm.return_value = make_llm_response(QUERY_RESPONSE)
        mock_serper.return_value = dirty_results
        result = await retrieve_evidence(make_claim(), mock_provider, "fake-serper-key")
    for source in result:
        url_str = str(source.url)
        assert "utm_source" not in url_str
        assert "utm_medium" not in url_str
        assert "ref=" not in url_str


# UT-ERA-07: LLM generates 3 queries → Serper called exactly 3 times
@pytest.mark.asyncio
async def test_era_07_serper_called_three_times(mock_provider):
    with (
        patch(
            "app.agents.evidence_retrieval.call_llm_with_retry", new_callable=AsyncMock
        ) as mock_llm,
        patch(
            "app.agents.evidence_retrieval.search_serper", new_callable=AsyncMock
        ) as mock_serper,
    ):
        mock_llm.return_value = make_llm_response(QUERY_RESPONSE)
        mock_serper.return_value = [make_serper_result(i) for i in range(10)]
        await retrieve_evidence(make_claim(), mock_provider, "fake-serper-key")
    assert mock_serper.call_count == 3


# UT-ERA-08: result with date metadata → published_at populated on RawSource
@pytest.mark.asyncio
async def test_era_08_published_at_parsed(mock_provider):
    dated_results = [
        {
            "link": "https://reuters.com/article/1",
            "title": "Reuters article",
            "snippet": "Valid snippet with enough characters to pass the minimum length filter check.",
            "date": "Oct 15, 2023",
        }
    ]
    with (
        patch(
            "app.agents.evidence_retrieval.call_llm_with_retry", new_callable=AsyncMock
        ) as mock_llm,
        patch(
            "app.agents.evidence_retrieval.search_serper", new_callable=AsyncMock
        ) as mock_serper,
    ):
        mock_llm.return_value = make_llm_response(QUERY_RESPONSE)
        mock_serper.return_value = dated_results
        result = await retrieve_evidence(make_claim(), mock_provider, "fake-serper-key")
    assert len(result) >= 1
    assert result[0].published_at is not None
    # published_at must be timezone-aware so Phase 3 recency math (§9.2) never
    # mixes naive/aware datetimes against the tz-aware retrieved_at.
    assert result[0].published_at.tzinfo is not None


# UT-ERA-09 (D-3): the query gather keeps results from completed queries even if
# the soft budget expires before the slowest query returns (partial-results
# robustness — previously ALL results were discarded on timeout).
@pytest.mark.asyncio
async def test_era_09_gather_within_keeps_partial_on_timeout():
    import asyncio

    from app.agents.evidence_retrieval import _gather_within

    async def fast(tag: str) -> list[dict]:
        return [{"title": tag}]

    async def slow() -> list[dict]:
        await asyncio.sleep(5.0)  # never finishes within the budget
        return [{"title": "slow"}]

    result = await _gather_within(
        [fast("a"), fast("b"), slow()], budget=0.3, label="Serper"
    )
    titles = sorted(d["title"] for d in result)
    assert titles == ["a", "b"]  # the 2 completed queries are kept; slow dropped


# UT-ERA-10: Serper fails + TAVILY_API_KEY set → Tavily used, Brave NOT used
@pytest.mark.asyncio
async def test_era_10_serper_fail_prefers_tavily(mock_provider, monkeypatch):
    monkeypatch.setenv("TAVILY_API_KEY", "fake-tavily-key")
    tavily_data = [
        {
            "url": f"https://bbc.com/article/{i}",
            "title": f"BBC {i}",
            "content": "Valid Tavily content snippet with enough characters here.",
        }
        for i in range(5)
    ]
    with (
        patch(
            "app.agents.evidence_retrieval.call_llm_with_retry", new_callable=AsyncMock
        ) as mock_llm,
        patch(
            "app.agents.evidence_retrieval.search_serper", new_callable=AsyncMock
        ) as mock_serper,
        patch(
            "app.agents.evidence_retrieval.search_tavily", new_callable=AsyncMock
        ) as mock_tavily,
        patch(
            "app.agents.evidence_retrieval.search_brave", new_callable=AsyncMock
        ) as mock_brave,
    ):
        mock_llm.return_value = make_llm_response(QUERY_RESPONSE)
        mock_serper.side_effect = SerperRateLimitError("429")
        mock_tavily.return_value = tavily_data
        result = await retrieve_evidence(
            make_claim(),
            mock_provider,
            "fake-serper-key",
            brave_api_key="fake-brave-key",
        )
    assert mock_tavily.called  # Tavily fallback fired
    assert not mock_brave.called  # ...and is preferred over Brave
    assert len(result) > 0


# Tavily parser: maps `content`→snippet + `published_date`, drops short/non-http
def test_tavily_parse_results_maps_and_filters():
    from datetime import datetime, timezone

    from app.utils.tavily import parse_tavily_results

    raw = [
        {
            "url": "https://reuters.com/x?utm_source=z",
            "title": "Headline",
            "content": "A sufficiently long content passage for the snippet field.",
            "published_date": "2024-03-01",
        },
        {"url": "https://x.com/y", "title": "short", "content": "too short"},  # dropped
        {
            "url": "ftp://bad/z",
            "title": "bad scheme",
            "content": "long enough content here for the snippet field but bad scheme.",
        },  # dropped — non-http(s)
    ]
    out = parse_tavily_results(raw, datetime.now(timezone.utc))
    assert len(out) == 1
    assert out[0].domain == "reuters.com"
    assert out[0].published_at is not None and out[0].published_at.tzinfo is not None
    assert "utm_source" not in str(out[0].url)  # tracking params stripped
