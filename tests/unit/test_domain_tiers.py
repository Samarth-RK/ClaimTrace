# Spec ref: §9.1 Domain Credibility Tier Table — Phase 0 deterministic tests
from app.utils.domain_tiers import get_domain_credibility, normalize_domain


def test_bls_gov_score():
    score, unknown = get_domain_credibility("bls.gov")
    assert 9.0 <= score <= 10.0
    assert not unknown


def test_reddit_score():
    score, unknown = get_domain_credibility("reddit.com")
    assert score <= 1.5
    assert not unknown


def test_reuters_score():
    score, unknown = get_domain_credibility("reuters.com")
    assert 7.0 <= score <= 8.5


def test_unknown_domain():
    score, unknown = get_domain_credibility("obscuresite123.io")
    assert score == 4.0
    assert unknown


def test_normalize_domain():
    assert normalize_domain("https://www.reuters.com/article/1") == "reuters.com"
    assert normalize_domain("https://sub.bbc.co.uk/news") == "bbc.co.uk"
