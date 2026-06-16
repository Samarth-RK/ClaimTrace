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
    assert (
        score == 4.5
    )  # raised from 4.0 so moderate-relevance unknown sources clear UNVERIFIABLE
    assert unknown


def test_normalize_domain():
    assert normalize_domain("https://www.reuters.com/article/1") == "reuters.com"
    assert normalize_domain("https://sub.bbc.co.uk/news") == "bbc.co.uk"


# --- §9.1.1 layered resolver: structural TLD heuristic for unknown domains ---


def test_unknown_government_tld_scores_high():
    # Restricted-registration gov TLDs — not in the table, resolved by heuristic.
    for dom in ("ed.gov", "data.gov.in", "www.gov.uk"):
        score, unknown = get_domain_credibility(dom)
        assert score >= 8.0, dom
        assert not unknown, dom


def test_unknown_academic_tld_scores_high():
    for dom in ("mit.edu", "iit.ac.in", "ox.ac.uk", "unsw.edu.au"):
        score, unknown = get_domain_credibility(dom)
        assert score >= 7.0, dom
        assert not unknown, dom


def test_int_tld_scores_high():
    score, unknown = get_domain_credibility("someorg.int")
    assert score >= 7.5
    assert not unknown


def test_generic_unknown_still_flagged_4():
    # Genuine long-tail commercial domains stay at the flagged 4.5 default.
    for dom in ("getyourguide.com", "study.com", "randomblog.io"):
        score, unknown = get_domain_credibility(dom)
        assert score == 4.5, dom
        assert unknown, dom


def test_heuristic_no_false_positive():
    # ".in" that is not a gov/academic ccTLD must NOT trip the heuristic.
    score, unknown = get_domain_credibility("panic.in")
    assert score == 4.5
    assert unknown


# --- §9.1 Layer 3: recalibrated encyclopedic anchors ---


def test_wikipedia_recalibrated():
    score, unknown = get_domain_credibility("wikipedia.org")
    assert score >= 6.0
    assert not unknown


def test_britannica_recalibrated():
    score, _ = get_domain_credibility("britannica.com")
    assert score >= 6.0


# --- Layer 2: WP:RSP-informed curated expansion ---


def test_wprsp_deprecated_sources_below_filter():
    # Deprecated/unreliable outlets must fall below the 3.0 ranking filter.
    for dom in ("dailymail.co.uk", "rt.com", "infowars.com", "breitbart.com"):
        score, _ = get_domain_credibility(dom)
        assert score < 3.0, dom


def test_wprsp_reliable_source_classified():
    score, unknown = get_domain_credibility("thehindu.com")
    assert score >= 6.0
    assert not unknown
