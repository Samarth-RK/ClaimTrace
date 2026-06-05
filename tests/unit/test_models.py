# Spec ref: §16.3 Pydantic Models — UT-MDL-01…06
import pytest
from datetime import datetime, timezone
from pydantic import ValidationError
from app.models import (
    Claim,
    ClaimType,
    RankedSource,
    SourceRole,
    ClaimVerdict,
    Verdict,
    EvidenceMetrics,
    VerificationResult,
    ReasoningChain,
)


# Helper: build a minimal valid RankedSource
def make_ranked_source(**overrides):
    base = dict(
        url="https://reuters.com/article/1",
        title="Test article",
        snippet="Some evidence snippet",
        domain="reuters.com",
        retrieved_at=datetime.now(timezone.utc),
        published_at=None,
        credibility_score=7.5,
        relevance_score=8.0,
        recency_score=9.0,
        recency_estimated=False,
        composite_score=7.95,
        role=SourceRole.SUPPORTING,
        summary="Some evidence snippet",
        domain_unknown=False,
    )
    base.update(overrides)
    return RankedSource(**base)


# UT-MDL-01: Claim with missing verbatim_span raises ValidationError
def test_claim_missing_verbatim_span():
    with pytest.raises(ValidationError):
        Claim(id="abc", text="GDP grew 3%", type=ClaimType.ECONOMIC, verifiable=True)


# UT-MDL-02: RankedSource with composite_score=-0.1 raises ValidationError
def test_ranked_source_negative_composite():
    with pytest.raises(ValidationError):
        make_ranked_source(composite_score=-0.1)


# UT-MDL-03: ClaimVerdict with invalid verdict string raises ValidationError
def test_claim_verdict_invalid_verdict():
    with pytest.raises(ValidationError):
        chain = ReasoningChain(
            step_extraction="x",
            step_retrieval="x",
            step_ranking="x",
            step_context="x",
            step_conflict="x",
            step_metrics="x",
            step_verdict="x",
            arbiter_note=None,
        )
        ClaimVerdict(
            claim_id="abc",
            claim_text="test",
            verdict="FAKE_VERDICT",
            confidence=0.7,
            verdict_rule="VERIFIED rule",
            reasoning_chain=chain,
            sources=[],
            context_gap=None,
            error_flag=None,
        )


# UT-MDL-04: EvidenceMetrics with confidence=1.1 raises ValidationError
def test_evidence_metrics_confidence_out_of_range():
    with pytest.raises(ValidationError):
        EvidenceMetrics(
            claim_id="abc",
            support_score=0.8,
            contradiction_score=0.1,
            context_risk=0.0,
            intra_conflict_severity=0.0,
            avg_credibility=7.0,
            agreement_factor=1.0,
            confidence=1.1,
            source_count=3,
        )


# UT-MDL-05: VerificationResult with empty verdicts list raises ValidationError
def test_verification_result_empty_verdicts():
    with pytest.raises(ValidationError):
        VerificationResult(
            request_id="abc",
            source_url="https://example.com",
            claims_processed=0,
            verdicts=[],
            cross_conflicts=[],
            pipeline_duration_ms=1000,
            timestamp=datetime.now(timezone.utc),
        )


# UT-MDL-06: Valid VerificationResult serialises to valid JSON
def test_verification_result_valid_serialises():
    source = make_ranked_source()
    chain = ReasoningChain(
        step_extraction="claim extracted",
        step_retrieval="3 queries issued",
        step_ranking="top 5 selected",
        step_context="no gap",
        step_conflict="severity 0.0",
        step_metrics="support 0.8",
        step_verdict="VERIFIED rule fired",
        arbiter_note=None,
    )
    verdict = ClaimVerdict(
        claim_id="claim-1",
        claim_text="GDP grew 3%",
        verdict=Verdict.VERIFIED,
        confidence=0.72,
        verdict_rule="VERIFIED rule",
        reasoning_chain=chain,
        sources=[source],
        context_gap=None,
        error_flag=None,
    )
    result = VerificationResult(
        request_id="req-1",
        source_url="https://example.com",
        claims_processed=1,
        verdicts=[verdict],
        cross_conflicts=[],
        pipeline_duration_ms=2400,
        timestamp=datetime.now(timezone.utc),
    )
    json_str = result.model_dump_json()
    assert "VERIFIED" in json_str
    assert "reuters.com" in json_str
