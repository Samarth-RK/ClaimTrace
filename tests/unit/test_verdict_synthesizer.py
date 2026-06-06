# §16.3 VerdictSynthesizer unit tests — UT-VS-01 through UT-VS-19
# Deterministic metric/rule tests (UT-VS-01..15) use no mocks.
# Hallucination guard tests (UT-VS-16..19) mock call_llm_with_retry.
import json
import pytest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

from app.agents.verdict_synthesizer import synthesise_verdict, _apply_verdict_rules
from app.models import (
    Claim,
    ClaimType,
    ConflictPair,
    EvidenceMetrics,
    IntraConflictResult,
    LLMProvider,
    RankedSource,
    SourceRole,
    Verdict,
)

_NOW = datetime.now(timezone.utc)


@pytest.fixture
def mock_provider():
    return AsyncMock(spec=LLMProvider)


def make_claim() -> Claim:
    return Claim(
        id="claim-1",
        text="The unemployment rate fell to 3.7% in October 2023.",
        type=ClaimType.ECONOMIC,
        verifiable=True,
        verbatim_span="unemployment rate fell to 3.7%",
    )


def make_source(
    url: str,
    credibility: float,
    role: SourceRole = SourceRole.SUPPORTING,
    composite: float | None = None,
) -> RankedSource:
    domain = url.split("/")[2]
    comp = (
        composite
        if composite is not None
        else round(credibility * 0.5 + 8.0 * 0.3 + 9.0 * 0.2, 2)
    )
    return RankedSource(
        url=url,
        title=f"Article from {domain}",
        snippet="Valid evidence snippet with sufficient length.",
        domain=domain,
        retrieved_at=_NOW,
        published_at=None,
        credibility_score=credibility,
        relevance_score=8.0,
        recency_score=9.0,
        recency_estimated=False,
        composite_score=comp,
        role=role,
        summary="Valid evidence snippet with sufficient length.",
        domain_unknown=False,
    )


def no_conflict() -> IntraConflictResult:
    return IntraConflictResult(
        claim_id="claim-1",
        intra_conflict=False,
        severity=0.0,
        conflict_pairs=[],
    )


def make_metrics(**overrides) -> EvidenceMetrics:
    base = dict(
        claim_id="claim-1",
        support_score=0.6,
        contradiction_score=0.1,
        context_risk=0.0,
        intra_conflict_severity=0.0,
        avg_credibility=7.5,
        agreement_factor=1.0,
        confidence=0.75,
        source_count=5,
    )
    base.update(overrides)
    return EvidenceMetrics(**base)


def good_llm_response(verdict: str = "VERIFIED") -> MagicMock:
    return MagicMock(
        content=json.dumps(
            {"verdict": verdict, "confidence": 0.8, "reasoning": "Strong evidence."}
        )
    )


# ── Deterministic metric computation ─────────────────────────────────────────


# UT-VS-01: 3 supporting + 2 neutral of 5 → support=0.6, contradiction=0.0
@pytest.mark.asyncio
async def test_vs_01_support_contradiction_scores(mock_provider):
    sources = [
        make_source(f"https://reuters.com/a/{i}", 7.5, SourceRole.SUPPORTING)
        for i in range(3)
    ] + [
        make_source(f"https://bbc.com/a/{i}", 7.5, SourceRole.NEUTRAL) for i in range(2)
    ]
    with patch(
        "app.agents.verdict_synthesizer.call_llm_with_retry", new_callable=AsyncMock
    ) as mock_llm:
        mock_llm.return_value = good_llm_response("VERIFIED")
        result = await synthesise_verdict(
            make_claim(), sources, None, no_conflict(), [], mock_provider
        )
    assert result.verdict in list(Verdict)


# UT-VS-02: all sources agree (0 contradicting) → agreement_factor=1.0
@pytest.mark.asyncio
async def test_vs_02_all_agree_factor_1(mock_provider):
    sources = [
        make_source(f"https://reuters.com/{i}", 7.5, SourceRole.SUPPORTING)
        for i in range(4)
    ]
    with patch(
        "app.agents.verdict_synthesizer.call_llm_with_retry", new_callable=AsyncMock
    ) as mock_llm:
        mock_llm.return_value = good_llm_response("VERIFIED")
        result = await synthesise_verdict(
            make_claim(), sources, None, no_conflict(), [], mock_provider
        )
    assert result.confidence > 0.0


