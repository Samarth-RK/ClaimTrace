"""Text utilities (DESIGN §12.7) — v1: C:/Claude/ClaimTrace/app/utils/text.py,
app/agents/claim_extraction.py (opinion prefilter, span normalisation) and
app/agents/evidence_retrieval.py (keyword window, useful-content check). Pure."""

import contextlib
import html
import re
import unicodedata
from collections.abc import Sequence
from html.parser import HTMLParser

# ---------------------------------------------------------------------------
# Normalisation
# ---------------------------------------------------------------------------

_INVISIBLE = re.compile("[\u00ad\u200b\u200c\u200d\u2060\ufeff]")
_WS = re.compile(r"\s+")


# DESIGN §12.7 — NFC; strip zero-width/BOM/soft-hyphen; collapse whitespace. v1: normalize_text.
def normalize_text(s: str) -> str:
    s = unicodedata.normalize("NFC", s)
    s = _INVISIBLE.sub("", s)
    return _WS.sub(" ", s).strip()


# DESIGN §12.7 — v1 claim_extraction._OPINION_MARKERS (deliberately narrow).
_OPINION_MARKERS = re.compile(r"\b(should|ought|believe|feel|think|hope|in my opinion)\b", re.IGNORECASE)
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")


# DESIGN §12.7 — drop opinion sentences unless that leaves "" (then return s).
# v1: claim_extraction._pre_filter_sentences.
def prefilter_opinions(s: str) -> str:
    sentences = _SENTENCE_SPLIT.split(s.strip())
    kept = " ".join(x for x in sentences if not _OPINION_MARKERS.search(x)).strip()
    return kept if kept else s


_IPA_PAREN = re.compile(r"\(/[^)]*\)")
_IPA_BRACKET = re.compile(r"\[[ˈˌ][^\]]*\]")
_REF_BRACKET = re.compile(r"\[\d+(?:,\s*\d+)*\]|\[nb\s+\d+\]|\[note\s+\d+\]|\[[a-z]\]", re.IGNORECASE)
_CITATION_NEEDED = re.compile(r"\[(?:citation|clarification) needed\]", re.IGNORECASE)
_ANNOTATION_CHARS = re.compile("[\u24d8\u2139\u00ad]")


# DESIGN §12.7 — strip [1] / [citation needed] / IPA annotations. v1: text.clean_for_llm.
def clean_for_llm(s: str) -> str:
    cleaned = _IPA_PAREN.sub("", s)
    cleaned = _IPA_BRACKET.sub("", cleaned)
    cleaned = _CITATION_NEEDED.sub("", cleaned)
    cleaned = _REF_BRACKET.sub("", cleaned)
    cleaned = _ANNOTATION_CHARS.sub("", cleaned)
    cleaned = re.sub(r"\s+([,.;:!?])", r"\1", cleaned)
    return _WS.sub(" ", cleaned).strip()


_LETTER = re.compile(r"[^\W\d_]")


# DESIGN §12.7 / L-20 — reject only when the top language is non-English with p ≥ threshold.
# Fewer than 20 letters → False. Fails open. v1: text.is_confidently_non_english.
def is_confidently_non_english(s: str, threshold: float = 0.9) -> bool:
    if len(_LETTER.findall(s)) < 20:
        return False
    try:
        from langdetect import DetectorFactory, detect_langs

        DetectorFactory.seed = 0
        langs = detect_langs(s)
    except Exception:
        return False
    if not langs:
        return False
    top = langs[0]
    return bool(top.lang != "en" and top.prob >= threshold)


# ---------------------------------------------------------------------------
# Matching (quotes, verbatim spans)
# ---------------------------------------------------------------------------

_SINGLE_QUOTES = re.compile("[\u2018\u2019\u201a\u201b\u2032`\u00b4]")
_DOUBLE_QUOTES = re.compile("[\u201c\u201d\u201e\u201f\u2033\u00ab\u00bb]")
_DASHES = re.compile("[\u2010\u2011\u2012\u2013\u2014\u2015\u2212]")
_MATCH_REFS = re.compile(r"\[\d+(?:,\s*\d+)*\]|\[nb\s+\d+\]|\[note\s+\d+\]", re.IGNORECASE)


# DESIGN §12.7 — lowercase; curly quotes → ' / "; dashes → -; strip [n] refs and invisible
# chars; collapse whitespace. v1: claim_extraction._normalise_for_span. NFKC first so
# non-breaking spaces and ligatures compare equal.
def normalize_for_match(s: str) -> str:
    s = unicodedata.normalize("NFKC", s)
    s = _INVISIBLE.sub("", s)
    s = _MATCH_REFS.sub("", s)
    s = _SINGLE_QUOTES.sub("'", s)
    s = _DOUBLE_QUOTES.sub('"', s)
    s = _DASHES.sub("-", s)
    return _WS.sub(" ", s).strip().lower()


