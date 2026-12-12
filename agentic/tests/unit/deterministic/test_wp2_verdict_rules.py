"""WP2 — verdict rules (DESIGN §12.5, §9.3; UT-VR-01..08)."""

from typing import Any

import pytest

from claimtrace_agent.deterministic.verdict_rules import (
    VERDICT_PRIORITY,
    advisory_verdict,
    apply_verified_floor,
    basis_for_verdict,
    calibrated_confidence,
    should_fast_path,
)
from claimtrace_agent.models.common import Verdict, VerdictBasis
from claimtrace_agent.models.domain import EvidenceMetrics

pytestmark = pytest.mark.unit

V = Verdict


def metrics(**overrides: Any) -> EvidenceMetrics:
    base: dict[str, Any] = {
        "claim_id": "c1",
        "source_count": 4,
        "support_count": 2,
        "contradict_count": 0,
        "neutral_count": 2,
        "support_score": 0.3,
        "contradiction_score": 0.3,
        "core_support_score": 0.3,
        "core_contradiction_score": 0.3,
        "context_risk": 0.0,
        "intra_conflict_severity": 0.0,
        "max_cross_conflict_severity": 0.0,
        "avg_credibility": 7.0,
        "agreement_factor": 1.0,
        "confidence": 0.7,
        "any_domain_unknown": False,
        "true_premise_signal": False,
    }
    base.update(overrides)
    return EvidenceMetrics(**base)


VERIFIED_INPUT = {"support_score": 0.8, "contradiction_score": 0.0}
FALSE_INPUT = {"support_score": 0.1, "contradiction_score": 0.7}
MISLEADING_INPUT = {"context_risk": 0.6, "contradiction_score": 0.1}
DISPUTED_INPUT = {"intra_conflict_severity": 0.5}


def test_ut_vr_01_priority_order() -> None:
    assert VERDICT_PRIORITY == (V.DISPUTED, V.MISLEADING_CONTEXT, V.FALSE, V.VERIFIED, V.UNVERIFIABLE)
    # DISPUTED beats MISLEADING
    assert advisory_verdict(metrics(**MISLEADING_INPUT, **DISPUTED_INPUT)).verdict == V.DISPUTED
    # DISPUTED beats FALSE
    assert advisory_verdict(metrics(**FALSE_INPUT, **DISPUTED_INPUT)).verdict == V.DISPUTED
    # MISLEADING beats VERIFIED when context fires (VERIFIED itself is blocked by context_risk ≥ 0.3)
    assert advisory_verdict(
        metrics(support_score=0.8, contradiction_score=0.0, context_risk=0.7)
    ).verdict == (V.MISLEADING_CONTEXT)
    # MISLEADING is blocked when the claim is refuted → FALSE
    assert advisory_verdict(metrics(**FALSE_INPUT, context_risk=0.9)).verdict == V.FALSE
    # FALSE vs VERIFIED are mutually exclusive by thresholds; VERIFIED beats UNVERIFIABLE
    assert advisory_verdict(metrics(**VERIFIED_INPUT)).verdict == V.VERIFIED
    assert advisory_verdict(metrics()).verdict == V.UNVERIFIABLE
    # the UNVERIFIABLE gate is checked first (beats DISPUTED)
    assert advisory_verdict(metrics(source_count=1, **DISPUTED_INPUT)).verdict == V.UNVERIFIABLE
    assert advisory_verdict(metrics(avg_credibility=3.9, **DISPUTED_INPUT)).verdict == V.UNVERIFIABLE


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({"source_count": 2, **VERIFIED_INPUT}, V.VERIFIED),
        ({"source_count": 1, **VERIFIED_INPUT}, V.UNVERIFIABLE),
        ({"avg_credibility": 4.0, **DISPUTED_INPUT}, V.DISPUTED),
        ({"avg_credibility": 3.99, **DISPUTED_INPUT}, V.UNVERIFIABLE),
        ({"intra_conflict_severity": 0.5}, V.DISPUTED),
        ({"intra_conflict_severity": 0.49}, V.UNVERIFIABLE),
        ({"max_cross_conflict_severity": 0.6}, V.DISPUTED),
        ({"max_cross_conflict_severity": 0.59}, V.UNVERIFIABLE),
        ({"context_risk": 0.6, "contradiction_score": 0.59}, V.MISLEADING_CONTEXT),
        ({"context_risk": 0.59, "contradiction_score": 0.1}, V.UNVERIFIABLE),
        ({"context_risk": 0.6, "contradiction_score": 0.6, "support_score": 0.3}, V.UNVERIFIABLE),
        ({"contradiction_score": 0.6, "support_score": 0.19, "avg_credibility": 5.0}, V.FALSE),
        ({"contradiction_score": 0.59, "support_score": 0.1}, V.UNVERIFIABLE),
        ({"contradiction_score": 0.7, "support_score": 0.2}, V.UNVERIFIABLE),
        ({"contradiction_score": 0.7, "support_score": 0.1, "avg_credibility": 4.99}, V.UNVERIFIABLE),
        ({"support_score": 0.6, "contradiction_score": 0.19}, V.VERIFIED),
        ({"support_score": 0.59, "contradiction_score": 0.0}, V.UNVERIFIABLE),
        ({"support_score": 0.8, "contradiction_score": 0.2}, V.UNVERIFIABLE),
        ({**VERIFIED_INPUT, "intra_conflict_severity": 0.49}, V.VERIFIED),
        ({**VERIFIED_INPUT, "context_risk": 0.29}, V.VERIFIED),
        ({**VERIFIED_INPUT, "context_risk": 0.3}, V.UNVERIFIABLE),
        ({**VERIFIED_INPUT, "avg_credibility": 6.0}, V.VERIFIED),
        ({**VERIFIED_INPUT, "avg_credibility": 5.99}, V.UNVERIFIABLE),
    ],
)
def test_ut_vr_02_boundary_thresholds(overrides: dict[str, Any], expected: Verdict) -> None:
    assert advisory_verdict(metrics(**overrides)).verdict == expected


