"""Domain credibility (DESIGN §12.1) — v1: C:/Claude/ClaimTrace/app/utils/domain_tiers.py.

Pure: no I/O. The table is ported verbatim from v1 (`_TIER_1.._TIER_6` + `_WPRSP_EXTRA`, same
merge order: `_WPRSP_EXTRA` first, the named tiers override). Each entry carries a tier label
derived from the v1 dict (and v1 section comment) it came from.

CHANGED vs v1 (L-31): the resolver walks the full host from most to least specific suffix, so
subdomain entries such as `pubmed.ncbi.nlm.nih.gov` and `ecdc.europa.eu` can match.
"""

import re

from pydantic import BaseModel

CREDIBILITY_EXCLUDE_BELOW = 3.0  # DESIGN §12.1 / §12.6 — v1 FR-19 filter
UNKNOWN_SCORE = 4.5  # DESIGN §12.1 step 4 — v1 unknown default
UNKNOWN_TIER = "unknown"

# fmt: off
_WPRSP_EXTRA: dict[str, tuple[float, str]] = {
    "afp.com": (7.75, "wprsp_reliable"),
    "aljazeera.com": (7.0, "wprsp_reliable"),
    "dw.com": (7.5, "wprsp_reliable"),
    "france24.com": (7.0, "wprsp_reliable"),
    "cbc.ca": (7.5, "wprsp_reliable"),
    "theglobeandmail.com": (7.5, "wprsp_reliable"),
    "nationalpost.com": (7.0, "wprsp_reliable"),
    "irishtimes.com": (7.0, "wprsp_reliable"),
    "independent.co.uk": (6.5, "wprsp_reliable"),
    "thetimes.co.uk": (7.0, "wprsp_reliable"),
    "telegraph.co.uk": (6.5, "wprsp_reliable"),
    "latimes.com": (7.5, "wprsp_reliable"),
    "usatoday.com": (6.5, "wprsp_reliable"),
    "bostonglobe.com": (7.5, "wprsp_reliable"),
    "csmonitor.com": (7.5, "wprsp_reliable"),
    "thehill.com": (6.5, "wprsp_reliable"),
    "smithsonianmag.com": (7.0, "wprsp_reliable"),
    "nationalgeographic.com": (7.5, "wprsp_reliable"),
    "nationalgeographic.org": (7.5, "wprsp_reliable"),
    "cnn.com": (6.5, "wprsp_reliable"),
    "thehindu.com": (7.0, "wprsp_reliable"),
    "indianexpress.com": (6.5, "wprsp_reliable"),
    "scroll.in": (6.0, "wprsp_reliable"),
    "haaretz.com": (7.0, "wprsp_reliable"),
    "buzzfeednews.com": (6.5, "wprsp_reliable"),
    "huffpost.com": (5.5, "wprsp_reliable"),
    "motherjones.com": (6.0, "wprsp_reliable"),
    "theintercept.com": (6.0, "wprsp_reliable"),
    "doi.org": (7.5, "wprsp_reliable"),
    "semanticscholar.org": (7.0, "wprsp_reliable"),
    "ourworldindata.org": (7.0, "wprsp_reliable"),
    "plos.org": (8.5, "wprsp_reliable"),
    "frontiersin.org": (7.5, "wprsp_reliable"),
    "tandfonline.com": (8.0, "wprsp_reliable"),
    "researchgate.net": (5.0, "wprsp_reliable"),
    "history.com": (5.5, "wprsp_reliable"),
    "historyextra.com": (6.0, "wprsp_reliable"),
    "historyhit.com": (5.5, "wprsp_reliable"),
    "thoughtco.com": (5.5, "wprsp_reliable"),
    "mentalfloss.com": (5.5, "wprsp_reliable"),
    "livescience.com": (6.0, "wprsp_reliable"),
    "space.com": (6.0, "wprsp_reliable"),
    "earthsky.org": (6.0, "wprsp_reliable"),
    "worldhistory.org": (6.5, "wprsp_reliable"),
    "khanacademy.org": (6.5, "wprsp_reliable"),
    "ted.com": (6.0, "wprsp_reliable"),
    "howstuffworks.com": (5.5, "wprsp_reliable"),
    "biography.com": (5.0, "wprsp_reliable"),
    "infoplease.com": (5.5, "wprsp_reliable"),
    "merriam-webster.com": (7.0, "wprsp_reliable"),
    "etymonline.com": (6.5, "wprsp_reliable"),
    "mayoclinic.org": (7.5, "wprsp_reliable"),
    "clevelandclinic.org": (7.0, "wprsp_reliable"),
    "hopkinsmedicine.org": (7.5, "wprsp_reliable"),
    "medlineplus.gov": (9.0, "wprsp_reliable"),
    "drugs.com": (5.5, "wprsp_reliable"),
    "cnbc.com": (6.5, "wprsp_reliable"),
    "marketwatch.com": (6.5, "wprsp_reliable"),
    "fortune.com": (6.5, "wprsp_reliable"),
    "barrons.com": (7.0, "wprsp_reliable"),
    "tradingeconomics.com": (6.0, "wprsp_reliable"),
    "macrotrends.net": (5.5, "wprsp_reliable"),
    "techradar.com": (5.5, "wprsp_reliable"),
    "zdnet.com": (5.5, "wprsp_reliable"),
    "cnet.com": (5.5, "wprsp_reliable"),
    "engadget.com": (5.5, "wprsp_reliable"),
    "arstechnica.com": (6.5, "wprsp_reliable"),
    "technologyreview.com": (7.0, "wprsp_reliable"),
    "toureiffel.paris": (7.5, "wprsp_reliable"),
    "louvre.fr": (7.0, "wprsp_reliable"),
    "musee-orsay.fr": (7.0, "wprsp_reliable"),
    "metmuseum.org": (7.5, "wprsp_reliable"),
    "britishmuseum.org": (7.5, "wprsp_reliable"),
    "si.edu": (8.0, "wprsp_reliable"),
    "loc.gov": (9.0, "wprsp_reliable"),
    "archives.gov": (9.0, "wprsp_reliable"),
    "historicengland.org.uk": (7.5, "wprsp_reliable"),
    "english-heritage.org.uk": (7.5, "wprsp_reliable"),
    "nationaltrust.org.uk": (7.0, "wprsp_reliable"),
    "theoi.com": (6.5, "wprsp_reliable"),
    "stanford.edu": (8.5, "wprsp_reliable"),
    "mit.edu": (8.5, "wprsp_reliable"),
    "harvard.edu": (8.5, "wprsp_reliable"),
    "ox.ac.uk": (8.5, "wprsp_reliable"),
    "cam.ac.uk": (8.5, "wprsp_reliable"),
    "lonelyplanet.com": (5.5, "wprsp_reliable"),
    "frommers.com": (5.0, "wprsp_reliable"),
    "timeout.com": (5.0, "wprsp_reliable"),
    "atlasobscura.com": (5.5, "wprsp_reliable"),
    "architecturaldigest.com": (5.5, "wprsp_reliable"),
    "foxnews.com": (4.5, "wprsp_marginal"),
    "nypost.com": (4.5, "wprsp_marginal"),
    "newsweek.com": (4.5, "wprsp_marginal"),
    "vice.com": (5.0, "wprsp_marginal"),
    "thedailybeast.com": (5.5, "wprsp_marginal"),
    "salon.com": (4.5, "wprsp_marginal"),
    "reason.com": (5.5, "wprsp_marginal"),
    "nationalreview.com": (5.5, "wprsp_marginal"),
    "indiatimes.com": (5.0, "wprsp_marginal"),
    "timesofindia.com": (5.0, "wprsp_marginal"),
    "ndtv.com": (5.5, "wprsp_marginal"),
    "buzzfeed.com": (3.5, "wprsp_marginal"),
    "ibtimes.com": (3.5, "wprsp_marginal"),
    "mirror.co.uk": (4.0, "wprsp_marginal"),
    "express.co.uk": (2.5, "wprsp_unreliable"),
    "dailystar.co.uk": (2.0, "wprsp_unreliable"),
    "theblaze.com": (3.0, "wprsp_unreliable"),
    "dailykos.com": (3.0, "wprsp_unreliable"),
    "dailymail.co.uk": (1.5, "wprsp_deprecated"),
    "rt.com": (1.5, "wprsp_deprecated"),
    "breitbart.com": (1.5, "wprsp_deprecated"),
    "infowars.com": (1.0, "wprsp_deprecated"),
    "thesun.co.uk": (1.5, "wprsp_deprecated"),
    "sputniknews.com": (1.5, "wprsp_deprecated"),
    "theepochtimes.com": (1.5, "wprsp_deprecated"),
    "thegatewaypundit.com": (1.0, "wprsp_deprecated"),
    "zerohedge.com": (1.5, "wprsp_deprecated"),
    "naturalnews.com": (1.0, "wprsp_deprecated"),
    "mercola.com": (1.5, "wprsp_deprecated"),
}

