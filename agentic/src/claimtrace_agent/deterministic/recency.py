"""Recency score (DESIGN §12.2) — v1: C:/Claude/ClaimTrace/app/utils/recency.py. Pure."""

from datetime import datetime

from claimtrace_agent.models.common import ClaimType

MISSING_DATE_SCORE = 6.0  # DESIGN §12.2 — v1 cap for a missing date (FR-18)
RECENCY_FLOOR = 1.0  # DESIGN §12.2 — v1 floor
DAYS_PER_MONTH = 30.44  # DESIGN §12.2 (CHANGED: v1 used 30-day months)

# DESIGN §12.2 table: claim type → ((≤months, score), …), else-score. First matching row wins.
_TABLE: dict[ClaimType, tuple[tuple[tuple[float, float], ...], float]] = {
    ClaimType.ECONOMIC: (((12, 10.0), (24, 7.0)), 4.0),
    ClaimType.POLITICAL: (((12, 10.0), (24, 7.0)), 4.0),
    ClaimType.SCIENTIFIC: (((60, 10.0), (84, 8.0)), 6.0),
    ClaimType.MEDICAL: (((24, 10.0), (48, 7.5)), 5.0),
    ClaimType.OTHER: (((18, 10.0),), 8.0),
}


# DESIGN §12.2 — months between published_at and `now`; future dates count as 0.
def age_months(published_at: datetime, now: datetime) -> float:
    days = (now - published_at).total_seconds() / 86400.0
    return max(days, 0.0) / DAYS_PER_MONTH


# DESIGN §12.2 — returns (score, estimated). `now` is injected (never datetime.now() here).
# v1: recency.get_recency_score / _apply_penalty.
def recency_score(
    published_at: datetime | None, claim_type: ClaimType, *, now: datetime
) -> tuple[float, bool]:
    if claim_type == ClaimType.HISTORICAL:
        return (10.0, False)
    if published_at is None:
        return (MISSING_DATE_SCORE, True)
    months = age_months(published_at, now)
    rows, fallback = _TABLE.get(claim_type, _TABLE[ClaimType.OTHER])
    score = fallback
    for limit, row_score in rows:
        if months <= limit:
            score = row_score
            break
    return (max(score, RECENCY_FLOOR), False)
