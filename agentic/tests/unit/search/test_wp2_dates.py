"""WP2 — parse_published_date (DESIGN §11.1; UT-SRCH-04, L-34)."""

from datetime import UTC, datetime, timedelta, timezone

import pytest

from claimtrace_agent.search.base import parse_published_date

pytestmark = pytest.mark.unit

RETRIEVED = datetime(2026, 12, 11, 10, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("2024-03-05", datetime(2024, 3, 5, tzinfo=UTC)),
        ("2024-03-05T12:30:00Z", datetime(2024, 3, 5, 12, 30, tzinfo=UTC)),
        ("2024-03-05T12:30:00+02:00", datetime(2024, 3, 5, 10, 30, tzinfo=UTC)),
        ("2024-03-05T12:30:00", datetime(2024, 3, 5, 12, 30, tzinfo=UTC)),
        ("Tue, 05 Mar 2024 12:30:00 GMT", datetime(2024, 3, 5, 12, 30, tzinfo=UTC)),
        ("Tue, 05 Mar 2024 12:30:00 -0500", datetime(2024, 3, 5, 17, 30, tzinfo=UTC)),
        ("Mar 5, 2024", datetime(2024, 3, 5, tzinfo=UTC)),
        ("March 5, 2024", datetime(2024, 3, 5, tzinfo=UTC)),
        ("5 March 2024", datetime(2024, 3, 5, tzinfo=UTC)),
        ("March 5th, 2024", datetime(2024, 3, 5, tzinfo=UTC)),
        ("03/05/2024", datetime(2024, 3, 5, tzinfo=UTC)),
        ("March 2024", datetime(2024, 3, 1, tzinfo=UTC)),
        ("2019", datetime(2019, 1, 1, tzinfo=UTC)),
    ],
)
def test_ut_srch_04_absolute_formats(raw: str, expected: datetime) -> None:
    parsed = parse_published_date(raw, RETRIEVED)
    assert parsed == expected
    assert parsed is not None and parsed.tzinfo is not None and parsed.utcoffset() == timedelta(0)


@pytest.mark.parametrize(
    ("raw", "delta"),
    [
        ("3 days ago", timedelta(days=3)),
        ("1 day ago", timedelta(days=1)),
        ("1 month ago", timedelta(days=30.44)),
        ("2 months ago", timedelta(days=60.88)),
        ("an hour ago", timedelta(hours=1)),
        ("45 minutes ago", timedelta(minutes=45)),
        ("2 weeks ago", timedelta(days=14)),
        ("1 year ago", timedelta(days=365.25)),
        ("5 hrs ago", timedelta(hours=5)),
        ("3 Days Ago", timedelta(days=3)),
        ("yesterday", timedelta(days=1)),
        ("today", timedelta(0)),
    ],
)
def test_ut_srch_04_relative_to_retrieved_at(raw: str, delta: timedelta) -> None:
    parsed = parse_published_date(raw, RETRIEVED)
    assert parsed is not None
    assert abs((RETRIEVED - parsed) - delta) < timedelta(seconds=1)
    assert parsed.tzinfo is not None


def test_ut_srch_04_relative_with_non_utc_retrieved_at() -> None:
    local = RETRIEVED.astimezone(timezone(timedelta(hours=5)))
    parsed = parse_published_date("2 days ago", local)
    assert parsed == RETRIEVED - timedelta(days=2)
    assert parsed is not None and parsed.utcoffset() == timedelta(0)


@pytest.mark.parametrize("raw", [None, "", "   ", "garbage", "soon", "13/45/2024", "ago", "many days ago"])
def test_ut_srch_04_garbage_is_none(raw: str | None) -> None:
    assert parse_published_date(raw, RETRIEVED) is None