def _v1_effective_rule(m: EvidenceMetrics) -> Verdict:
    """Transcription of v1 `_apply_verdict_rules` + v1 fast path (verdict_synthesizer.py)."""
    if m.source_count < 2 or m.avg_credibility < 4.0:
        return V.UNVERIFIABLE  # v1 fast path skipped the rule entirely
    if m.intra_conflict_severity >= 0.5 or m.max_cross_conflict_severity >= 0.6:
        return V.DISPUTED
    if m.context_risk == 1.0 and m.contradiction_score < 0.6:
        return V.MISLEADING_CONTEXT
    if m.contradiction_score >= 0.6 and m.support_score < 0.2 and m.avg_credibility >= 5.0:
        return V.FALSE
    if (
        m.support_score >= 0.6
        and m.contradiction_score < 0.2
        and m.intra_conflict_severity < 0.5
        and m.context_risk == 0.0
        and m.avg_credibility >= 6.0
    ):
        return V.VERIFIED
    return V.UNVERIFIABLE


# 20 cases ported from v1 tests/unit/test_verdict_synthesizer.py (UT-VS-08..14) and extended
# with v1 boundary cases; context is binary (0.0 / 1.0).
V1_CASES: list[tuple[dict[str, Any], Verdict]] = [
    ({"support_score": 0.8, "contradiction_score": 0.1}, V.VERIFIED),  # UT-VS-08
    ({"support_score": 0.1, "contradiction_score": 0.7, "avg_credibility": 6.0}, V.FALSE),  # UT-VS-09
    ({"intra_conflict_severity": 0.6}, V.DISPUTED),  # UT-VS-10
    ({"max_cross_conflict_severity": 0.7}, V.DISPUTED),  # UT-VS-11
    ({"context_risk": 1.0, "contradiction_score": 0.1}, V.MISLEADING_CONTEXT),  # UT-VS-12
    ({"avg_credibility": 3.0, "support_score": 0.0, "contradiction_score": 0.0}, V.UNVERIFIABLE),  # UT-VS-13
    ({"intra_conflict_severity": 0.6, "context_risk": 1.0}, V.DISPUTED),  # UT-VS-14
    ({"source_count": 1, "support_score": 1.0, "contradiction_score": 0.0}, V.UNVERIFIABLE),
    (
        {"source_count": 0, "support_score": 0.0, "contradiction_score": 0.0, "avg_credibility": 0.0},
        V.UNVERIFIABLE,
    ),
    ({"support_score": 0.8, "contradiction_score": 0.1, "context_risk": 1.0}, V.MISLEADING_CONTEXT),
    ({"support_score": 0.1, "contradiction_score": 0.7, "context_risk": 1.0}, V.FALSE),
    ({"support_score": 0.1, "contradiction_score": 0.7, "avg_credibility": 4.5}, V.UNVERIFIABLE),
    ({"support_score": 0.8, "contradiction_score": 0.1, "avg_credibility": 5.5}, V.UNVERIFIABLE),
    ({"support_score": 0.5, "contradiction_score": 0.5}, V.UNVERIFIABLE),
    ({"support_score": 0.6, "contradiction_score": 0.0, "avg_credibility": 6.0}, V.VERIFIED),
    ({"support_score": 0.6, "contradiction_score": 0.2}, V.UNVERIFIABLE),
    ({"support_score": 0.19, "contradiction_score": 0.6, "avg_credibility": 5.0}, V.FALSE),
    ({"intra_conflict_severity": 0.4, "support_score": 0.8, "contradiction_score": 0.0}, V.VERIFIED),
    (
        {"max_cross_conflict_severity": 0.5, "context_risk": 1.0, "contradiction_score": 0.0},
        V.MISLEADING_CONTEXT,
    ),
    ({"context_risk": 0.0, "support_score": 0.0, "contradiction_score": 0.0}, V.UNVERIFIABLE),
]