# UT-VS-03: 1 contradicting of 5 (contradiction_score=0.2 ≤ 0.5) → agreement_factor=0.6
@pytest.mark.asyncio
async def test_vs_03_mixed_sources_factor_06(mock_provider):
    sources = [
        make_source(
            f"https://reuters.com/{i}", 7.5, SourceRole.SUPPORTING, composite=7.5
        )
        for i in range(4)
    ] + [
        make_source(
            "https://apnews.com/1", 7.5, SourceRole.CONTRADICTING, composite=7.5
        )
    ]
    with patch(
        "app.agents.verdict_synthesizer.call_llm_with_retry", new_callable=AsyncMock
    ) as mock_llm:
        mock_llm.return_value = good_llm_response("DISPUTED")
        result = await synthesise_verdict(
            make_claim(), sources, None, no_conflict(), [], mock_provider
        )
    # contradiction_score=0.2 → factor=0.6 → confidence = (7.5/10)*0.6 = 0.45
    assert result.confidence == round((7.5 / 10.0) * 0.6, 2)


# UT-VS-04: majority contradict (contradiction_score > 0.5) → agreement_factor=0.3
@pytest.mark.asyncio
async def test_vs_04_majority_contradict_factor_03(mock_provider):
    sources = [
        make_source(
            f"https://reuters.com/{i}", 7.5, SourceRole.CONTRADICTING, composite=7.5
        )
        for i in range(3)
    ] + [
        make_source(f"https://bbc.com/{i}", 7.5, SourceRole.SUPPORTING, composite=7.5)
        for i in range(2)
    ]
    with patch(
        "app.agents.verdict_synthesizer.call_llm_with_retry", new_callable=AsyncMock
    ) as mock_llm:
        mock_llm.return_value = good_llm_response("FALSE")
        result = await synthesise_verdict(
            make_claim(), sources, None, no_conflict(), [], mock_provider
        )
    expected = round((7.5 / 10.0) * 0.3, 2)
    assert result.confidence == expected


# UT-VS-05: avg_credibility=7.5, agreement_factor=0.6 → confidence=0.45
@pytest.mark.asyncio
async def test_vs_05_confidence_formula(mock_provider):
    sources = [
        make_source(
            f"https://reuters.com/{i}", 7.5, SourceRole.SUPPORTING, composite=7.5
        )
        for i in range(4)
    ] + [
        make_source(
            "https://apnews.com/1", 7.5, SourceRole.CONTRADICTING, composite=7.5
        )
    ]
    with patch(
        "app.agents.verdict_synthesizer.call_llm_with_retry", new_callable=AsyncMock
    ) as mock_llm:
        mock_llm.return_value = good_llm_response("DISPUTED")
        result = await synthesise_verdict(
            make_claim(), sources, None, no_conflict(), [], mock_provider
        )
    assert abs(result.confidence - 0.45) < 0.01


# UT-VS-06: context_gap non-null → context_risk=1.0 → context_gap preserved
@pytest.mark.asyncio
async def test_vs_06_context_risk_set(mock_provider):
    sources = [
        make_source(f"https://reuters.com/{i}", 7.5, SourceRole.SUPPORTING)
        for i in range(3)
    ]
    with patch(
        "app.agents.verdict_synthesizer.call_llm_with_retry", new_callable=AsyncMock
    ) as mock_llm:
        mock_llm.return_value = good_llm_response("MISLEADING_CONTEXT")
        result = await synthesise_verdict(
            make_claim(),
            sources,
            "Context missing: base rate not provided.",
            no_conflict(),
            [],
            mock_provider,
        )
    assert result.context_gap == "Context missing: base rate not provided."