_TIER_1: dict[str, tuple[float, str]] = {
    "bls.gov": (9.5, "tier1_official"),
    "census.gov": (9.5, "tier1_official"),
    "cdc.gov": (9.5, "tier1_official"),
    "nih.gov": (9.5, "tier1_official"),
    "fda.gov": (9.5, "tier1_official"),
    "epa.gov": (9.5, "tier1_official"),
    "sec.gov": (9.5, "tier1_official"),
    "federalreserve.gov": (9.5, "tier1_official"),
    "whitehouse.gov": (9.0, "tier1_official"),
    "congress.gov": (9.0, "tier1_official"),
    "state.gov": (9.0, "tier1_official"),
    "treasury.gov": (9.5, "tier1_official"),
    "hhs.gov": (9.5, "tier1_official"),
    "dod.gov": (9.0, "tier1_official"),
    "justice.gov": (9.0, "tier1_official"),
    "ons.gov.uk": (9.5, "tier1_official"),
    "gov.uk": (9.0, "tier1_official"),
    "nhs.uk": (9.0, "tier1_official"),
    "nic.in": (9.0, "tier1_official"),
    "who.int": (9.5, "tier1_official"),
    "un.org": (9.0, "tier1_official"),
    "europa.eu": (9.0, "tier1_official"),
    "ecdc.europa.eu": (9.5, "tier1_official"),
    "eurostat.ec.europa.eu": (9.5, "tier1_official"),
    "oecd.org": (8.25, "tier1_official"),
    "imf.org": (8.25, "tier1_official"),
    "worldbank.org": (8.25, "tier1_official"),
    "wto.org": (8.25, "tier1_official"),
    "unicef.org": (8.25, "tier1_official"),
    "iaea.org": (8.25, "tier1_official"),
    "fao.org": (8.25, "tier1_official"),
}