# DESIGN §12.7 — normalize_for_match(needle) in normalize_for_match(haystack); needle ≥ 3 chars.
def find_normalized(haystack: str, needle: str) -> bool:
    n = normalize_for_match(needle)
    if len(n) < 3:
        return False
    return n in normalize_for_match(haystack)


_OPENING_TAG = re.compile(r"<(?=\s*(?:source|claim|user_text)\b)", re.IGNORECASE)


# DESIGN §8.0 (+ §0 AUDIT-SEC-L-3) — untrusted text can neither close its delimiter ("</" →
# "<\/") nor forge an opening <source …>/<claim>/<user_text> tag ("<" → U+2039).
def neutralise_tags(text: str) -> str:
    return _OPENING_TAG.sub("\u2039", text.replace("</", "<\\/"))


GROUNDING_QUOTE_MIN_CHARS = 20  # §0 AUDIT-SEC-L-2
GROUNDING_QUOTE_MIN_WORDS = 4


# §0 AUDIT-SEC-L-2 — a stance-grounding quote must be verbatim AND substantive
# (>= 20 normalised chars or >= 4 words), so "the" / "and" can no longer ground a stance.
def is_grounding_quote(haystack: str, needle: str) -> bool:
    n = normalize_for_match(needle)
    if len(n) < GROUNDING_QUOTE_MIN_CHARS and len(n.split()) < GROUNDING_QUOTE_MIN_WORDS:
        return False
    return find_normalized(haystack, needle)


# ---------------------------------------------------------------------------
# HTML → text
# ---------------------------------------------------------------------------

