# §9.1 — Domain credibility tier lookup table.
# Scores are midpoints of the spec's score ranges. O(1) lookup.
# §FR-17: domain credibility is deterministic — LLM cannot modify it.
from __future__ import annotations

import re
from urllib.parse import urlparse

# ---------------------------------------------------------------------------
# Tier definitions (score = midpoint of spec range)
# ---------------------------------------------------------------------------

# Tier 1: Government / official statistics / international bodies — 9.0–10.0 → 9.5
_TIER_1: dict[str, float] = {
    "bls.gov": 9.5,
    "census.gov": 9.5,
    "cdc.gov": 9.5,
    "nih.gov": 9.5,
    "fda.gov": 9.5,
    "epa.gov": 9.5,
    "sec.gov": 9.5,
    "federalreserve.gov": 9.5,
    "whitehouse.gov": 9.0,
    "congress.gov": 9.0,
    "state.gov": 9.0,
    "treasury.gov": 9.5,
    "hhs.gov": 9.5,
    "dod.gov": 9.0,
    "justice.gov": 9.0,
    "ons.gov.uk": 9.5,
    "gov.uk": 9.0,
    "nhs.uk": 9.0,
    "who.int": 9.5,
    "un.org": 9.0,
    "europa.eu": 9.0,
    "ecdc.europa.eu": 9.5,
    "eurostat.ec.europa.eu": 9.5,
    "oecd.org": 8.25,
    "imf.org": 8.25,
    "worldbank.org": 8.25,
    "wto.org": 8.25,
    "unicef.org": 8.25,
    "iaea.org": 8.25,
    "fao.org": 8.25,
}

# Tier 2: Peer-reviewed academic / major wire services / established press — 7.0–9.5 → varies
_TIER_2: dict[str, float] = {
    # Peer-reviewed (8.5–9.5 → 9.0)
    "pubmed.ncbi.nlm.nih.gov": 9.0,
    "nature.com": 9.0,
    "science.org": 9.0,
    "thelancet.com": 9.0,
    "jamanetwork.com": 9.0,
    "nejm.org": 9.0,
    "bmj.com": 9.0,
    "cell.com": 9.0,
    "pnas.org": 9.0,
    "sciencedirect.com": 8.5,
    "springer.com": 8.5,
    "wiley.com": 8.5,
    "oxfordjournals.org": 8.5,
    "oup.com": 8.5,
    "jstor.org": 8.5,
    "arxiv.org": 7.5,  # preprints, not peer-reviewed
    "ssrn.com": 7.0,  # preprints
    # Major wire services / established press (7.0–8.5 → 7.75)
    "reuters.com": 7.75,
    "apnews.com": 7.75,
    "bbc.com": 7.75,
    "bbc.co.uk": 7.75,
    "nytimes.com": 7.5,
    "washingtonpost.com": 7.5,
    "theguardian.com": 7.5,
    "ft.com": 7.75,
    "wsj.com": 7.5,
    "economist.com": 7.75,
    "bloomberg.com": 7.5,
    "npr.org": 7.5,
    "pbs.org": 7.5,
    "cbsnews.com": 7.0,
    "nbcnews.com": 7.0,
    "abcnews.go.com": 7.0,
    "abc.net.au": 7.5,
    "spiegel.de": 7.5,
    "lemonde.fr": 7.5,
    "time.com": 7.0,
    "theatlantic.com": 7.0,
    "newyorker.com": 7.0,
    "propublica.org": 7.5,
    "politico.com": 7.0,
    "axios.com": 7.0,
}

# Tier 3: Regional / specialist / trade press — 5.5–7.0 → 6.25
_TIER_3: dict[str, float] = {
    "statista.com": 6.0,
    "pewresearch.org": 7.0,
    "gallup.com": 7.0,
    "ipsos.com": 6.5,
    "morningconsult.com": 6.5,
    "healthline.com": 6.0,
    "webmd.com": 5.5,
    "medicalnewstoday.com": 5.5,
    "sciencenews.org": 6.5,
    "scientificamerican.com": 7.0,
    "newscientist.com": 6.5,
    "theconversation.com": 6.5,
    "vox.com": 6.0,
    "fivethirtyeight.com": 6.5,
    "investopedia.com": 5.5,
    "forbes.com": 6.0,
    "businessinsider.com": 5.5,
    "techcrunch.com": 5.5,
    "wired.com": 6.0,
    "arstechnica.com": 6.5,
    "theverge.com": 5.5,
}

