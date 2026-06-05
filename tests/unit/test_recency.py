# Spec ref: §9.2 Recency Penalty System — Phase 0 deterministic tests
from datetime import datetime, timedelta, timezone
from app.models import ClaimType
from app.utils.recency import (
    get_recency_score,
    get_weight_vector,
    compute_composite_score,
)

now = datetime.now(timezone.utc)


def test_historical_always_10():
    old_date = now - timedelta(days=365 * 10)
    score, estimated = get_recency_score(old_date, now, ClaimType.HISTORICAL)
    assert score == 10.0
    assert not estimated


def test_economic_12_to_24_months():
    date_18mo = now - timedelta(days=18 * 30)
    score, _ = get_recency_score(date_18mo, now, ClaimType.ECONOMIC)
    assert abs(score - 7.0) < 0.5  # ~30% penalty from 10.0


def test_economic_over_24_months():
    date_30mo = now - timedelta(days=30 * 30)
    score, _ = get_recency_score(date_30mo, now, ClaimType.ECONOMIC)
    assert abs(score - 4.0) < 0.5  # ~60% penalty


def test_scientific_48_months_no_penalty():
    date_48mo = now - timedelta(days=48 * 30)
    score, _ = get_recency_score(date_48mo, now, ClaimType.SCIENTIFIC)
    assert score == 10.0  # within 5-year window


def test_estimated_capped_at_6():
    # No published_at → retrieved_at used → cap 6.0
    score, estimated = get_recency_score(None, now, ClaimType.ECONOMIC)
    assert score <= 6.0
    assert estimated


def test_weight_vector_historical():
    w = get_weight_vector(ClaimType.HISTORICAL)
    assert w == (0.65, 0.35, 0.00)


def test_weight_vector_default():
    w = get_weight_vector(ClaimType.ECONOMIC)
    assert w == (0.50, 0.30, 0.20)


def test_composite_score_formula():
    score = compute_composite_score(8.0, 7.0, 9.0, ClaimType.ECONOMIC)
    expected = 8.0 * 0.5 + 7.0 * 0.3 + 9.0 * 0.2
    assert abs(score - expected) < 0.01