_SKIP_TAGS = frozenset(
    {"script", "style", "nav", "footer", "header", "aside", "form", "noscript", "template", "svg"}
)
_VOID_TAGS = frozenset(
    {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
)
_BLOCK_TAGS = frozenset(
    {"p", "div", "br", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "td", "th",
     "section", "article", "blockquote", "table", "main"}
)  # fmt: skip


class _Stripper(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _SKIP_TAGS:
            self.skip_depth += 1
        elif tag in _BLOCK_TAGS:
            self.parts.append(" ")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _BLOCK_TAGS:
            self.parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP_TAGS:
            if self.skip_depth > 0:
                self.skip_depth -= 1
        elif tag in _BLOCK_TAGS:
            self.parts.append(" ")

    def handle_data(self, data: str) -> None:
        if self.skip_depth == 0:
            self.parts.append(data)


# DESIGN §12.7 — drop script/style/nav/footer/header/aside/form content; unescape entities;
# collapse whitespace. v1: text.strip_html (which kept script/style text).
def strip_html(html_text: str) -> str:
    parser = _Stripper()
    with contextlib.suppress(Exception):  # malformed markup: keep what was parsed
        parser.feed(html_text)
        parser.close()
    text = html.unescape("".join(parser.parts))
    return _WS.sub(" ", text).strip()


# ---------------------------------------------------------------------------
# Keywords, windows, usefulness
# ---------------------------------------------------------------------------

# DESIGN §12.7 — v1 evidence_retrieval._STOP_WORDS plus a few common function words.
STOPWORDS = frozenset(
    {
        "about", "after", "also", "been", "both", "could", "each", "even", "from", "have", "into",
        "just", "made", "many", "more", "most", "much", "must", "only", "other", "over", "said",
        "same", "should", "some", "such", "than", "that", "their", "them", "then", "there",
        "these", "they", "this", "those", "through", "very", "well", "were", "what", "when",
        "where", "which", "while", "will", "with", "would", "does", "did", "your", "because",
        "being", "onto", "upon", "among",
    }
)  # fmt: skip

_TOKEN = re.compile(r"[a-z0-9]+(?:[.,][0-9]+)*")


def _tokens(text: str) -> list[str]:
    return _TOKEN.findall(text.lower())


# DESIGN §12.7 — lowercase tokens ≥ 4 chars not in STOPWORDS; numbers kept; dedup in order.
def claim_keywords(text: str) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for tok in _tokens(text):
        has_digit = any(ch.isdigit() for ch in tok)
        if not has_digit and (len(tok) < 4 or tok in STOPWORDS):
            continue
        if tok not in seen:
            seen.add(tok)
            out.append(tok)
    return out


_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


# DESIGN §12.7 — v1 evidence_retrieval._extract_relevant_window: score sentences by keyword
# overlap, expand around the best one until window_chars, prepend the opening sentence when the
# best match is deep. Falls back to text[:window_chars].
def extract_relevant_window(text: str, claim_text: str, window_chars: int) -> str:
    if window_chars <= 0:
        return ""
    keywords = set(claim_keywords(claim_text))
    sentences = [s.strip() for s in _SENTENCE_END.split(text) if len(s.strip()) > 30]
    if not sentences:
        return text[:window_chars]

    def score(sentence: str) -> int:
        return len(keywords & set(_tokens(sentence)))

    best = max(range(len(sentences)), key=lambda i: score(sentences[i]))
    included = [best]
    lo, hi = best - 1, best + 1
    used = len(sentences[best])
    while used < window_chars:
        added = False
        if hi < len(sentences) and used + len(sentences[hi]) + 1 <= window_chars:
            included.append(hi)
            used += len(sentences[hi]) + 1
            hi += 1
            added = True
        if lo >= 0 and used + len(sentences[lo]) + 1 <= window_chars:
            included.insert(0, lo)
            used += len(sentences[lo]) + 1
            lo -= 1
            added = True
        if not added:
            break
    included.sort()
    window = " ".join(sentences[i] for i in included)
    if best > 2 and 0 not in included:
        intro = sentences[0]
        cap = window_chars - len(intro) - 2
        if cap > 100:
            window = intro + "  " + window[:cap]
    return window[:window_chars]


# DESIGN §12.7 / L-33 — bot, challenge and consent-wall markers (v1 relied on keyword overlap
# only; this list makes the rejection explicit, amendment WP2-6).
BOT_PAGE_MARKERS: tuple[str, ...] = (
    "checking your browser",
    "verify you are human",
    "verify you are a human",
    "are you a robot",
    "enable javascript and cookies",
    "please enable javascript",
    "attention required! | cloudflare",
    "cf-browser-verification",
    "just a moment...",
    "captcha",
    "access denied",
    "request unsuccessful. incapsula",
    "we use cookies to",
    "accept all cookies",
)
USEFUL_MIN_CHARS = 200
USEFUL_MIN_KEYWORDS = 2


# DESIGN §12.7 — ≥ 200 chars and ≥ 2 distinct keywords; not a bot/consent page.
# v1: evidence_retrieval._content_is_useful (100 chars / 1 keyword; tightened per DESIGN).
def content_is_useful(window: str, keywords: Sequence[str]) -> bool:
    if len(window) < USEFUL_MIN_CHARS:
        return False
    lowered = window.lower()
    if any(marker in lowered for marker in BOT_PAGE_MARKERS):
        return False
    wanted = set(keywords)
    if not wanted:
        return True
    present = wanted & set(_tokens(window))
    return len(present) >= min(USEFUL_MIN_KEYWORDS, len(wanted))


# ---------------------------------------------------------------------------
# Context cues (§12.7 table, §9)
# ---------------------------------------------------------------------------

_CUE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("number", re.compile(r"\d+")),
    ("percentage", re.compile(r"%|\bpercent\b", re.IGNORECASE)),
    ("comparative", re.compile(r"\b(more|less|fewer|higher|lower|larger|smaller|than)\b", re.IGNORECASE)),
    (
        "superlative",
        re.compile(
            r"\b(most|least|largest|biggest|highest|lowest|best|worst|fastest|record)\b", re.IGNORECASE
        ),
    ),
    (
        "absolute",
        re.compile(
            r"\b(all|every|none|never|always|zero|no one|nobody|only|entirely|completely)\b", re.IGNORECASE
        ),
    ),
    (
        "causal",
        re.compile(
            r"\b(cause[sd]?|because|leads? to|result(s|ed)? in|due to|linked to|responsible for|"
            r"prevents?|reduces?|increases?)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "trend",
        re.compile(
            r"\b(rising|falling|increas\w*|decreas\w*|doubled|tripled|halved|since|over the (last|past))\b",
            re.IGNORECASE,
        ),
    ),
    ("ranking", re.compile(r"(\b(first|top|number one|leading)\b|#1\b)", re.IGNORECASE)),
)
_AFTER_THE = re.compile(r"\bthe\s+([\w'\u2019]+)(?:\s+([\w'\u2019]+))?", re.IGNORECASE)
_EST_WORD = re.compile(r"^\w+est$", re.IGNORECASE)
# Common -est words that are not superlatives (amendment WP2-7).
_NOT_SUPERLATIVE = frozenset(
    {"interest", "test", "west", "rest", "request", "forest", "guest", "protest", "contest",
     "harvest", "honest", "modest", "digest", "chest", "nest", "quest", "arrest", "invest",
     "manifest", "suggest", "conquest", "inquest", "priest", "pest", "vest", "crest", "zest"}
)  # fmt: skip


def _superlative_after_the(text: str) -> bool:
    for m in _AFTER_THE.finditer(text):
        for word in m.groups():
            if word and _EST_WORD.match(word) and word.lower() not in _NOT_SUPERLATIVE:
                return True
    return False


# DESIGN §12.7 — deduplicated cue names in table order.
def detect_context_cues(claim_text: str) -> list[str]:
    cues: list[str] = []
    for name, pattern in _CUE_PATTERNS:
        hit = bool(pattern.search(claim_text))
        if name == "superlative" and not hit:
            hit = _superlative_after_the(claim_text)
        if hit and name not in cues:
            cues.append(name)
    return cues