# Tier 4: Wikipedia / secondary aggregators — 4.0–5.5 → 4.75
_TIER_4: dict[str, float] = {
    "wikipedia.org": 4.75,
    "britannica.com": 5.0,
    "encyclopedia.com": 4.5,
    "factcheck.org": 6.0,
    "snopes.com": 6.0,
    "politifact.com": 6.0,
    "fullfact.org": 6.0,
}

# Tier 5: Blogs / personal sites / Substack — 1.0–3.0 → 2.0
_TIER_5: dict[str, float] = {
    "medium.com": 2.0,
    "wordpress.com": 1.5,
    "blogspot.com": 1.5,
    "tumblr.com": 1.5,
}

# Tier 6: Social media / forums — 0.0–1.5 → 0.75
_TIER_6: dict[str, float] = {
    "twitter.com": 0.75,
    "x.com": 0.75,
    "facebook.com": 0.75,
    "instagram.com": 0.75,
    "tiktok.com": 0.75,
    "reddit.com": 0.75,
    "quora.com": 1.0,
    "stackexchange.com": 3.0,
    "stackoverflow.com": 3.0,
    "linkedin.com": 2.0,
    "youtube.com": 1.0,
    "pinterest.com": 0.75,
}

# Suffix patterns — checked against the full domain string
_SUFFIX_PATTERNS: list[tuple[str, float]] = [
    (".substack.com", 2.0),
    (".blogspot.com", 1.5),
    (".wordpress.com", 1.5),
    (".medium.com", 2.0),
    (".github.io", 2.0),
    (".netlify.app", 2.0),
]

# Merged lookup: lowest-tier wins if domain appears in multiple dicts
_DOMAIN_SCORES: dict[str, float] = {
    **_TIER_1,
    **_TIER_2,
    **_TIER_3,
    **_TIER_4,
    **_TIER_5,
    **_TIER_6,
}

# Known second-level domain labels under ccTLDs (for compound TLD detection)
_KNOWN_SLD = frozenset(
    {"co", "com", "org", "net", "gov", "edu", "ac", "sch", "plc", "me", "ltd", "nhs"}
)


def normalize_domain(url: str) -> str:
    """Strip scheme, www., and subdomains; return root domain.

    Handles compound TLDs like .co.uk, .com.au by detecting ccTLD + known SLD.
    Examples:
      https://www.reuters.com/article/1  →  reuters.com
      https://sub.bbc.co.uk/news         →  bbc.co.uk
    """
    try:
        parsed = urlparse(url)
        hostname = parsed.hostname or url
    except Exception:
        hostname = url

    # Remove port if present
    hostname = re.sub(r":\d+$", "", hostname)
    parts = hostname.split(".")

    if len(parts) < 2:
        return hostname

    last = parts[-1]
    if len(parts) >= 3 and len(last) == 2 and parts[-2] in _KNOWN_SLD:
        # Compound TLD: keep last 3 parts (e.g. bbc.co.uk)
        return ".".join(parts[-3:])

    # Standard: keep last 2 parts
    return ".".join(parts[-2:])


def get_domain_credibility(domain: str) -> tuple[float, bool]:
    """Return (credibility_score, domain_unknown) for a root domain.

    Unknown domains return (4.0, True) per §9.1 — the "flagged unknown" score.
    """
    # Exact match first
    score = _DOMAIN_SCORES.get(domain)
    if score is not None:
        return (score, False)

    # Suffix pattern match
    for suffix, suffix_score in _SUFFIX_PATTERNS:
        if domain.endswith(suffix):
            return (suffix_score, False)

    # Unknown domain
    return (4.0, True)
