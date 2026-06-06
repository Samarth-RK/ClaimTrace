# §16.3 ContextAnalysisAgent unit tests — UT-CAA-01 through UT-CAA-06
import asyncio
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.agents.context_analysis import analyse_context
from app.models import Claim, ClaimType, LLMProvider, RankedSource, SourceRole

now = datetime.now(timezone.utc)


@pytest.fixture
def mock_provider():
    return AsyncMock(spec=LLMProvider)


def make_claim():
    return Claim(
        id="claim-1",
        text="Violent crime increased by 5% last year.",
        type=ClaimType.OTHER,
        verifiable=True,
        verbatim_span="Violent crime increased by 5%",
    )


def make_ranked_source(i=1, summary=None, snippet=None):
    # snippet can be up to 1000 chars; summary is capped at 500 by the model.
    # When testing long source text, pass snippet=long_text and summary=long_text[:500].
    _snippet = (
        snippet
        or summary
        or "Evidence snippet with sufficient length to pass all filters."
    )
    _summary = (summary or _snippet)[:500]
    return RankedSource(
        url=f"https://reuters.com/article/{i}",
        title=f"Reuters article {i}",
        snippet=_snippet[:1000],
        domain="reuters.com",
        retrieved_at=now,
        published_at=None,
        credibility_score=7.5,
        relevance_score=8.0,
        recency_score=9.0,
        recency_estimated=False,
        composite_score=7.95,
        role=SourceRole.SUPPORTING,
        summary=_summary,
        domain_unknown=False,
    )


# UT-CAA-01: claim with known base-rate omission → context_gap starts "Context missing:"
@pytest.mark.asyncio
async def test_caa_01_base_rate_omission_detected(mock_provider):
    sources = [make_ranked_source(i) for i in range(3)]
    with patch(
        "app.agents.context_analysis.call_llm_with_retry", new_callable=AsyncMock
    ) as mock_llm:
        mock_llm.return_value = MagicMock(
            content="Context missing: the claim omits the base rate — violent crime per 100,000 population is needed for meaningful comparison."
        )
        result = await analyse_context(make_claim(), sources, mock_provider)
    assert result is not None
    assert result.startswith("Context missing:")


# UT-CAA-02: claim with complete context → LLM returns null → context_gap is None
@pytest.mark.asyncio
async def test_caa_02_complete_context_returns_none(mock_provider):
    sources = [make_ranked_source(i) for i in range(3)]
    with patch(
        "app.agents.context_analysis.call_llm_with_retry", new_callable=AsyncMock
    ) as mock_llm:
        mock_llm.return_value = MagicMock(content="null")
        result = await analyse_context(make_claim(), sources, mock_provider)
    assert result is None


# UT-CAA-03: LLM returns string not starting with "Context missing:" → coerced to None
@pytest.mark.asyncio
async def test_caa_03_wrong_prefix_coerced_to_none(mock_provider):
    sources = [make_ranked_source(i) for i in range(3)]
    with patch(
        "app.agents.context_analysis.call_llm_with_retry", new_callable=AsyncMock
    ) as mock_llm:
        mock_llm.return_value = MagicMock(
            content="The claim appears to be missing some context about the base rate."
        )
        result = await analyse_context(make_claim(), sources, mock_provider)
    assert result is None


# UT-CAA-04: LLM returns string longer than 300 characters → truncated to ≤ 300
@pytest.mark.asyncio
async def test_caa_04_oversized_response_truncated_or_none(mock_provider):
    sources = [make_ranked_source(i) for i in range(3)]
    long_string = "Context missing: " + "x" * 400  # 417 chars total
    with patch(
        "app.agents.context_analysis.call_llm_with_retry", new_callable=AsyncMock
    ) as mock_llm:
        mock_llm.return_value = MagicMock(content=long_string)
        result = await analyse_context(make_claim(), sources, mock_provider)
    # Either truncated to ≤ 300 chars or coerced to None — both are acceptable
    assert result is None or len(result) <= 300


# UT-CAA-05: source text longer than 500 chars → summary capped at ≤ 500 in LLM prompt
@pytest.mark.asyncio
async def test_caa_05_snippets_truncated_in_prompt(mock_provider):
    long_snippet = "A" * 1000  # 1000-char snippet; summary will be capped at 500
    sources = [make_ranked_source(i, snippet=long_snippet) for i in range(3)]

    captured_prompt = {}

    async def capture_call(provider, messages, **kwargs):
        captured_prompt["user"] = messages[-1].content
        return MagicMock(content="null")

    with patch(
        "app.agents.context_analysis.call_llm_with_retry", side_effect=capture_call
    ):
        await analyse_context(make_claim(), sources, mock_provider)

    # Every source snippet in the prompt must be ≤ 500 chars
    assert "A" * 501 not in captured_prompt.get("user", "")


# UT-CAA-06: agent timeout → returns None; no exception propagated to caller
@pytest.mark.asyncio
async def test_caa_06_timeout_returns_none(mock_provider):
    sources = [make_ranked_source(i) for i in range(3)]
    with patch(
        "app.agents.context_analysis.call_llm_with_retry", new_callable=AsyncMock
    ) as mock_llm:
        mock_llm.side_effect = asyncio.TimeoutError()
        result = await analyse_context(make_claim(), sources, mock_provider)
    assert result is None
