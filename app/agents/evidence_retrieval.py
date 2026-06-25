# §8.2 EvidenceRetrievalAgent
# FR-13, FR-14, FR-15
import asyncio
import json
import logging
import os
import re
from datetime import datetime, timezone

import httpx

from app.models import Claim, LLMMessage, LLMProvider, LLMRole, RawSource
from app.utils.brave import (
    BraveRateLimitError,
    BraveServerError,
    parse_brave_results,
    search_brave,
)
from app.utils import timeouts
from app.utils.llm import call_llm_with_retry
from app.utils.serper import (
    SerperRateLimitError,
    SerperServerError,
    parse_serper_results,
    search_serper,
)
from app.utils.tavily import (
    TavilyRateLimitError,
    TavilyServerError,
    parse_tavily_results,
    search_tavily,
)
from app.utils.text import strip_html

# ── Keyword-window extraction helpers ────────────────────────────────────────
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
_KEYWORDS = re.compile(r"\b[a-zA-Z]{4,}\b")
_STOP_WORDS = frozenset(
    {
        "about",
        "after",
        "also",
        "been",
        "both",
        "could",
        "each",
        "even",
        "from",
        "have",
        "into",
        "just",
        "made",
        "many",
        "more",
        "most",
        "much",
        "must",
        "only",
        "other",
        "over",
        "said",
        "same",
        "should",
        "some",
        "such",
        "than",
        "that",
        "their",
        "them",
        "then",
        "there",
        "these",
        "they",
        "this",
        "those",
        "through",
        "very",
        "well",
        "were",
        "what",
        "when",
        "where",
        "which",
        "while",
        "will",
        "with",
        "would",
    }
)

logger = logging.getLogger(__name__)

_SYSTEM_PROMPT = """You are a search query specialist. Generate exactly 3 search queries to find evidence for or against a factual claim.

Query 1: Direct factual search — the most straightforward query to find sources confirming or refuting the claim.
Query 2: Biased toward official or government sources — include terms like "site:gov" or official body names relevant to the claim.
Query 3: Adversarial / dissent search — find credible sources that challenge, qualify, or report conflicting findings about the claim. Use terms like "conflicting", "debate", "criticism", "limitations", "meta-analysis", or "no consensus". This surfaces the dissenting side so genuinely contested claims are not seen as one-sided.

Rules:
- All queries must be in English
- Each query must be specific enough to return relevant results
- Do not include quotation marks unless essential
- Return a JSON array of exactly 3 strings: ["query1", "query2", "query3"]
- No markdown, no preamble, no explanation"""


def _build_query_messages(claim: Claim) -> list[LLMMessage]:
    return [
        LLMMessage(role=LLMRole.SYSTEM, content=_SYSTEM_PROMPT),
        LLMMessage(
            role=LLMRole.USER,
            content=(
                f"Claim: {claim.text}\n"
                f"Claim type: {claim.type.value}\n\n"
                "Generate 3 search queries. Return JSON array only."
            ),
        ),
    ]


def _fallback_queries(claim: Claim) -> list[str]:
    """§8.2 — deterministic fallback when LLM query generation fails."""
    return [
        claim.text[:120],
        f"{claim.text[:80]} official statistics",
        # Dissent angle (§9.x DISPUTED fix): seek the contradicting/contested
        # side so genuinely-disputed claims surface conflicting evidence instead
        # of an all-supporting pool. Without this the judge's DISPUTED definition
        # ("sources contradict each other") can never be satisfied.
        f"{claim.text[:80]} criticism OR conflicting evidence OR debate",
    ]


def _normalize_url_for_dedup(url: str) -> str:
    """Lowercase, strip tracking params, strip trailing slash — dedup key (FR-15)."""
    from app.utils.serper import strip_tracking_params  # noqa: PLC0415

    return strip_tracking_params(url).lower().rstrip("/")


async def _run_brave_query(query: str, api_key: str) -> list[dict]:
    """Run a single Brave query; return [] on any error."""
    try:
        return await search_brave(query, api_key)
    except (BraveRateLimitError, BraveServerError) as exc:
        logger.warning("evidence_retrieval: brave query failed: %s", exc)
        return []
    except Exception as exc:
        logger.warning("evidence_retrieval: brave query unexpected error: %s", exc)
        return []