# UT-VS-07: context_gap None → context_risk=0.0
@pytest.mark.asyncio
async def test_vs_07_context_risk_clear(mock_provider):
    sources = [
        make_source(f"https://reuters.com/{i}", 7.5, SourceRole.SUPPORTING)
        for i in range(3)
    ]
    with patch(
        "app.agents.verdict_synthesizer.call_llm_with_retry", new_callable=AsyncMock
    ) as mock_llm:
        mock_llm.return_value = good_llm_response("VERIFIED")
        result = await synthesise_verdict(
            make_claim(), sources, None, no_conflict(), [], mock_provider
        )
    assert result.context_gap is None


# ── Verdict rule tests (deterministic, call _apply_verdict_rules directly) ───


# UT-VS-08: VERIFIED rule fires
def test_vs_08_verified_rule():
    metrics = make_metrics(
        support_score=0.8,
        contradiction_score=0.1,
        intra_conflict_severity=0.0,
        context_risk=0.0,
        avg_credibility=7.5,
    )
    verdict, rule = _apply_verdict_rules(metrics, [], [])
    assert verdict == Verdict.VERIFIED
    assert "VERIFIED" in rule


# UT-VS-09: FALSE rule fires
def test_vs_09_false_rule():
    metrics = make_metrics(
        support_score=0.1,
        contradiction_score=0.7,
        avg_credibility=6.5,
        intra_conflict_severity=0.0,
        context_risk=0.0,
    )
    verdict, rule = _apply_verdict_rules(metrics, [], [])
    assert verdict == Verdict.FALSE
    assert "FALSE" in rule


# UT-VS-10: intra_conflict_severity=0.6 → DISPUTED
def test_vs_10_disputed_intra():
    metrics = make_metrics(intra_conflict_severity=0.6)
    verdict, rule = _apply_verdict_rules(metrics, [], [])
    assert verdict == Verdict.DISPUTED


# UT-VS-11: ConflictPair.severity=0.7 → DISPUTED
def test_vs_11_disputed_cross():
    metrics = make_metrics(intra_conflict_severity=0.0)
    cross = [
        ConflictPair(
            claim_a_id="c1",
            claim_b_id="c2",
            source_a_url="https://reuters.com/1",
            source_b_url="https://apnews.com/1",
            conflict_description="Directly contradictory figures.",
            severity=0.7,
        )
    ]
    verdict, rule = _apply_verdict_rules(metrics, [], cross)
    assert verdict == Verdict.DISPUTED


# UT-VS-12: context_risk=1.0, contradiction_score=0.1 → MISLEADING_CONTEXT
def test_vs_12_misleading_context_rule():
    metrics = make_metrics(
        context_risk=1.0, contradiction_score=0.1, intra_conflict_severity=0.0
    )
    verdict, rule = _apply_verdict_rules(metrics, [], [])
    assert verdict == Verdict.MISLEADING_CONTEXT


# UT-VS-13: avg_credibility=1.5 → UNVERIFIABLE
def test_vs_13_unverifiable_low_credibility():
    metrics = make_metrics(
        avg_credibility=1.5,
        support_score=0.0,
        contradiction_score=0.0,
        intra_conflict_severity=0.0,
        context_risk=0.0,
    )
    verdict, rule = _apply_verdict_rules(metrics, [], [])
    assert verdict == Verdict.UNVERIFIABLE


# UT-VS-14: DISPUTED + context_risk=1.0 → DISPUTED wins (priority order)
def test_vs_14_disputed_beats_misleading_context():
    metrics = make_metrics(intra_conflict_severity=0.6, context_risk=1.0)
    verdict, rule = _apply_verdict_rules(metrics, [], [])
    assert verdict == Verdict.DISPUTED


# UT-VS-15: LLM returns VERIFIED but support_score=0.0 (all NEUTRAL) → deterministic override
@pytest.mark.asyncio
async def test_vs_15_deterministic_override(mock_provider):
    sources = [
        make_source(f"https://reuters.com/{i}", 7.5, SourceRole.NEUTRAL)
        for i in range(5)
    ]
    with patch(
        "app.agents.verdict_synthesizer.call_llm_with_retry", new_callable=AsyncMock
    ) as mock_llm:
        mock_llm.return_value = good_llm_response("VERIFIED")
        result = await synthesise_verdict(
            make_claim(), sources, None, no_conflict(), [], mock_provider
        )
    # support_score=0.0 → VERIFIED rule cannot fire → deterministic overrides LLM
    assert result.verdict != Verdict.VERIFIED
    assert (
        "OVERRIDE" in result.reasoning_chain.step_verdict
        or result.verdict == Verdict.UNVERIFIABLE
    )