@pytest.mark.parametrize(("overrides", "expected"), V1_CASES)
def test_ut_vr_03_binary_context_reproduces_v1(overrides: dict[str, Any], expected: Verdict) -> None:
    m = metrics(**overrides)
    assert _v1_effective_rule(m) == expected
    assert advisory_verdict(m).verdict == expected


def test_ut_vr_04_should_fast_path() -> None:
    assert should_fast_path(metrics(source_count=1)) is True
    assert should_fast_path(metrics(source_count=0, avg_credibility=0.0)) is True
    assert should_fast_path(metrics(avg_credibility=3.99)) is True
    assert should_fast_path(metrics(source_count=2, avg_credibility=4.0)) is False


def test_ut_vr_05_verified_floor() -> None:
    assert apply_verified_floor(V.VERIFIED, metrics(source_count=1, avg_credibility=8.0)) == (
        V.UNVERIFIABLE,
        "VERIFIED floor: source_count=1 avg_credibility=8.00 → UNVERIFIABLE",
    )
    v, note = apply_verified_floor(V.VERIFIED, metrics(source_count=3, avg_credibility=5.99))
    assert v == V.UNVERIFIABLE and note is not None and "avg_credibility=5.99" in note
    assert apply_verified_floor(V.VERIFIED, metrics(source_count=2, avg_credibility=6.0)) == (
        V.VERIFIED,
        None,
    )
    for verdict in (V.FALSE, V.DISPUTED, V.MISLEADING_CONTEXT, V.UNVERIFIABLE):
        assert apply_verified_floor(verdict, metrics(source_count=1, avg_credibility=2.0)) == (verdict, None)


