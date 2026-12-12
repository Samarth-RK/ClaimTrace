"""WP2 — metrics (DESIGN §12.4, §9.1, §9.4; UT-MET-01..09)."""

from datetime import UTC, datetime

import pytest

from claimtrace_agent.deterministic.metrics import (
    compute_metrics,
    context_risk_from,
    cross_conflict_severity,
    intra_conflict_gate,
    with_grounding,
)
from claimtrace_agent.models.common import ClaimType, ContextArchetype, Stance
from claimtrace_agent.models.domain import (
    Claim,
    ConflictPair,
    ContextAssessment,
    IntraConflictResult,
    ScoredSource,
)

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 11, 10, 0, tzinfo=UTC)
S, C, N = Stance.SUPPORTING, Stance.CONTRADICTING, Stance.NEUTRAL


def src(
    sid: str,
    comp: float,
    role: Stance = S,
    *,
    core: Stance | None = None,
    cred: float = 7.0,
    unknown: bool = False,
) -> ScoredSource:
    return ScoredSource(
        source_id=sid,
        url=f"https://{sid.lower()}.example.org/x",
        title="t",
        snippet="s",
        domain=f"{sid.lower()}.example.org",
        published_at=None,
        retrieved_at=NOW,
        credibility_score=cred,
        relevance_score=7.0,
        recency_score=6.0,
        composite_score=comp,
        role=role,
        core_stance=core or role,
        recency_estimated=True,
        summary="s",
        domain_unknown=unknown,
        credibility_tier="tier2_press",
    )


def claim(implied: str | None = None) -> Claim:
    return Claim(
        id="c1",
        text="Drug Q users were hospitalised more often in Country Z.",
        type=ClaimType.MEDICAL,
        verbatim_span="hospitalised more often",
        literal_core="Drug Q users were hospitalised more often.",
        implied_conclusion=implied,
    )


NO_CONTEXT = ContextAssessment(present=False)
NO_INTRA = IntraConflictResult(claim_id="c1", audited=False)


def test_ut_met_01_composite_weighted_support_contradiction() -> None:
    top = [src("S1", 9.0, S), src("S2", 3.5, C), src("S3", 3.5, N)]
    m = compute_metrics(claim(), top, NO_CONTEXT, NO_INTRA, [])
    # v1 UT-VS-04b: 9/16 = 0.5625 ; 3.5/16 = 0.21875 (rounded to 3 dp)
    assert m.support_score == 0.562
    assert m.contradiction_score == 0.219
    assert (m.support_count, m.contradict_count, m.neutral_count, m.source_count) == (1, 1, 1, 3)


def test_ut_met_02_zero_weight_falls_back_to_counts_and_empty_is_zero() -> None:
    top = [src("S1", 0.0, S), src("S2", 0.0, S), src("S3", 0.0, C), src("S4", 0.0, N)]
    m = compute_metrics(claim(), top, NO_CONTEXT, NO_INTRA, [])
    assert (m.support_score, m.contradiction_score) == (0.5, 0.25)
    empty = compute_metrics(claim(), [], NO_CONTEXT, NO_INTRA, [])
    assert (empty.source_count, empty.support_score, empty.contradiction_score) == (0, 0.0, 0.0)
    assert (empty.avg_credibility, empty.confidence, empty.agreement_factor) == (0.0, 0.0, 1.0)
    assert empty.core_support_score == 0.0 and empty.any_domain_unknown is False


def test_ut_met_03_agreement_factor_and_confidence() -> None:
    all_support = compute_metrics(claim(), [src("S1", 8.0), src("S2", 7.0)], NO_CONTEXT, NO_INTRA, [])
    assert all_support.agreement_factor == 1.0
    assert all_support.confidence == 0.75  # (7.5 / 10) * 1.0
    minority = compute_metrics(
        claim(), [src("S1", 8.0), src("S2", 8.0), src("S3", 4.0, C)], NO_CONTEXT, NO_INTRA, []
    )
    assert minority.agreement_factor == 0.6  # contradiction 0.2 ≤ 0.5
    assert minority.confidence == round((20 / 3 / 10) * 0.6, 2) == 0.4
    majority = compute_metrics(claim(), [src("S1", 2.0), src("S2", 8.0, C)], NO_CONTEXT, NO_INTRA, [])
    assert majority.agreement_factor == 0.3  # contradiction 0.8 > 0.5
    assert majority.confidence == 0.15
    exactly_half = compute_metrics(claim(), [src("S1", 5.0), src("S2", 5.0, C)], NO_CONTEXT, NO_INTRA, [])
    assert exactly_half.agreement_factor == 0.6  # 0.5 is not > 0.5


def test_ut_met_04_avg_credibility_is_mean_composite() -> None:
    top = [src("S1", 8.0, cred=9.5), src("S2", 6.0, cred=2.0), src("S3", 7.0, cred=5.0)]
    m = compute_metrics(claim(), top, NO_CONTEXT, NO_INTRA, [])
    assert m.avg_credibility == 7.0


