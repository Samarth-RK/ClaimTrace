# §16.3 ClaimExtractionAgent — UT-CEA-01 through UT-CEA-10
import json

import pytest
from unittest.mock import AsyncMock, patch

from app.agents.claim_extraction import extract_claims
from app.models import ClaimType, LLMProvider, LLMResponse
from app.utils.llm import LLMParseError


@pytest.fixture
def mock_provider():
    """Minimal mock satisfying the LLMProvider protocol."""
    provider = AsyncMock(spec=LLMProvider)
    provider.name = "mock"
    return provider


def make_llm_response(json_text: str) -> LLMResponse:
    return LLMResponse(
        content=json_text,
        provider="mock",
        model="gemini-2.5-flash",
        input_tokens=100,
        output_tokens=50,
    )


# UT-CEA-01: 5-sentence text with 3 falsifiable claims and 2 opinions → 3 claims
@pytest.mark.asyncio
async def test_cea_01_three_claims_two_opinions(mock_provider):
    text = (
        "The unemployment rate fell to 3.7% in October 2023. "
        "I think the economy is doing well. "
        "Global CO2 levels reached 421 ppm in 2023. "
        "We should invest more in renewables. "
        "The Fed raised interest rates 11 times between 2022 and 2023."
    )
    mock_response_json = (
        '[{"text":"The unemployment rate fell to 3.7% in October 2023.",'
        '"type":"economic","verbatim_span":"unemployment rate fell to 3.7% in October 2023"},'
        '{"text":"Global CO2 levels reached 421 ppm in 2023.",'
        '"type":"scientific","verbatim_span":"CO2 levels reached 421 ppm in 2023"},'
        '{"text":"The Fed raised interest rates 11 times between 2022 and 2023.",'
        '"type":"economic","verbatim_span":"Fed raised interest rates 11 times between 2022 and 2023"}]'
    )
    with patch(
        "app.agents.claim_extraction.call_llm_with_retry", new_callable=AsyncMock
    ) as mock_llm:
        mock_llm.return_value = make_llm_response(mock_response_json)
        result = await extract_claims(text, mock_provider)
    assert len(result) == 3
    assert all(c.verifiable for c in result)


# UT-CEA-02: text with 8 falsifiable claims → max 6 returned
@pytest.mark.asyncio
async def test_cea_02_max_six_claims(mock_provider):
    nums = ["one", "two", "three", "four", "five", "six", "seven", "eight"]
    # Use realistic-length claims (≥ 5 words) so the quality gate does not
    # interfere with the max-6 cap being tested here.
    text = " ".join(f"Study {n} confirmed the finding." for n in nums)
    eight_claims = [
        {
            "text": f"Study {n} confirmed the finding.",
            "type": "other",
            "verbatim_span": f"Study {n} confirmed the finding",
        }
        for n in nums
    ]
    with patch(
        "app.agents.claim_extraction.call_llm_with_retry", new_callable=AsyncMock
    ) as mock_llm:
        mock_llm.return_value = make_llm_response(json.dumps(eight_claims))
        result = await extract_claims(text, mock_provider)
    assert len(result) == 6


# UT-CEA-03: opinion-only text → empty list; LLM NOT called
@pytest.mark.asyncio
async def test_cea_03_opinion_only_no_llm_call(mock_provider):
    text = "I think we should invest more. I believe this will happen. I hope things improve."
    with patch(
        "app.agents.claim_extraction.call_llm_with_retry", new_callable=AsyncMock
    ) as mock_llm:
        result = await extract_claims(text, mock_provider)
    assert result == []
    mock_llm.assert_not_called()


# UT-CEA-04: mock LLM returns verbatim_span not present in input → all claims dropped
@pytest.mark.asyncio
async def test_cea_04_invalid_verbatim_span_dropped(mock_provider):
    text = "The unemployment rate fell to 3.7% in October 2023."
    bad_span_response = (
        '[{"text":"The unemployment rate fell.",'
        '"type":"economic","verbatim_span":"THIS SPAN DOES NOT EXIST IN THE TEXT"}]'
    )
    with patch(
        "app.agents.claim_extraction.call_llm_with_retry", new_callable=AsyncMock
    ) as mock_llm:
        mock_llm.return_value = make_llm_response(bad_span_response)
        result = await extract_claims(text, mock_provider)
    assert len(result) == 0


# UT-CEA-05: mock LLM returns valid verbatim_spans → all pass str.find check
@pytest.mark.asyncio
async def test_cea_05_valid_verbatim_spans(mock_provider):
    text = "The unemployment rate fell to 3.7% in October 2023. Global CO2 levels reached 421 ppm."
    valid_response = (
        '[{"text":"The unemployment rate fell to 3.7% in October 2023.",'
        '"type":"economic","verbatim_span":"unemployment rate fell to 3.7%"},'
        '{"text":"Global CO2 levels reached 421 ppm.",'
        '"type":"scientific","verbatim_span":"CO2 levels reached 421 ppm"}]'
    )
    with patch(
        "app.agents.claim_extraction.call_llm_with_retry", new_callable=AsyncMock
    ) as mock_llm:
        mock_llm.return_value = make_llm_response(valid_response)
        result = await extract_claims(text, mock_provider)
    assert len(result) == 2
    for claim in result:
        assert text.find(claim.verbatim_span) != -1