_TIER_2: dict[str, tuple[float, str]] = {
    "pubmed.ncbi.nlm.nih.gov": (9.0, "tier2_academic"),
    "nature.com": (9.0, "tier2_academic"),
    "science.org": (9.0, "tier2_academic"),
    "thelancet.com": (9.0, "tier2_academic"),
    "jamanetwork.com": (9.0, "tier2_academic"),
    "nejm.org": (9.0, "tier2_academic"),
    "bmj.com": (9.0, "tier2_academic"),
    "cell.com": (9.0, "tier2_academic"),
    "pnas.org": (9.0, "tier2_academic"),
    "sciencedirect.com": (8.5, "tier2_academic"),
    "springer.com": (8.5, "tier2_academic"),
    "wiley.com": (8.5, "tier2_academic"),
    "oxfordjournals.org": (8.5, "tier2_academic"),
    "oup.com": (8.5, "tier2_academic"),
    "jstor.org": (8.5, "tier2_academic"),
    "arxiv.org": (7.5, "tier2_academic"),
    "ssrn.com": (7.0, "tier2_academic"),
    "reuters.com": (7.75, "tier2_press"),
    "apnews.com": (7.75, "tier2_press"),
    "bbc.com": (7.75, "tier2_press"),
    "bbc.co.uk": (7.75, "tier2_press"),
    "nytimes.com": (7.5, "tier2_press"),
    "washingtonpost.com": (7.5, "tier2_press"),
    "theguardian.com": (7.5, "tier2_press"),
    "ft.com": (7.75, "tier2_press"),
    "wsj.com": (7.5, "tier2_press"),
    "economist.com": (7.75, "tier2_press"),
    "bloomberg.com": (7.5, "tier2_press"),
    "npr.org": (7.5, "tier2_press"),
    "pbs.org": (7.5, "tier2_press"),
    "cbsnews.com": (7.0, "tier2_press"),
    "nbcnews.com": (7.0, "tier2_press"),
    "abcnews.go.com": (7.0, "tier2_press"),
    "abc.net.au": (7.5, "tier2_press"),
    "spiegel.de": (7.5, "tier2_press"),
    "lemonde.fr": (7.5, "tier2_press"),
    "time.com": (7.0, "tier2_press"),
    "theatlantic.com": (7.0, "tier2_press"),
    "newyorker.com": (7.0, "tier2_press"),
    "propublica.org": (7.5, "tier2_press"),
    "politico.com": (7.0, "tier2_press"),
    "axios.com": (7.0, "tier2_press"),
}