def test_ut_met_05_intra_and_cross_severity_selection() -> None:
    top = [src("S1", 8.0), src("S2", 7.0, C)]
    audited_no_conflict = IntraConflictResult(claim_id="c1", audited=True, intra_conflict=False, severity=0.0)
    assert compute_metrics(claim(), top, NO_CONTEXT, audited_no_conflict, []).intra_conflict_severity == 0.0
    conflict = IntraConflictResult(claim_id="c1", audited=True, intra_conflict=True, severity=0.7)
    assert compute_metrics(claim(), top, NO_CONTEXT, conflict, []).intra_conflict_severity == 0.7

    def pair(a: str, b: str, sev: float) -> ConflictPair:
        return ConflictPair(
            claim_a_id=a,
            claim_b_id=b,
            source_a_id="S1",
            source_b_id="S2",
            source_a_url="https://a.example.org",
            source_b_url="https://b.example.org",
            conflict_description="x",
            severity=sev,
        )

    cross = [pair("c2", "c3", 0.95), pair("c1", "c2", 0.4), pair("c3", "c1", 0.65)]
    assert compute_metrics(claim(), top, NO_CONTEXT, NO_INTRA, cross).max_cross_conflict_severity == 0.65
    assert compute_metrics(claim(), top, NO_CONTEXT, NO_INTRA, [cross[0]]).max_cross_conflict_severity == 0.0


@pytest.mark.parametrize(
    ("roles_creds", "expected"),
    [
        ([(S, 7.0), (C, 7.0)], True),
        ([(S, 6.0), (C, 9.0), (C, 9.0)], False),  # 6.0 is not > 6.0
        ([(S, 6.1), (C, 6.1)], True),
        ([(S, 9.0), (S, 9.0), (C, 5.0)], False),  # contradicting source not eligible
        ([(S, 9.0), (N, 9.0)], False),
        ([(C, 9.0)], False),
        ([], False),
    ],
)
def test_ut_met_06_intra_conflict_gate(roles_creds: list[tuple[Stance, float]], expected: bool) -> None:
    top = [src(f"S{i + 1}", 7.0, role, cred=cred) for i, (role, cred) in enumerate(roles_creds)]
    assert intra_conflict_gate(top) is expected


def test_ut_met_07_context_risk_from() -> None:
    assert context_risk_from(NO_CONTEXT, {"S1"}) == (0.0, False)
    ctx = ContextAssessment(
        present=True,
        archetype=ContextArchetype.MISSING_DENOMINATOR,
        severity=0.8,
        missing_context="Context missing: per-capita rate",
        grounding_source_ids=["S3"],
    )
    assert context_risk_from(ctx, {"S1", "S3"}) == (0.8, True)
    assert context_risk_from(ctx, {"S1"}) == (0.5, False)
    low = ctx.model_copy(update={"severity": 0.3})
    assert context_risk_from(low, set()) == (0.3, False)
    grounded = with_grounding(ctx, {"S3"})
    assert grounded.grounded is True and ctx.grounded is False
    assert with_grounding(ctx, set()).grounded is False
    # compute_metrics honours a context already grounded in an assessed (non-top) source
    m = compute_metrics(claim(), [src("S1", 7.0), src("S2", 7.0)], grounded, NO_INTRA, [])
    assert m.context_risk == 0.8
    m_ungrounded = compute_metrics(claim(), [src("S1", 7.0), src("S2", 7.0)], ctx, NO_INTRA, [])
    assert m_ungrounded.context_risk == 0.5


@pytest.mark.parametrize(
    ("implied", "core_roles", "roles", "expected"),
    [
        ("so Drug Q is dangerous", [S, S, C], [S, C, C], True),  # core 2/3 ≥ .5, contra 2/3 ≥ .3
        (None, [S, S, C], [S, C, C], False),  # no implied conclusion
        ("so Drug Q is dangerous", [S, N, N], [S, C, C], False),  # core support 1/3 < .5
        ("so Drug Q is dangerous", [S, S, S], [S, S, S], False),  # contradiction 0 < .3
        ("so Drug Q is dangerous", [S, S, N, N], [S, S, C, N], False),  # contradiction .25 < .3
        ("so Drug Q is dangerous", [S, S, N, N], [S, C, C, N], True),  # core .5, contra .5
    ],
)
def test_ut_met_08_true_premise_signal(
    implied: str | None, core_roles: list[Stance], roles: list[Stance], expected: bool
) -> None:
    top = [
        src(f"S{i + 1}", 5.0, role, core=core)
        for i, (role, core) in enumerate(zip(roles, core_roles, strict=True))
    ]
    m = compute_metrics(claim(implied), top, NO_CONTEXT, NO_INTRA, [])
    assert m.true_premise_signal is expected


def test_ut_met_08_core_scores_use_core_stance() -> None:
    top = [src("S1", 6.0, C, core=S), src("S2", 4.0, C, core=C)]
    m = compute_metrics(claim("so it fails"), top, NO_CONTEXT, NO_INTRA, [])
    assert (m.support_score, m.contradiction_score) == (0.0, 1.0)
    assert (m.core_support_score, m.core_contradiction_score) == (0.6, 0.4)


def test_ut_met_09_cross_conflict_severity() -> None:
    assert cross_conflict_severity(0.8, 9.0, 7.0) == 0.64
    assert cross_conflict_severity(1.0, 10.0, 10.0) == 1.0
    assert cross_conflict_severity(1.7, 10.0, 10.0) == 1.0  # LLM severity clamped
    assert cross_conflict_severity(-0.2, 9.0, 9.0) == 0.0
    assert cross_conflict_severity(0.5, 4.5, 4.5) == 0.23  # 0.225 → 0.23 (2 dp)


def test_any_domain_unknown_flag() -> None:
    m = compute_metrics(claim(), [src("S1", 7.0), src("S2", 7.0, unknown=True)], NO_CONTEXT, NO_INTRA, [])
    assert m.any_domain_unknown is True