async def _run_tavily_query(query: str, api_key: str) -> list[dict]:
    """Run a single Tavily query; return [] on any error."""
    try:
        return await search_tavily(query, api_key)
    except (TavilyRateLimitError, TavilyServerError) as exc:
        logger.warning("evidence_retrieval: tavily query failed: %s", exc)
        return []
    except Exception as exc:
        logger.warning("evidence_retrieval: tavily query unexpected error: %s", exc)
        return []


async def retrieve_evidence(
    claim: Claim,
    provider: LLMProvider,
    serper_api_key: str,
    brave_api_key: str | None = None,
) -> list[RawSource]:
    """§8.2 — Retrieve 20–30 raw sources for a claim.

    Never raises. Returns empty list on total failure (claim → UNVERIFIABLE).
    Hard cap: timeouts.retrieval_hard() (default 8.0s, §13.2) per NFR-3.
    """
    try:
        async with asyncio.timeout(timeouts.retrieval_hard()):
            return await _retrieve_evidence_inner(
                claim, provider, serper_api_key, brave_api_key
            )
    except TimeoutError:
        logger.warning(
            "evidence_retrieval: hard timeout exceeded for claim %s", claim.id
        )
        return []
    except Exception as exc:
        logger.exception("evidence_retrieval: unexpected error: %s", exc)
        return []


async def _gather_within(coros: list, budget: float, label: str) -> list[dict]:
    """Run query coroutines concurrently within `budget` seconds, returning the
    flattened results of whichever queries completed (D-3 partial-results
    robustness). On timeout, completed-query results are KEPT and pending queries
    are cancelled. Each coro returns list[dict] and never raises (the *_safe
    wrappers); a defensive guard handles any stray exception."""
    tasks = [asyncio.ensure_future(c) for c in coros]
    try:
        async with asyncio.timeout(budget):
            await asyncio.gather(*tasks)
    except TimeoutError:
        done = sum(1 for t in tasks if t.done() and not t.cancelled())
        logger.warning(
            "evidence_retrieval: %s soft %.1fs timeout — keeping %d/%d completed queries",
            label,
            budget,
            done,
            len(tasks),
        )

    results: list[dict] = []
    for t in tasks:
        if t.done() and not t.cancelled():
            try:
                results.extend(t.result())
            except Exception:  # *_safe wrappers shouldn't raise; defensive
                pass
        else:
            t.cancel()

    pending = [t for t in tasks if not t.done()]
    if pending:
        await asyncio.gather(*pending, return_exceptions=True)
    return results


async def _retrieve_evidence_inner(
    claim: Claim,
    provider: LLMProvider,
    serper_api_key: str,
    brave_api_key: str | None,
) -> list[RawSource]:
    # Step 1: LLM query generation (§8.2 LLM Task)
    queries = await _generate_queries(claim, provider)

    # Step 2: Execute 3 queries concurrently against Serper (FR-14).
    # Partial-results robust (D-3): if the soft budget expires before the slowest
    # query returns, the completed queries' results are KEPT rather than discarded.
    raw_serper = await _gather_within(
        [_serper_query_safe(q, serper_api_key) for q in queries],
        timeouts.serper_soft(),
        "Serper",
    )
    serper_failed = not raw_serper

    # Step 3: Fallback search when ALL Serper queries failed (FR-14, NFR-8).
    # Prefer Tavily when TAVILY_API_KEY is set (no-card free tier); otherwise fall
    # back to Brave when BRAVE_API_KEY is set. Both reuse the fallback soft budget.
    raw_fallback: list[dict] = []
    fallback_kind: str | None = None
    tavily_api_key = os.getenv("TAVILY_API_KEY", "").strip()
    if serper_failed and tavily_api_key:
        await asyncio.sleep(0.5)  # 500ms delay per spec
        raw_fallback = await _gather_within(
            [_run_tavily_query(q, tavily_api_key) for q in queries],
            timeouts.brave_soft(),
            "Tavily",
        )
        if raw_fallback:
            fallback_kind = "tavily"
    elif serper_failed and brave_api_key:
        await asyncio.sleep(0.5)  # 500ms delay per spec
        raw_fallback = await _gather_within(
            [_run_brave_query(q, brave_api_key) for q in queries],
            timeouts.brave_soft(),
            "Brave",
        )
        if raw_fallback:
            fallback_kind = "brave"

    # Step 4: Parse results to RawSource objects
    retrieved_at = datetime.now(timezone.utc)
    if fallback_kind == "tavily":
        sources = parse_tavily_results(raw_fallback, retrieved_at)
    elif fallback_kind == "brave":
        sources = parse_brave_results(raw_fallback, retrieved_at)
    else:
        sources = parse_serper_results(raw_serper, retrieved_at)

    # Step 5: Deduplication and cleaning (FR-15)
    sources = _dedup_and_clean(sources)

    # Step 6: Augment snippets with claim-relevant page content.
    # Isolated in its own 5 s budget so page fetching can NEVER push the
    # retrieval pipeline over its hard cap (even on slow connections).
    # Per-page timeout inside _fetch_page_content is 3 s, so parallel fetches
    # settle within 3 s; the 5 s outer cap is a defensive safety margin only.
    try:
        async with asyncio.timeout(5.0):
            sources = await _augment_sources(sources, claim.text)
    except TimeoutError:
        logger.info(
            "evidence_retrieval: page augmentation timed out — keeping Serper snippets"
        )

    return sources