_TIER_3: dict[str, tuple[float, str]] = {
    "statista.com": (6.0, "tier3_specialist"),
    "pewresearch.org": (7.0, "tier3_specialist"),
    "gallup.com": (7.0, "tier3_specialist"),
    "ipsos.com": (6.5, "tier3_specialist"),
    "morningconsult.com": (6.5, "tier3_specialist"),
    "healthline.com": (6.0, "tier3_specialist"),
    "webmd.com": (5.5, "tier3_specialist"),
    "medicalnewstoday.com": (5.5, "tier3_specialist"),
    "sciencenews.org": (6.5, "tier3_specialist"),
    "scientificamerican.com": (7.0, "tier3_specialist"),
    "newscientist.com": (6.5, "tier3_specialist"),
    "theconversation.com": (6.5, "tier3_specialist"),
    "vox.com": (6.0, "tier3_specialist"),
    "fivethirtyeight.com": (6.5, "tier3_specialist"),
    "investopedia.com": (5.5, "tier3_specialist"),
    "forbes.com": (6.0, "tier3_specialist"),
    "businessinsider.com": (5.5, "tier3_specialist"),
    "techcrunch.com": (5.5, "tier3_specialist"),
    "wired.com": (6.0, "tier3_specialist"),
    "arstechnica.com": (6.5, "tier3_specialist"),
    "theverge.com": (5.5, "tier3_specialist"),
}

_TIER_4: dict[str, tuple[float, str]] = {
    "wikipedia.org": (6.0, "tier4_reference"),
    "britannica.com": (6.0, "tier4_reference"),
    "encyclopedia.com": (5.0, "tier4_reference"),
    "factcheck.org": (6.0, "tier4_reference"),
    "snopes.com": (6.0, "tier4_reference"),
    "politifact.com": (6.0, "tier4_reference"),
    "fullfact.org": (6.0, "tier4_reference"),
}

_TIER_5: dict[str, tuple[float, str]] = {
    "medium.com": (2.0, "tier5_blog"),
    "wordpress.com": (1.5, "tier5_blog"),
    "blogspot.com": (1.5, "tier5_blog"),
    "tumblr.com": (1.5, "tier5_blog"),
}

_TIER_6: dict[str, tuple[float, str]] = {
    "twitter.com": (0.75, "tier6_social"),
    "x.com": (0.75, "tier6_social"),
    "facebook.com": (0.75, "tier6_social"),
    "instagram.com": (0.75, "tier6_social"),
    "tiktok.com": (0.75, "tier6_social"),
    "reddit.com": (0.75, "tier6_social"),
    "quora.com": (1.0, "tier6_social"),
    "stackexchange.com": (3.0, "tier6_social"),
    "stackoverflow.com": (3.0, "tier6_social"),
    "linkedin.com": (2.0, "tier6_social"),
    "youtube.com": (1.0, "tier6_social"),
    "pinterest.com": (0.75, "tier6_social"),
}

# fmt: on

# DESIGN §12.1 — merged lookup, v1 merge order (later spreads override earlier ones).
DOMAIN_TABLE: dict[str, tuple[float, str]] = {
    **_WPRSP_EXTRA,
    **_TIER_1,
    **_TIER_2,
    **_TIER_3,
    **_TIER_4,
    **_TIER_5,
    **_TIER_6,
}

# DESIGN §12.1 step 2 — v1 `_SUFFIX_PATTERNS`, ported verbatim (checked against the full host).
SUFFIX_PATTERNS: tuple[tuple[str, float, str], ...] = (
    (".substack.com", 2.0, "tier5_blog"),
    (".blogspot.com", 1.5, "tier5_blog"),
    (".wordpress.com", 1.5, "tier5_blog"),
    (".medium.com", 2.0, "tier5_blog"),
    (".github.io", 2.0, "tier5_blog"),
    (".netlify.app", 2.0, "tier5_blog"),
)

# DESIGN §12.1 step 3 — v1 `_TLD_HEURISTIC` (match_kind, patterns, score, tier); first rule wins.
# Applied to the registrable domain (not the full host) so an attacker-chosen subdomain such as
# `cdc.gov.example.com` cannot trigger the ".gov." infix rule.
TLD_HEURISTIC: tuple[tuple[str, tuple[str, ...], float, str], ...] = (
    ("ends", (".gov", ".mil", ".govt.nz"), 8.5, "tier1_official"),
    ("contains", (".gov.", ".mil.", ".gob.", ".gouv."), 8.5, "tier1_official"),
    ("ends", (".int",), 8.0, "tier1_official"),
    ("ends", (".edu",), 7.5, "tier2_academic"),
    ("contains", (".edu.", ".ac."), 7.5, "tier2_academic"),
)