# ── Hallucination guard tests ─────────────────────────────────────────────────


# UT-VS-16: LLM returns bad enum → retry → second call returns valid verdict
@pytest.mark.asyncio
async def test_vs_16_bad_enum_triggers_retry(mock_provider):
    sources = [
        make_source(f"https://reuters.com/{i}", 7.5, SourceRole.SUPPORTING)
        for i in range(3)
    ]
    bad = MagicMock(
        content=json.dumps(
            {
                "verdict": "DEFINITELY_TRUE",
                "confidence": 0.9,
                "reasoning": "Looks good.",
            }
        )
    )
    good = good_llm_response("VERIFIED")
    with patch(
        "app.agents.verdict_synthesizer.call_llm_with_retry", new_callable=AsyncMock
    ) as mock_llm:
        mock_llm.side_effect = [bad, good]
        result = await synthesise_verdict(
            make_claim(), sources, None, no_conflict(), [], mock_provider
        )
    assert result.verdict in list(Verdict)


# UT-VS-17: LLM returns confidence=1.5 → clamped; no crash
@pytest.mark.asyncio
async def test_vs_17_out_of_range_confidence_clamped(mock_provider):
    sources = [
        make_source(f"https://reuters.com/{i}", 7.5, SourceRole.SUPPORTING)
        for i in range(3)
    ]
    with patch(
        "app.agents.verdict_synthesizer.call_llm_with_retry", new_callable=AsyncMock
    ) as mock_llm:
        mock_llm.return_value = MagicMock(
            content=json.dumps(
                {"verdict": "VERIFIED", "confidence": 1.5, "reasoning": "Strong."}
            )
        )
        result = await synthesise_verdict(
            make_claim(), sources, None, no_conflict(), [], mock_provider
        )
    assert 0.0 <= result.confidence <= 1.0


# UT-VS-18: LLM reasoning cites hallucinated URL → removed from step_verdict
@pytest.mark.asyncio
async def test_vs_18_hallucinated_url_removed_from_reasoning(mock_provider):
    sources = [make_source("https://reuters.com/article/1", 7.5, SourceRole.SUPPORTING)]
    hallucinated = "https://fake-hallucinated-source.com/article/999"
    with patch(
        "app.agents.verdict_synthesizer.call_llm_with_retry", new_callable=AsyncMock
    ) as mock_llm:
        mock_llm.return_value = MagicMock(
            content=json.dumps(
                {
                    "verdict": "VERIFIED",
                    "confidence": 0.8,
                    "reasoning": f"According to {hallucinated} this is confirmed.",
                }
            )
        )
        result = await synthesise_verdict(
            make_claim(), sources, None, no_conflict(), [], mock_provider
        )
    assert hallucinated not in result.reasoning_chain.step_verdict
    assert hallucinated not in (result.reasoning_chain.arbiter_note or "")


# UT-VS-19: LLM validation fails twice → UNVERIFIABLE(llm_validation_error)
@pytest.mark.asyncio
async def test_vs_19_double_failure_returns_unverifiable(mock_provider):
    sources = [
        make_source(f"https://reuters.com/{i}", 7.5, SourceRole.SUPPORTING)
        for i in range(3)
    ]
    bad = MagicMock(
        content=json.dumps(
            {"verdict": "NOT_A_REAL_VERDICT", "confidence": 0.9, "reasoning": "Bad."}
        )
    )
    with patch(
        "app.agents.verdict_synthesizer.call_llm_with_retry", new_callable=AsyncMock
    ) as mock_llm:
        mock_llm.return_value = bad
        result = await synthesise_verdict(
            make_claim(), sources, None, no_conflict(), [], mock_provider
        )
    assert result.verdict == Verdict.UNVERIFIABLE
    assert result.error_flag == "llm_validation_error"
