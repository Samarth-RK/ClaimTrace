"""WP2 — domain credibility (DESIGN §12.1; UT-DOM-01..04, DOMAIN_TABLE port check)."""

import pytest

from claimtrace_agent.deterministic.domains import (
    CREDIBILITY_EXCLUDE_BELOW,
    DOMAIN_TABLE,
    get_domain_credibility,
    normalize_host,
    registrable_domain,
)

pytestmark = pytest.mark.unit

# Transcribed from v1 C:/Claude/ClaimTrace/app/utils/domain_tiers.py (_DOMAIN_SCORES after merge).
V1_ENTRY_COUNT = 235
V1_SPOT_VALUES = {
    "bls.gov": 9.5,
    "whitehouse.gov": 9.0,
    "ons.gov.uk": 9.5,
    "oecd.org": 8.25,
    "pubmed.ncbi.nlm.nih.gov": 9.0,
    "arxiv.org": 7.5,
    "ssrn.com": 7.0,
    "reuters.com": 7.75,
    "nytimes.com": 7.5,
    "abcnews.go.com": 7.0,
    "pewresearch.org": 7.0,
    "webmd.com": 5.5,
    "wikipedia.org": 6.0,
    "britannica.com": 6.0,
    "encyclopedia.com": 5.0,
    "medium.com": 2.0,
    "stackoverflow.com": 3.0,
    "foxnews.com": 4.5,
    "dailymail.co.uk": 1.5,
    "infowars.com": 1.0,
    "medlineplus.gov": 9.0,
    "arstechnica.com": 6.5,
}


def test_port_domain_table_matches_v1() -> None:
    assert len(DOMAIN_TABLE) == V1_ENTRY_COUNT
    for domain, score in V1_SPOT_VALUES.items():
        assert DOMAIN_TABLE[domain][0] == score, domain
    assert all(isinstance(t, str) and t for _, t in DOMAIN_TABLE.values())
    deprecated = [d for d, (s, _) in DOMAIN_TABLE.items() if s < CREDIBILITY_EXCLUDE_BELOW]
    assert "breitbart.com" in deprecated and "rt.com" in deprecated


def test_ut_dom_01_exact_table_hits() -> None:
    cdc = get_domain_credibility("cdc.gov")
    assert (cdc.score, cdc.tier, cdc.domain_unknown, cdc.matched) == (9.5, "tier1_official", False, "cdc.gov")
    ap = get_domain_credibility("apnews.com")
    assert (ap.score, ap.tier) == (7.75, "tier2_press")
    wiki = get_domain_credibility("en.wikipedia.org")
    assert (wiki.score, wiki.tier, wiki.matched) == (6.0, "tier4_reference", "wikipedia.org")
    assert get_domain_credibility("https://www.reuters.com/world/x?y=1").score == 7.75


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("https://www.cdc.gov/flu/index.html", "cdc.gov"),
        ("http://m.bbc.co.uk/news", "bbc.co.uk"),
        ("https://amp.theguardian.com/a", "theguardian.com"),
        ("https://www.m.example.com", "example.com"),
        ("https://user:secret@Example.COM:8443/path", "example.com"),
        ("EXAMPLE.org.", "example.org"),
        ("bücher.de", "xn--bcher-kva.de"),
        ("https://[2001:db8::1]:443/x", "2001:db8::1"),
        ("www", "www"),
    ],
)
def test_ut_dom_02_normalize_host(raw: str, expected: str) -> None:
    assert normalize_host(raw) == expected


def test_ut_dom_03_resolution_steps() -> None:
    # 1. suffix walk: subdomain table entries match before their parents (L-31)
    pubmed = get_domain_credibility("https://pubmed.ncbi.nlm.nih.gov/12345/")
    assert (pubmed.score, pubmed.matched) == (9.0, "pubmed.ncbi.nlm.nih.gov")
    assert get_domain_credibility("www.nih.gov").score == 9.5
    ecdc = get_domain_credibility("https://www.ecdc.europa.eu/en")
    assert (ecdc.score, ecdc.matched) == (9.5, "ecdc.europa.eu")
    assert get_domain_credibility("news.europa.eu").matched == "europa.eu"
    assert get_domain_credibility("service.nhs.uk").matched == "nhs.uk"
    # 2. pattern rules
    sub = get_domain_credibility("someone.substack.com")
    assert (sub.score, sub.domain_unknown, sub.matched) == (2.0, False, "pattern:.substack.com")
    assert get_domain_credibility("me.github.io").score == 2.0
    # 3. TLD heuristic
    gov = get_domain_credibility("https://www.nasa.gov/missions")
    assert (gov.score, gov.tier, gov.domain_unknown) == (8.5, "tier1_official", False)
    assert get_domain_credibility("army.mil").score == 8.5
    assert get_domain_credibility("data.gov.in").score == 8.5
    assert get_domain_credibility("x.gouv.fr").score == 8.5
    assert get_domain_credibility("icrc.int").score == 8.0
    ac = get_domain_credibility("www.ucl.ac.uk")
    assert (ac.score, ac.tier) == (7.5, "tier2_academic")
    assert get_domain_credibility("www.berkeley.edu").score == 7.5
    # 4. unknown
    unknown = get_domain_credibility("some-random-site.net")
    assert (unknown.score, unknown.tier, unknown.domain_unknown) == (4.5, "unknown", True)


def test_ut_dom_03_subdomain_spoofing_does_not_inherit_credibility() -> None:
    assert get_domain_credibility("cdc.gov.evil.example.com").domain_unknown is True
    assert get_domain_credibility("www.gov.example.com").domain_unknown is True
    assert get_domain_credibility("ac.evil.com").domain_unknown is True


@pytest.mark.parametrize(
    ("host", "expected"),
    [
        ("news.bbc.co.uk", "bbc.co.uk"),
        ("www.abc.net.au", "abc.net.au"),
        ("shop.example.com.au", "example.com.au"),
        ("a.b.example.com", "example.com"),
        ("example.com", "example.com"),
        ("localhost", "localhost"),
        ("x.example.de", "example.de"),
    ],
)
def test_ut_dom_04_registrable_domain(host: str, expected: str) -> None:
    assert registrable_domain(host) == expected