# DESIGN §12.1 registrable_domain — second-level labels under 2-letter ccTLDs. DESIGN set
# {co, com, ac, gov, org, net, edu, nhs, gc, govt} plus v1 `_KNOWN_SLD` extras (sch, plc, me,
# ltd, gob, gouv) and mil, so the v1 TLD heuristic infixes keep firing (amendment WP2-3).
_KNOWN_SLD = frozenset(
    {"co", "com", "ac", "gov", "org", "net", "edu", "nhs", "gc", "govt",
     "sch", "plc", "me", "ltd", "gob", "gouv", "mil"}
)  # fmt: skip

_STRIP_PREFIXES = ("www.", "m.", "amp.")
_SCHEME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.\-]*://")


class CredibilityResult(BaseModel):  # DESIGN §12.1
    score: float
    tier: str
    domain_unknown: bool
    matched: str  # table key / rule name


# DESIGN §12.1 — lowercase; strip scheme, credentials, port, path; strip leading www./m./amp.;
# IDNA → ascii; strip trailing ".". v1: domain_tiers.normalize_domain (without the collapse).
def normalize_host(url_or_host: str) -> str:
    s = url_or_host.strip()
    s = _SCHEME_RE.sub("", s)
    for sep in ("/", "?", "#"):
        s = s.split(sep, 1)[0]
    if "@" in s:
        s = s.rsplit("@", 1)[1]
    if s.startswith("["):  # IPv6 literal, keep as-is without brackets/port
        end = s.find("]")
        return s[1:end].lower() if end > 0 else s.lower()
    if s.count(":") == 1:
        s = s.split(":", 1)[0]
    s = s.strip().rstrip(".").lower()
    changed = True
    while changed:
        changed = False
        for prefix in _STRIP_PREFIXES:
            if s.startswith(prefix) and len(s) > len(prefix):
                s = s[len(prefix) :]
                changed = True
    if s and not s.isascii():
        try:
            s = s.encode("idna").decode("ascii")
        except UnicodeError:
            pass
    return s


# DESIGN §12.1 — last two labels, or last three when the second-level label is a known SLD
# and the TLD is a 2-letter ccTLD (bbc.co.uk, abc.net.au). v1: normalize_domain.
def registrable_domain(host: str) -> str:
    parts = [p for p in host.split(".") if p]
    if len(parts) < 2:
        return host
    if len(parts) >= 3 and len(parts[-1]) == 2 and parts[-2] in _KNOWN_SLD:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def _suffix_candidates(host: str) -> list[str]:
    # DESIGN §12.1 step 1 (CHANGED, L-31) — host, then drop the leftmost label repeatedly.
    # Walks down to two labels (not only to the registrable domain) so `service.nhs.uk` reaches
    # the `nhs.uk` entry (amendment WP2-2). Never tries a bare TLD.
    parts = [p for p in host.split(".") if p]
    return [".".join(parts[i:]) for i in range(0, max(len(parts) - 1, 0))]


# DESIGN §12.1 — four-step resolver: suffix walk → pattern rules → TLD heuristic → unknown.
# v1: domain_tiers.get_domain_credibility.
def get_domain_credibility(url_or_host: str) -> CredibilityResult:
    host = normalize_host(url_or_host)
    for candidate in _suffix_candidates(host):
        entry = DOMAIN_TABLE.get(candidate)
        if entry is not None:
            return CredibilityResult(score=entry[0], tier=entry[1], domain_unknown=False, matched=candidate)
    for suffix, score, tier in SUFFIX_PATTERNS:
        if host.endswith(suffix):
            return CredibilityResult(
                score=score, tier=tier, domain_unknown=False, matched=f"pattern:{suffix}"
            )
    reg = "." + registrable_domain(host)
    for kind, patterns, score, tier in TLD_HEURISTIC:
        if kind == "ends" and (host.endswith(patterns) or reg.endswith(patterns)):
            return CredibilityResult(score=score, tier=tier, domain_unknown=False, matched=f"tld:{kind}")
        if kind == "contains" and any(p in reg for p in patterns):
            return CredibilityResult(score=score, tier=tier, domain_unknown=False, matched=f"tld:{kind}")
    return CredibilityResult(score=UNKNOWN_SCORE, tier=UNKNOWN_TIER, domain_unknown=True, matched="unknown")
