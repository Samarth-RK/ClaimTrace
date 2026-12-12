"""Composite score and ScoredSource build (DESIGN §12.3) — v1:
C:/Claude/ClaimTrace/app/agents/evidence_ranking.py and app/utils/recency.py. Pure."""

from collections.abc import Sequence
from datetime import datetime

from claimtrace_agent.deterministic.recency import recency_score
from claimtrace_agent.models.common import ClaimType, Stance
from claimtrace_agent.models.domain import Claim, EvidenceAssessment, ScoredSource, SourceRecord

SUMMARY_CHARS = 500  # DESIGN §12.3 — v1 display summary length


def _clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


# DESIGN §12.3 — default cred*0.50 + rel*0.30 + rec*0.20; HISTORICAL cred*0.65 + rel*0.35;
# round(…, 2); clamp [0, 10]. v1: recency.compute_composite_score.
def composite_score(cred: float, rel: float, rec: float, claim_type: ClaimType) -> float:
    if claim_type == ClaimType.HISTORICAL:
        raw = cred * 0.65 + rel * 0.35
    else:
        raw = cred * 0.50 + rel * 0.30 + rec * 0.20
    return round(_clamp(raw, 0.0, 10.0), 2)


def _id_order(source_id: str) -> int:
    try:
        return int(source_id[1:])
    except ValueError:
        return 10**6


# DESIGN §12.3 — sort key: composite desc, credibility desc, then source_id order.
def scored_sort_key(s: ScoredSource) -> tuple[float, float, int]:
    return (-s.composite_score, -s.credibility_score, _id_order(s.source_id))


# DESIGN §12.3 — v1: evidence_ranking._assemble_ranked. Relevance clamped (v1: clamp, do not
# raise); role = stance; summary = (page_window or snippet)[:500]; unassessed → rel 0, NEUTRAL.
def build_scored_sources(
    claim: Claim,
    candidates: Sequence[SourceRecord],
    assessment: EvidenceAssessment,
    *,
    now: datetime,
) -> list[ScoredSource]:
    by_id = {a.source_id: a for a in assessment.assessments}
    out: list[ScoredSource] = []
    for rec in candidates:
        a = by_id.get(rec.source_id)
        rel = _clamp(float(a.relevance_score), 0.0, 10.0) if a is not None else 0.0
        stance = a.stance if a is not None else Stance.NEUTRAL
        core = a.core_stance if a is not None else Stance.NEUTRAL
        rec_score, estimated = recency_score(rec.published_at, claim.type, now=now)
        out.append(
            ScoredSource(
                source_id=rec.source_id,
                url=rec.url,
                title=rec.title,
                snippet=rec.snippet,
                domain=rec.domain,
                published_at=rec.published_at,
                retrieved_at=rec.retrieved_at,
                credibility_score=rec.credibility_score,
                relevance_score=rel,
                recency_score=rec_score,
                composite_score=composite_score(rec.credibility_score, rel, rec_score, claim.type),
                role=stance,
                core_stance=core,
                recency_estimated=estimated,
                summary=(rec.page_window or rec.snippet)[:SUMMARY_CHARS],
                domain_unknown=rec.domain_unknown,
                credibility_tier=rec.credibility_tier,
                evidence_quote=a.evidence_quote if a is not None else "",
                stance_rationale=a.rationale if a is not None else "",
            )
        )
    out.sort(key=scored_sort_key)
    return out