async def _generate_queries(claim: Claim, provider: LLMProvider) -> list[str]:
    """Step 1 — LLM query generation with deterministic fallback.

    SKIP_LLM_QUERY_GEN=true forces the deterministic fallback and skips the LLM
    call entirely. This drops the per-claim LLM-call count from 6 to 5 so a whole
    single-claim verification fits inside the Gemini free-tier 5-requests/minute
    ceiling — trading slightly less sophisticated queries for verdicts that aren't
    corrupted by rate-limit 429s. Default (unset/false) keeps the §8.2 LLM path.
    """
    if os.getenv("SKIP_LLM_QUERY_GEN", "").strip().lower() in ("1", "true", "yes"):
        return _fallback_queries(claim)
    try:
        messages = _build_query_messages(claim)
        response = await call_llm_with_retry(
            provider=provider,
            messages=messages,
            temperature=0.2,
            max_tokens=256,
            parse_json=True,
        )
        parsed = json.loads(response.content)
        if isinstance(parsed, list) and len(parsed) >= 3:
            return [str(q) for q in parsed[:3]]
    except Exception as exc:
        # LLMParseError, JSONDecodeError, or provider failure → deterministic fallback
        logger.warning(
            "evidence_retrieval: query generation failed, using fallback: %s", exc
        )

    return _fallback_queries(claim)


async def _serper_query_safe(query: str, api_key: str) -> list[dict]:
    """Run one Serper query; return [] on rate-limit or server error."""
    try:
        return await search_serper(query, api_key)
    except (SerperRateLimitError, SerperServerError) as exc:
        logger.warning("evidence_retrieval: serper query error: %s", exc)
        return []
    except Exception as exc:
        logger.warning("evidence_retrieval: serper unexpected error: %s", exc)
        return []


def _dedup_and_clean(sources: list[RawSource]) -> list[RawSource]:
    """FR-15 — deduplicate by normalised URL; drop short snippets; cap at 30."""
    seen: set[str] = set()
    deduped: list[RawSource] = []
    for s in sources:
        key = _normalize_url_for_dedup(str(s.url))
        if key in seen:
            continue
        seen.add(key)
        # Belt-and-suspenders snippet check
        if not s.snippet or len(s.snippet) < 20:
            continue
        deduped.append(s)
        if len(deduped) >= 30:
            break
    return deduped


