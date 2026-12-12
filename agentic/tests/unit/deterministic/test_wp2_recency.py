"""WP2 — recency (DESIGN §12.2; UT-REC-01..05)."""

from datetime import UTC, datetime, timedelta

import pytest

from claimtrace_agent.deterministic.recency import DAYS_PER_MONTH, recency_score
from claimtrace_agent.models.common import ClaimType

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 11, 10, 0, tzinfo=UTC)


def _months_ago(months: float) -> datetime:
    return NOW - timedelta(days=months * DAYS_PER_MONTH)


@pytest.mark.parametrize(
    ("claim_type", "months", "expected"),
    [
        (ClaimType.ECONOMIC, 0, 10.0),
        (ClaimType.ECONOMIC, 12, 10.0),
        (ClaimType.ECONOMIC, 12.1, 7.0),
        (ClaimType.ECONOMIC, 24, 7.0),
        (ClaimType.ECONOMIC, 24.1, 4.0),
        (ClaimType.POLITICAL, 12, 10.0),
        (ClaimType.POLITICAL, 13, 7.0),
        (ClaimType.POLITICAL, 30, 4.0),
    ],
)
def test_ut_rec_01_economic_political_boundaries(
    claim_type: ClaimType, months: float, expected: float
) -> None:
    assert recency_score(_months_ago(months), claim_type, now=NOW) == (expected, False)


@pytest.mark.parametrize(
    ("claim_type", "months", "expected"),
    [
        (ClaimType.SCIENTIFIC, 60, 10.0),
        (ClaimType.SCIENTIFIC, 60.1, 8.0),
        (ClaimType.SCIENTIFIC, 84, 8.0),
        (ClaimType.SCIENTIFIC, 84.1, 6.0),
        (ClaimType.MEDICAL, 24, 10.0),
        (ClaimType.MEDICAL, 24.1, 7.5),
        (ClaimType.MEDICAL, 48, 7.5),
        (ClaimType.MEDICAL, 48.1, 5.0),
        (ClaimType.OTHER, 18, 10.0),
        (ClaimType.OTHER, 18.1, 8.0),
        (ClaimType.OTHER, 400, 8.0),
    ],
)
def test_ut_rec_02_scientific_medical_other_boundaries(
    claim_type: ClaimType, months: float, expected: float
) -> None:
    assert recency_score(_months_ago(months), claim_type, now=NOW) == (expected, False)


def test_ut_rec_03_historical_always_ten() -> None:
    assert recency_score(_months_ago(1000), ClaimType.HISTORICAL, now=NOW) == (10.0, False)
    assert recency_score(None, ClaimType.HISTORICAL, now=NOW) == (10.0, False)


@pytest.mark.parametrize("claim_type", [ClaimType.ECONOMIC, ClaimType.MEDICAL, ClaimType.OTHER])
def test_ut_rec_04_missing_date_is_estimated_six(claim_type: ClaimType) -> None:
    assert recency_score(None, claim_type, now=NOW) == (6.0, True)


def test_ut_rec_05_future_date_and_floor() -> None:
    future = NOW + timedelta(days=400)
    assert recency_score(future, ClaimType.ECONOMIC, now=NOW) == (10.0, False)
    # every table value is ≥ the 1.0 floor; very old sources never drop below their else-row
    for claim_type in ClaimType:
        score, _ = recency_score(_months_ago(10_000), claim_type, now=NOW)
        assert score >= 1.0
    # non-UTC aware dates compare correctly
    tz_date = datetime(2026, 1, 1, tzinfo=UTC).astimezone()
    assert recency_score(tz_date, ClaimType.ECONOMIC, now=NOW)[0] == 10.0
