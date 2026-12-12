"""Metrics (DESIGN §12.4, §9.1, §9.4) — v1: C:/Claude/ClaimTrace/app/agents/verdict_synthesizer.py
Step 1 (composite-weighted support/contradiction, L-12). Pure."""

from collections.abc import Sequence

from claimtrace_agent.models.common import Stance
from claimtrace_agent.models.domain import (
    Claim,
    ConflictPair,
    ContextAssessment,
    EvidenceMetrics,
    IntraConflictResult,
    ScoredSource,
)

INTRA_GATE_MIN_CREDIBILITY = 6.0  # DESIGN §12.4 — strict >, as in v1
UNGROUNDED_CONTEXT_CAP = 0.5  # DESIGN §9.4


def _clamp01(x: float) -> float:
    return max(0.0, min(1.0, x))


def _weighted_share(top: Sequence[ScoredSource], stances: Sequence[Stance], target: Stance) -> float:
    # DESIGN §12.4 — Σ composite(stance==target) / W if W > 0 else count/n if n else 0.0
    n = len(top)
    total = sum(s.composite_score for s in top)
    if total > 0:
        return sum(s.composite_score for s, st in zip(top, stances, strict=True) if st == target) / total
    count = sum(1 for st in stances if st == target)
    return count / n if n else 0.0


# DESIGN §9.4 — (risk, grounded). Not present → 0. Grounded → severity; else min(severity, 0.5).
def context_risk_from(context: ContextAssessment, eligible_ids: set[str]) -> tuple[float, bool]:
    if not context.present:
        return (0.0, False)
    grounded = any(sid in eligible_ids for sid in context.grounding_source_ids)
    risk = context.severity if grounded else min(context.severity, UNGROUNDED_CONTEXT_CAP)
    return (_clamp01(risk), grounded)


# DESIGN §9.4 — a copy of the context with `grounded` set by the orchestrator.
def with_grounding(context: ContextAssessment, eligible_ids: set[str]) -> ContextAssessment:
    _, grounded = context_risk_from(context, eligible_ids)
    return context.model_copy(update={"grounded": grounded})


# DESIGN §12.4 / D-3 — ≥2 top sources with credibility > 6.0 including ≥1 SUPPORTING and
# ≥1 CONTRADICTING stance on the LITERAL CORE. §0 AUDIT-AGT-F-02: keyed on core_stance, so sources
# that confirm the fact and reject only the implied conclusion (the MISLEADING_CONTEXT pattern)
# do not open the conflict audit. Without an implied conclusion core_stance == role (analyst rule
# 3), so plain claims keep v1's role-based gate exactly.
def intra_conflict_gate(top: Sequence[ScoredSource]) -> bool:
    eligible = [s for s in top if s.credibility_score > INTRA_GATE_MIN_CREDIBILITY]
    if len(eligible) < 2:
        return False
    cores = {s.core_stance for s in eligible}
    return Stance.SUPPORTING in cores and Stance.CONTRADICTING in cores


# DESIGN §12.4 — v1 `severity x mean_cred_pair / 10`, clamped and rounded to 2 dp.
def cross_conflict_severity(llm_severity: float, cred_a: float, cred_b: float) -> float:
    return round(_clamp01(_clamp01(llm_severity) * ((cred_a + cred_b) / 2.0) / 10.0), 2)


# DESIGN §12.4 — every EvidenceMetrics field. Scores are rounded to 3 dp as in v1.
# `context.grounded=True` (set by with_grounding over the assessed candidates) is honoured, so
# a gap grounded in an assessed source that missed the top-5 still counts (§9.4 "top or assessed").
def compute_metrics(
    claim: Claim,
    top: Sequence[ScoredSource],
    context: ContextAssessment,
    intra: IntraConflictResult,
    cross: Sequence[ConflictPair],
) -> EvidenceMetrics:
    n = len(top)
    roles = [s.role for s in top]
    cores = [s.core_stance for s in top]
    support_count = roles.count(Stance.SUPPORTING)
    contradict_count = roles.count(Stance.CONTRADICTING)
    neutral_count = roles.count(Stance.NEUTRAL)
    support = _weighted_share(top, roles, Stance.SUPPORTING)
    contradiction = _weighted_share(top, roles, Stance.CONTRADICTING)
    core_support = _weighted_share(top, cores, Stance.SUPPORTING)
    core_contradiction = _weighted_share(top, cores, Stance.CONTRADICTING)
    avg = sum(s.composite_score for s in top) / n if n else 0.0
    agreement = 1.0 if contradict_count == 0 else (0.3 if contradiction > 0.5 else 0.6)
    confidence = round((avg / 10.0) * agreement, 2)

    eligible = {s.source_id for s in top}
    if context.grounded:
        eligible |= set(context.grounding_source_ids)
    risk, _ = context_risk_from(context, eligible)

    intra_sev = intra.severity if intra.intra_conflict else 0.0
    involving = [p.severity for p in cross if claim.id in (p.claim_a_id, p.claim_b_id)]
    max_cross = max(involving) if involving else 0.0

    support_r = round(_clamp01(support), 3)
    contradiction_r = round(_clamp01(contradiction), 3)
    core_support_r = round(_clamp01(core_support), 3)
    return EvidenceMetrics(
        claim_id=claim.id,
        source_count=n,
        support_count=support_count,
        contradict_count=contradict_count,
        neutral_count=neutral_count,
        support_score=support_r,
        contradiction_score=contradiction_r,
        core_support_score=core_support_r,
        core_contradiction_score=round(_clamp01(core_contradiction), 3),
        context_risk=round(risk, 3),
        intra_conflict_severity=_clamp01(intra_sev),
        max_cross_conflict_severity=_clamp01(max_cross),
        avg_credibility=round(max(0.0, min(10.0, avg)), 3),
        agreement_factor=agreement,
        confidence=_clamp01(confidence),
        any_domain_unknown=any(s.domain_unknown for s in top),
        true_premise_signal=(
            claim.implied_conclusion is not None and core_support_r >= 0.5 and contradiction_r >= 0.3
        ),
    )
