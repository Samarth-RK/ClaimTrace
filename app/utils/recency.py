# §9.2 — Claim-type-aware recency penalty system.
# §FR-18: recency is fully deterministic — no LLM involved.
from __future__ import annotations

from datetime import datetime

from app.models import ClaimType


def _age_months(published_at: datetime, retrieved_at: datetime) -> float:
    """Return approximate age in months between published_at and retrieved_at."""
    delta = retrieved_at - published_at
    return delta.total_seconds() / (30.0 * 24 * 3600)


def get_recency_score(
    published_at: datetime | None,
    retrieved_at: datetime,
    claim_type: ClaimType,
) -> tuple[float, bool]:
    """Compute recency_score for a source given claim type.

    Returns (recency_score, recency_estimated).
    recency_estimated=True when published_at is absent; score capped at 6.0.

    HISTORICAL always returns 10.0 (weight is 0 anyway — §9.2).
    All scores have a floor of 1.0 per §9.2.
    """
    if claim_type == ClaimType.HISTORICAL:
        estimated = published_at is None
        return (10.0, estimated)

    if published_at is None:
        # Use retrieved_at as age basis; cap at 6.0 (FR-18)
        base = _apply_penalty(0.0, claim_type)  # age = 0 → no penalty → 10.0
        capped = min(base, 6.0)
        return (capped, True)

    age = _age_months(published_at, retrieved_at)
    score = _apply_penalty(age, claim_type)
    return (score, False)


def _apply_penalty(age_months: float, claim_type: ClaimType) -> float:
    """Apply the spec §9.2 tiered penalty table and return score (floor 1.0)."""
    if claim_type in (ClaimType.ECONOMIC, ClaimType.POLITICAL):
        if age_months <= 12:
            raw = 10.0
        elif age_months <= 24:
            raw = 10.0 * 0.70  # −30%
        else:
            raw = 10.0 * 0.40  # −60%

    elif claim_type == ClaimType.SCIENTIFIC:
        if age_months <= 60:
            raw = 10.0
        elif age_months <= 84:
            raw = 10.0 * 0.80  # −20%
        else:
            raw = 10.0 * 0.60  # −40%

    elif claim_type == ClaimType.MEDICAL:
        if age_months <= 24:
            raw = 10.0
        elif age_months <= 48:
            raw = 10.0 * 0.75  # −25%
        else:
            raw = 10.0 * 0.50  # −50%

    else:  # OTHER (and any unhandled types)
        if age_months <= 18:
            raw = 10.0
        else:
            raw = 10.0 * 0.80  # −20%

    return max(raw, 1.0)


def get_weight_vector(claim_type: ClaimType) -> tuple[float, float, float]:
    """Return (w_cred, w_rel, w_rec) weight vector per §9.2 table."""
    if claim_type == ClaimType.HISTORICAL:
        return (0.65, 0.35, 0.00)
    return (0.50, 0.30, 0.20)


def compute_composite_score(
    credibility: float,
    relevance: float,
    recency: float,
    claim_type: ClaimType,
) -> float:
    """§9.2 — composite = cred·w_cred + rel·w_rel + rec·w_rec."""
    w_cred, w_rel, w_rec = get_weight_vector(claim_type)
    return credibility * w_cred + relevance * w_rel + recency * w_rec
