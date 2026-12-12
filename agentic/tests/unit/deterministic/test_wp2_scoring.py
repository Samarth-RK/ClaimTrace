"""WP2 — composite score and ScoredSource build (DESIGN §12.3; UT-SCO-01..02)."""

from datetime import UTC, datetime

import pytest

from claimtrace_agent.deterministic.scoring import build_scored_sources, composite_score
from claimtrace_agent.models.common import ClaimType, SearchPurpose, Stance
from claimtrace_agent.models.domain import (
    Claim,
    ContextAssessment,
    EvidenceAssessment,
    SourceAssessment,
    SourceRecord,
)

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 11, 10, 0, tzinfo=UTC)


def make_claim(claim_type: ClaimType = ClaimType.ECONOMIC) -> Claim:
    return Claim(
        id="c1",
        text="Country Z unemployment fell to 4 percent in 2026.",
        type=claim_type,
        verbatim_span="unemployment fell to 4 percent",
        literal_core="Country Z unemployment fell to 4 percent in 2026.",
    )


def make_record(
    sid: str, cred: float, *, window: str | None = None, snippet: str = "snippet text here"
) -> SourceRecord:
    return SourceRecord(
        source_id=sid,
        url=f"https://site{sid.lower()}.example.com/a",
        canonical_url=f"https://site{sid.lower()}.example.com/a",
        title=f"Title {sid}",
        domain=f"site{sid.lower()}.example.com",
        snippet=snippet,
        published_at=datetime(2026, 10, 1, tzinfo=UTC),
        retrieved_at=NOW,
        credibility_score=cred,
        credibility_tier="tier2_press",
        domain_unknown=False,
        first_purpose=SearchPurpose.DIRECT,
        page_window=window,
    )


def assess(sid: str, rel: float, stance: Stance, core: Stance | None = None) -> SourceAssessment:
    return SourceAssessment.model_construct(
        source_id=sid,
        relevance_score=rel,
        stance=stance,
        core_stance=core or stance,
        evidence_quote="quote",
        rationale="because",
    )


def test_ut_sco_01_default_and_historical_weights() -> None:
    assert composite_score(8.0, 6.0, 10.0, ClaimType.ECONOMIC) == 7.8  # 4.0 + 1.8 + 2.0
    assert composite_score(8.0, 6.0, 10.0, ClaimType.HISTORICAL) == 7.3  # 5.2 + 2.1
    assert composite_score(8.0, 6.0, 1.0, ClaimType.HISTORICAL) == 7.3  # recency ignored
    assert (
        composite_score(7.75, 7.0, 6.0, ClaimType.MEDICAL) == 7.17
    )  # 3.875+2.1+1.2 = 7.1749999 in binary floating point
    assert composite_score(10.0, 10.0, 10.0, ClaimType.OTHER) == 10.0
    assert composite_score(20.0, 20.0, 20.0, ClaimType.OTHER) == 10.0  # clamp high
    assert composite_score(-5.0, 0.0, 0.0, ClaimType.OTHER) == 0.0  # clamp low


def test_ut_sco_02_build_scored_sources() -> None:
    claim = make_claim()
    records = [
        make_record("S1", 7.0, window="W" * 800),
        make_record("S2", 9.0),
        make_record("S3", 7.0),
        make_record("S4", 5.0),
    ]
    assessment = EvidenceAssessment.model_construct(
        claim_id="c1",
        assessments=[
            assess("S1", 7.0, Stance.SUPPORTING),
            assess("S2", 12.0, Stance.CONTRADICTING, Stance.SUPPORTING),  # out of range → clamp 10
            assess("S3", 7.0, Stance.NEUTRAL),
        ],  # S4 unassessed → relevance 0, NEUTRAL
        context=ContextAssessment(present=False),
    )
    scored = build_scored_sources(claim, records, assessment, now=NOW)
    by_id = {s.source_id: s for s in scored}
    assert by_id["S2"].relevance_score == 10.0
    assert (by_id["S2"].role, by_id["S2"].core_stance) == (Stance.CONTRADICTING, Stance.SUPPORTING)
    assert by_id["S1"].summary == "W" * 500
    assert by_id["S3"].summary == "snippet text here"
    assert (by_id["S4"].relevance_score, by_id["S4"].role) == (0.0, Stance.NEUTRAL)
    assert by_id["S1"].evidence_quote == "quote" and by_id["S1"].stance_rationale == "because"
    assert by_id["S1"].recency_score == 10.0 and by_id["S1"].recency_estimated is False
    # sorted by composite desc; S1/S3 tie on composite and credibility → source-id order
    assert [s.source_id for s in scored] == ["S2", "S1", "S3", "S4"]
    assert by_id["S1"].composite_score == by_id["S3"].composite_score


def test_ut_sco_02_tie_break_by_credibility() -> None:
    claim = make_claim(ClaimType.ECONOMIC)
    # both recency 10: S1 = 3.0 + 3.0 + 2.0 = 8.0 ; S2 = 4.5 + 1.5 + 2.0 = 8.0 → credibility wins
    records = [make_record("S1", 6.0), make_record("S2", 9.0)]
    assessment = EvidenceAssessment.model_construct(
        claim_id="c1",
        assessments=[assess("S1", 10.0, Stance.SUPPORTING), assess("S2", 5.0, Stance.SUPPORTING)],
        context=ContextAssessment(present=False),
    )
    scored = build_scored_sources(claim, records, assessment, now=NOW)
    assert [s.composite_score for s in scored] == [8.0, 8.0]
    assert [s.source_id for s in scored] == ["S2", "S1"]


def test_ut_sco_02_historical_weighting_in_build() -> None:
    claim = make_claim(ClaimType.HISTORICAL)
    records = [make_record("S1", 8.0)]
    assessment = EvidenceAssessment.model_construct(
        claim_id="c1",
        assessments=[assess("S1", 6.0, Stance.SUPPORTING)],
        context=ContextAssessment(present=False),
    )
    (only,) = build_scored_sources(claim, records, assessment, now=NOW)
    assert (only.recency_score, only.composite_score) == (10.0, 7.3)