@pytest.mark.parametrize(
    ("llm_conf", "overrides", "expected"),
    [
        (0.9, {"source_count": 3}, 0.9),
        (0.9, {"source_count": 5}, 0.9),
        (0.9, {"source_count": 2}, 0.6),
        (0.9, {"source_count": 1}, 0.3),
        (0.9, {"source_count": 0, "avg_credibility": 0.0}, 0.0),
        (0.9, {"source_count": 3, "any_domain_unknown": True}, 0.72),
        (0.95, {"source_count": 3, "intra_conflict_severity": 0.3}, 0.75),
        (0.95, {"source_count": 3, "intra_conflict_severity": 0.2}, 0.95),  # cap only when > 0.2
        (0.5, {"source_count": 3, "intra_conflict_severity": 0.9}, 0.5),  # cap does not raise
        (1.5, {"source_count": 3}, 1.0),  # clamp
        (-0.2, {"source_count": 3}, 0.0),
        (0.777, {"source_count": 3}, 0.78),  # round 2
    ],
)
def test_ut_vr_06_calibrated_confidence(llm_conf: float, overrides: dict[str, Any], expected: float) -> None:
    assert calibrated_confidence(llm_conf, metrics(**overrides)) == expected


def test_ut_vr_07_rule_string_and_conditions() -> None:
    adv = advisory_verdict(metrics(support_score=0.72, contradiction_score=0.0, avg_credibility=7.5))
    assert adv.verdict == V.VERIFIED
    assert adv.rule.startswith(
        "VERIFIED: support_score(0.72) >= 0.6 AND contradiction_score(0.00) < 0.2 AND "
    )
    assert "avg_credibility(7.50) >= 6.0" in adv.rule
    assert set(adv.conditions) == {
        "gate.source_count<2",
        "gate.avg_credibility<4.0",
        "disputed.intra>=0.5",
        "disputed.cross>=0.6",
        "misleading.true_premise_signal",  # AUDIT-AGT-F-02
        "misleading.core_contradiction<0.2",  # AUDIT-AGT-F-02
        "misleading.context_risk>=0.6",
        "misleading.contradiction<0.6",
        "false.contradiction>=0.6",
        "false.support<0.2",
        "false.avg_credibility>=5.0",
        "verified.support>=0.6",
        "verified.contradiction<0.2",
        "verified.intra<0.5",
        "verified.context_risk<0.3",
        "verified.avg_credibility>=6.0",
    }
    assert adv.conditions["verified.support>=0.6"] is True
    assert adv.conditions["false.support<0.2"] is False
    gate = advisory_verdict(metrics(source_count=1))
    assert gate.rule == "UNVERIFIABLE: source_count(1) < 2"
    disputed = advisory_verdict(metrics(max_cross_conflict_severity=0.7))
    assert disputed.rule == "DISPUTED: max_cross_conflict_severity(0.70) >= 0.6"
    assert advisory_verdict(metrics()).rule == "UNVERIFIABLE: no verdict rule threshold met"
    assert advisory_verdict(metrics(**MISLEADING_INPUT)).rule.startswith(
        "MISLEADING_CONTEXT: context_risk(0.60)"
    )
    assert len(adv.rule) <= 400


def test_ut_vr_08_basis_for_verdict() -> None:
    assert basis_for_verdict(V.VERIFIED) == VerdictBasis.EVIDENCE_SUPPORTS
    assert basis_for_verdict(V.FALSE) == VerdictBasis.EVIDENCE_REFUTES
    assert basis_for_verdict(V.DISPUTED) == VerdictBasis.EVIDENCE_SPLIT
    assert basis_for_verdict(V.MISLEADING_CONTEXT) == VerdictBasis.TRUE_BUT_INCOMPLETE
    assert basis_for_verdict(V.UNVERIFIABLE) == VerdictBasis.INSUFFICIENT_EVIDENCE


@pytest.mark.parametrize(
    ("overrides", "bad"),
    [
        ({"avg_credibility": 3.999}, "avg_credibility(4.00) < 4.0"),
        ({"context_risk": 1.0, "contradiction_score": 0.5999}, "contradiction_score(0.60) < 0.6"),
    ],
)
def test_audit_cor_l2_rule_text_never_contradicts_its_boolean(overrides: dict[str, Any], bad: str) -> None:
    # AUDIT-COR-L-2 — a value within rounding of its threshold is printed with enough digits
    adv = advisory_verdict(metrics(**overrides))
    assert bad not in adv.rule
    for key, ok in adv.conditions.items():
        assert isinstance(ok, bool), key
