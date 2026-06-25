# §8.2 EvidenceRetrievalAgent — Tavily Search fallback wrapper.
# FR-14: activated when TAVILY_API_KEY is set and Serper fails (429/5xx).
# Tavily is an AI-search API with a no-card free tier; it returns pre-cleaned
# `content` per result, which maps directly onto RawSource.snippet.
from __future__ import annotations

from datetime import datetime, timezone
from urllib.parse import urlparse

import httpx

from app.models import RawSource
from app.utils.domain_tiers import normalize_domain
from app.utils.serper import strip_tracking_params

# ---------------------------------------------------------------------------
# Custom exceptions (mirror the Serper/Brave contract so the retrieval agent
# can treat all three providers uniformly)
# ---------------------------------------------------------------------------


class TavilyRateLimitError(Exception):
    """Raised on HTTP 429 from Tavily."""


class TavilyServerError(Exception):
    """Raised on HTTP 5xx or network timeout from Tavily."""


# ---------------------------------------------------------------------------
# Tavily Search
# ---------------------------------------------------------------------------

_TAVILY_URL = "https://api.tavily.com/search"
_TIMEOUT = 5.0


async def search_tavily(query: str, api_key: str, num_results: int = 10) -> list[dict]:
    """POST Tavily Search and return raw result dicts.

    The API key is sent in the JSON body (Tavily's documented method).

    Raises:
        TavilyRateLimitError: on HTTP 429
        TavilyServerError: on HTTP 5xx or network timeout
    """
    payload = {
        "api_key": api_key,
        "query": query,
        "search_depth": "basic",
        "max_results": num_results,
    }

    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            response = await client.post(_TAVILY_URL, json=payload)
    except httpx.TimeoutException as exc:
        raise TavilyServerError(f"Tavily timeout: {exc}") from exc

    if response.status_code == 429:
        raise TavilyRateLimitError(f"Tavily 429: {response.text[:200]}")
    if response.status_code >= 500:
        raise TavilyServerError(f"Tavily {response.status_code}: {response.text[:200]}")

    data = response.json()
    results = data.get("results", [])

    # Strip tracking params from every result URL (FR-15)
    for result in results:
        if "url" in result:
            result["url"] = strip_tracking_params(result["url"])

    return results


# ---------------------------------------------------------------------------
# Result parser
# ---------------------------------------------------------------------------


def parse_tavily_results(
    raw_results: list[dict], retrieved_at: datetime
) -> list[RawSource]:
    """Convert raw Tavily result dicts to RawSource objects.

    Tavily's `content` field is the cleaned passage and maps to RawSource.snippet.
    Drops results with snippets < 20 chars or invalid URLs (FR-15).
    """
    from dateutil import parser as dateutil_parser  # noqa: PLC0415 — deferred import

    sources: list[RawSource] = []
    for result in raw_results:
        url = strip_tracking_params(result.get("url", ""))
        title = result.get("title", "")
        snippet = result.get("content", "")

        # Drop short/empty snippets (FR-15)
        if not snippet or len(snippet) < 20:
            continue

        # Drop non-HTTP(S) URLs
        parsed_url = urlparse(url)
        if parsed_url.scheme not in ("http", "https"):
            continue

        # Parse published_date when present (news results). Normalise to tz-aware
        # UTC so downstream recency math (§9.2) never mixes naive and aware datetimes.
        published_at = None
        raw_date = result.get("published_date")
        if raw_date:
            try:
                parsed_date = dateutil_parser.parse(str(raw_date))
                if parsed_date.tzinfo is None:
                    parsed_date = parsed_date.replace(tzinfo=timezone.utc)
                published_at = parsed_date
            except Exception:
                published_at = None

        try:
            source = RawSource(
                url=url,
                title=title[:500],
                snippet=snippet[:1000],
                domain=normalize_domain(url),
                published_at=published_at,
                retrieved_at=retrieved_at,
            )
            sources.append(source)
        except Exception:
            continue

    return sources