def _extract_relevant_window(text: str, claim_text: str, window_chars: int) -> str:
    """Return the most claim-relevant sentence window from stripped page text.

    Splits the full stripped text into sentences, scores each by keyword
    overlap with the claim (ignoring stop words), finds the best-scoring
    sentence, then expands outward in both directions until `window_chars` is
    filled. Always prepends the opening sentence as document context when the
    best match is not near the top. Falls back to text[:window_chars] when the
    page has no parseable sentences (very rare after strip_html).
    """
    claim_keywords = {
        w.lower() for w in _KEYWORDS.findall(claim_text) if w.lower() not in _STOP_WORDS
    }

    sentences = [s.strip() for s in _SENTENCE_END.split(text) if len(s.strip()) > 30]
    if not sentences:
        return text[:window_chars]

    def kw_score(sent: str) -> int:
        return len(claim_keywords & {w.lower() for w in _KEYWORDS.findall(sent)})

    best_idx = max(range(len(sentences)), key=lambda i: kw_score(sentences[i]))

    # Expand window outward from best sentence
    included = [best_idx]
    lo, hi = best_idx - 1, best_idx + 1
    chars_used = len(sentences[best_idx])

    while chars_used < window_chars:
        added = False
        if hi < len(sentences) and chars_used + len(sentences[hi]) + 1 <= window_chars:
            included.append(hi)
            chars_used += len(sentences[hi]) + 1
            hi += 1
            added = True
        if lo >= 0 and chars_used + len(sentences[lo]) + 1 <= window_chars:
            included.insert(0, lo)
            chars_used += len(sentences[lo]) + 1
            lo -= 1
            added = True
        if not added:
            break

    included.sort()
    window_text = " ".join(sentences[i] for i in included)

    # Prepend opening sentence for document context when best match is deep
    if best_idx > 2 and 0 not in included:
        intro = sentences[0]
        cap = window_chars - len(intro) - 2
        if cap > 100:
            window_text = intro + "  " + window_text[:cap]

    return window_text[:window_chars]


async def _fetch_page_content(
    url: str, claim_text: str, client: httpx.AsyncClient
) -> str:
    """Fetch URL; return a claim-relevant window of up to CONTENT_WINDOW_CHARS.

    Never raises — returns "" on timeout, HTTP error, or any exception so
    the caller falls back to the original Serper snippet.
    """
    try:
        async with asyncio.timeout(3.0):
            resp = await client.get(
                url,
                headers={"User-Agent": "ClaimTrace/1.0 (fact-checking research)"},
                follow_redirects=True,
            )
        if resp.status_code != 200:
            return ""
        full_text = strip_html(resp.text[:80_000])
        return _extract_relevant_window(
            full_text, claim_text, timeouts.content_window_chars()
        )
    except Exception:
        return ""


def _content_is_useful(content: str, claim_keywords: frozenset[str]) -> bool:
    """Return True only when fetched content is likely a real article, not a bot page.

    Requires:
    - at least 100 chars (filters empty responses)
    - at least 1 claim keyword present (filters Cloudflare/cookie-consent/JS-challenge pages
      which have no overlap with the factual claim being checked)
    """
    if len(content) < 100:
        return False
    if not claim_keywords:
        return True  # no keywords to check — accept on length alone
    content_words = {w.lower() for w in _KEYWORDS.findall(content)}
    return bool(claim_keywords & content_words)


async def _augment_sources(
    sources: list[RawSource], claim_text: str
) -> list[RawSource]:
    """Replace Serper snippets with claim-relevant page content where a fetch succeeds.

    All pages are fetched in parallel (3 s per-page timeout inside
    _fetch_page_content). Only replaces the Serper snippet when the fetched
    content has at least one claim keyword — preventing bot-protection pages
    (Cloudflare, cookie banners, JS-challenge pages) from silently replacing
    a good Serper snippet with irrelevant content.

    Falls back to the original Serper snippet on fetch failure, HTTP error,
    timeout, or zero keyword overlap.
    """
    claim_keywords = frozenset(
        w.lower() for w in _KEYWORDS.findall(claim_text) if w.lower() not in _STOP_WORDS
    )

    async with httpx.AsyncClient(timeout=httpx.Timeout(4.0)) as client:
        contents = await asyncio.gather(
            *[_fetch_page_content(str(s.url), claim_text, client) for s in sources],
            return_exceptions=True,
        )

    augmented: list[RawSource] = []
    fetched = 0
    for source, content in zip(sources, contents):
        if isinstance(content, str) and _content_is_useful(content, claim_keywords):
            augmented.append(source.model_copy(update={"snippet": content}))
            fetched += 1
        else:
            augmented.append(source)

    logger.info(
        "evidence_retrieval: page content fetched for %d/%d sources",
        fetched,
        len(sources),
    )
    return augmented