# UT-CEA-06: non-English text (French) → language_not_supported; LLM NOT called
@pytest.mark.asyncio
async def test_cea_06_non_english_language_not_supported(mock_provider):
    french_text = (
        "Le taux de chômage a chuté à 3,7% en octobre 2023. "
        "Les niveaux de CO2 ont atteint 421 ppm en 2023."
    )
    with patch(
        "app.agents.claim_extraction.call_llm_with_retry", new_callable=AsyncMock
    ) as mock_llm:
        result = await extract_claims(french_text, mock_provider)
    assert result == "language_not_supported"
    mock_llm.assert_not_called()


# UT-CEA-07: text exactly 2,000 characters → processes normally
@pytest.mark.asyncio
async def test_cea_07_two_thousand_chars(mock_provider):
    base = "The unemployment rate fell to 3.7% in October 2023. "
    text = (base * 40)[:2000]
    valid_response = (
        '[{"text":"The unemployment rate fell to 3.7% in October 2023.",'
        '"type":"economic","verbatim_span":"unemployment rate fell to 3.7%"}]'
    )
    with patch(
        "app.agents.claim_extraction.call_llm_with_retry", new_callable=AsyncMock
    ) as mock_llm:
        mock_llm.return_value = make_llm_response(valid_response)
        result = await extract_claims(text, mock_provider)
    assert isinstance(result, list)


# UT-CEA-08: economic claim → Claim.type == ClaimType.ECONOMIC
@pytest.mark.asyncio
async def test_cea_08_economic_type(mock_provider):
    text = "US GDP grew by 2.4% in the second quarter of 2023."
    response = (
        '[{"text":"US GDP grew by 2.4% in the second quarter of 2023.",'
        '"type":"economic","verbatim_span":"GDP grew by 2.4% in the second quarter of 2023"}]'
    )
    with patch(
        "app.agents.claim_extraction.call_llm_with_retry", new_callable=AsyncMock
    ) as mock_llm:
        mock_llm.return_value = make_llm_response(response)
        result = await extract_claims(text, mock_provider)
    assert len(result) == 1
    assert result[0].type == ClaimType.ECONOMIC


# UT-CEA-09: historical claim → Claim.type == ClaimType.HISTORICAL
@pytest.mark.asyncio
async def test_cea_09_historical_type(mock_provider):
    text = "World War II ended in 1945 with the surrender of Nazi Germany and Imperial Japan."
    response = (
        '[{"text":"World War II ended in 1945 with the surrender of Nazi Germany and Imperial Japan.",'
        '"type":"historical","verbatim_span":"World War II ended in 1945"}]'
    )
    with patch(
        "app.agents.claim_extraction.call_llm_with_retry", new_callable=AsyncMock
    ) as mock_llm:
        mock_llm.return_value = make_llm_response(response)
        result = await extract_claims(text, mock_provider)
    assert len(result) == 1
    assert result[0].type == ClaimType.HISTORICAL


# UT-CEA-10: mock LLM returns malformed JSON → LLMParseError raised → graceful empty list
@pytest.mark.asyncio
async def test_cea_10_malformed_json_graceful_degradation(mock_provider):
    text = "The unemployment rate fell to 3.7% in October 2023."
    with patch(
        "app.agents.claim_extraction.call_llm_with_retry", new_callable=AsyncMock
    ) as mock_llm:
        mock_llm.side_effect = LLMParseError("JSON parse failed after retry")
        result = await extract_claims(text, mock_provider)
    assert result == []


# UT-CEA-12: span with curly quotes / em-dash → normalised match passes (FR-12)
@pytest.mark.asyncio
async def test_cea_12_normalised_span_unicode_variants(mock_provider):
    # Source text uses straight quotes and a hyphen (as typically seen after
    # clean_for_llm strips IPA).  LLM returns the span with curly quotes and
    # an en-dash — minor Unicode variants that must not cause the claim to
    # be silently dropped.
    text = "The report covers 1939-1945 and the 'post-war' recovery period."
    # LLM returns span with en-dash (–) and curly quotes (‘’)
    llm_span = "report covers 1939–1945 and the ‘post-war’"
    response = json.dumps(
        [
            {
                "text": "The report covers 1939-1945 and the post-war recovery period.",
                "type": "historical",
                "verbatim_span": llm_span,
            }
        ]
    )
    with patch(
        "app.agents.claim_extraction.call_llm_with_retry", new_callable=AsyncMock
    ) as mock_llm:
        mock_llm.return_value = make_llm_response(response)
        result = await extract_claims(text, mock_provider)
    assert len(result) == 1, "normalised span should match despite Unicode differences"


# UT-CEA-11: LLM provider unavailable (429/5xx/timeout) at extraction → distinct
# "llm_unavailable" sentinel (NFR-8a), NOT [] / no_claims. (Parse failure above
# still degrades to []; this is the provider-down path the user-facing message
# must distinguish.)
@pytest.mark.asyncio
async def test_cea_11_provider_unavailable_returns_llm_unavailable(mock_provider):
    text = "The unemployment rate fell to 3.7% in October 2023."
    with patch(
        "app.agents.claim_extraction.call_llm_with_retry", new_callable=AsyncMock
    ) as mock_llm:
        mock_llm.side_effect = RuntimeError("429 RESOURCE_EXHAUSTED quota exceeded")
        result = await extract_claims(text, mock_provider)
    assert result == "llm_unavailable"
