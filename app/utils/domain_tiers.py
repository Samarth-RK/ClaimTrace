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
    "nic.in": 9.0,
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

# Tier 4: Wikipedia / secondary aggregators — 5.0–6.5 (recalibrated §9.1).
# Wikipedia is a reliable general reference for established facts (raised 4.75→6.0
# so clean Wikipedia-backed claims can clear the VERIFIED avg_credibility ≥ 6.0 bar),
# but NOT authoritative — kept below government data, journals and wire services.
_TIER_4: dict[str, float] = {
    "wikipedia.org": 6.0,
    "britannica.com": 6.0,
    "encyclopedia.com": 5.0,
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

# ---------------------------------------------------------------------------
# Curated expansion informed by Wikipedia's Perennial Sources (WP:RSP) reliability
# bands. WP:RSP is keyed by publication name, so these domain mappings are curated
# by hand (not auto-ingested) for accuracy. Bands: generally-reliable ≈ 6.5–7.75,
# marginal / no-consensus ≈ 4.5–5.5, generally-unreliable ≈ 2.0–3.0, deprecated ≤ 1.5
# (auto-dropped by the credibility_score >= 3.0 filter in evidence_ranking.py).
# ---------------------------------------------------------------------------
_WPRSP_EXTRA: dict[str, float] = {
    # Generally reliable — international / national press
    "afp.com": 7.75,
    "aljazeera.com": 7.0,
    "dw.com": 7.5,
    "france24.com": 7.0,
    "cbc.ca": 7.5,
    "theglobeandmail.com": 7.5,
    "nationalpost.com": 7.0,
    "irishtimes.com": 7.0,
    "independent.co.uk": 6.5,
    "thetimes.co.uk": 7.0,
    "telegraph.co.uk": 6.5,
    "latimes.com": 7.5,
    "usatoday.com": 6.5,
    "bostonglobe.com": 7.5,
    "csmonitor.com": 7.5,
    "thehill.com": 6.5,
    "smithsonianmag.com": 7.0,
    "nationalgeographic.com": 7.5,
    "nationalgeographic.org": 7.5,
    "cnn.com": 6.5,
    "thehindu.com": 7.0,
    "indianexpress.com": 6.5,
    "scroll.in": 6.0,
    "haaretz.com": 7.0,
    "buzzfeednews.com": 6.5,
    "huffpost.com": 5.5,
    "motherjones.com": 6.0,
    "theintercept.com": 6.0,
    # Generally reliable — academic / reference / data
    "doi.org": 7.5,
    "semanticscholar.org": 7.0,
    "ourworldindata.org": 7.0,
    "plos.org": 8.5,
    "frontiersin.org": 7.5,
    "tandfonline.com": 8.0,
    "researchgate.net": 5.0,  # mixed: hosts preprints + final PDFs
    # Popular educational / encyclopedic — commonly returned by search
    "history.com": 5.5,
    "historyextra.com": 6.0,       # BBC History Magazine
    "historyhit.com": 5.5,
    "thoughtco.com": 5.5,          # About.com successor, education-focused
    "mentalfloss.com": 5.5,
    "livescience.com": 6.0,
    "space.com": 6.0,
    "earthsky.org": 6.0,
    "worldhistory.org": 6.5,       # World History Encyclopedia (peer-reviewed)
    "khanacademy.org": 6.5,
    "ted.com": 6.0,
    "howstuffworks.com": 5.5,
    "biography.com": 5.0,
    "infoplease.com": 5.5,
    "merriam-webster.com": 7.0,    # authoritative dictionary / reference
    "etymonline.com": 6.5,
    # Health / medical — commonly returned by health queries
    "mayoclinic.org": 7.5,
    "clevelandclinic.org": 7.0,
    "hopkinsmedicine.org": 7.5,
    "medlineplus.gov": 9.0,        # NLM / NIH consumer health
    "drugs.com": 5.5,
    # Business / economics — commonly returned by financial queries
    "cnbc.com": 6.5,
    "marketwatch.com": 6.5,
    "fortune.com": 6.5,
    "barrons.com": 7.0,
    "tradingeconomics.com": 6.0,
    "macrotrends.net": 5.5,
    # Tech / science — commonly returned by tech queries
    "techradar.com": 5.5,
    "zdnet.com": 5.5,
    "cnet.com": 5.5,
    "engadget.com": 5.5,
    "arstechnica.com": 6.5,
    "technologyreview.com": 7.0,   # MIT Technology Review
    # Official / cultural institutions — frequently cited for history/culture queries
    "toureiffel.paris": 7.5,       # Official Eiffel Tower site
    "louvre.fr": 7.0,
    "musee-orsay.fr": 7.0,
    "metmuseum.org": 7.5,
    "britishmuseum.org": 7.5,
    "si.edu": 8.0,                  # Smithsonian Institution
    "loc.gov": 9.0,                 # Library of Congress
    "archives.gov": 9.0,            # US National Archives
    "historicengland.org.uk": 7.5,
    "english-heritage.org.uk": 7.5,
    "nationaltrust.org.uk": 7.0,
    "theoi.com": 6.5,               # classical reference
    "stanford.edu": 8.5,
    "mit.edu": 8.5,
    "harvard.edu": 8.5,
    "ox.ac.uk": 8.5,
    "cam.ac.uk": 8.5,
    # Travel — appears for geographic / place queries
    "lonelyplanet.com": 5.5,
    "frommers.com": 5.0,
    "timeout.com": 5.0,
    "atlasobscura.com": 5.5,
    "architecturaldigest.com": 5.5,
    # Marginal / no consensus
    "foxnews.com": 4.5,
    "nypost.com": 4.5,
    "newsweek.com": 4.5,
    "vice.com": 5.0,
    "thedailybeast.com": 5.5,
    "salon.com": 4.5,
    "reason.com": 5.5,
    "nationalreview.com": 5.5,
    "indiatimes.com": 5.0,
    "timesofindia.com": 5.0,
    "ndtv.com": 5.5,
    "buzzfeed.com": 3.5,
    "ibtimes.com": 3.5,
    "mirror.co.uk": 4.0,
    # Generally unreliable
    "express.co.uk": 2.5,
    "dailystar.co.uk": 2.0,
    "theblaze.com": 3.0,
    "dailykos.com": 3.0,
    # Deprecated (WP:RSP) — dropped by the < 3.0 filter
    "dailymail.co.uk": 1.5,
    "rt.com": 1.5,
    "breitbart.com": 1.5,
    "infowars.com": 1.0,
    "thesun.co.uk": 1.5,
    "sputniknews.com": 1.5,
    "theepochtimes.com": 1.5,
    "thegatewaypundit.com": 1.0,
    "zerohedge.com": 1.5,
    "naturalnews.com": 1.0,
    "mercola.com": 1.5,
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

# Merged lookup. _WPRSP_EXTRA is spread FIRST so any explicit Tier 1–6 entry wins
# on conflict; the named tiers then layer on (later spreads override earlier ones).
_DOMAIN_SCORES: dict[str, float] = {
    **_WPRSP_EXTRA,
    **_TIER_1,
    **_TIER_2,
    **_TIER_3,
    **_TIER_4,
    **_TIER_5,
    **_TIER_6,
}

# §9.1.1 — Structural TLD heuristic for domains not in the table or suffix list.
# Exploits registration-restricted TLDs (cannot be obtained without institutional
# verification), so an unrecognised one is far more trustworthy than a generic .com.
# normalize_domain keeps the institutional label (e.g. dept.gov.uk, iit.ac.in), so
# ccTLD forms need an INFIX check (".gov.", ".ac.") while plain TLDs use a suffix.
# Each rule: (match_kind, patterns, score); first matching rule wins, in order.
_TLD_HEURISTIC: list[tuple[str, tuple[str, ...], float]] = [
    # Government / military — restricted registration worldwide
    ("ends", (".gov", ".mil", ".govt.nz"), 8.5),
    ("contains", (".gov.", ".mil.", ".gob.", ".gouv."), 8.5),
    # International treaty bodies
    ("ends", (".int",), 8.0),
    # Accredited academic — restricted registration
    ("ends", (".edu",), 7.5),
    ("contains", (".edu.", ".ac."), 7.5),
]

# Known second-level domain labels under ccTLDs (for compound TLD detection).
# Includes institutional gov SLD labels (govt/gob/gouv) so normalize_domain keeps
# them, letting the §9.1.1 TLD heuristic's ".gob."/".gouv."/".govt." infixes fire.
_KNOWN_SLD = frozenset(
    {
        "co",
        "com",
        "org",
        "net",
        "gov",
        "edu",
        "ac",
        "sch",
        "plc",
        "me",
        "ltd",
        "nhs",
        "govt",
        "gob",
        "gouv",
    }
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
    """Return (credibility_score, domain_unknown) for a root domain (§9.1, §9.1.1).

    Four-step deterministic resolver, all before any LLM call (FR-17):
      1. Exact-domain lookup (curated table + WP:RSP-informed expansion).
      2. Suffix-pattern lookup (blogs / Substack / etc.).
      3. Structural TLD heuristic (.gov/.edu/.mil/.int — restricted registration).
      4. Generic unknown default (4.0, flagged domain_unknown=True).
    Steps 1–3 set domain_unknown=False (the domain WAS classified); only step 4 flags.
    """
    # 1. Exact match
    score = _DOMAIN_SCORES.get(domain)
    if score is not None:
        return (score, False)

    # 2. Suffix pattern match (blogs / personal hosting)
    for suffix, suffix_score in _SUFFIX_PATTERNS:
        if domain.endswith(suffix):
            return (suffix_score, False)

    # 3. Structural TLD heuristic (institutional, restricted-registration TLDs)
    for kind, patterns, heuristic_score in _TLD_HEURISTIC:
        if kind == "ends" and domain.endswith(patterns):
            return (heuristic_score, False)
        if kind == "contains" and any(p in domain for p in patterns):
            return (heuristic_score, False)

    # 4. Generic unknown domain — 4.5 rather than 4.0 so a legitimate but
    # uncatalogued site with moderate relevance (composite ≈ 4.4) can clear
    # the UNVERIFIABLE threshold (avg composite < 4.0).  Still below any
    # curated tier so known-bad sites that are explicitly listed win.
    return (4.5, True)
