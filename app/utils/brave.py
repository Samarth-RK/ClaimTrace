# §8.2 EvidenceRetrievalAgent — Brave Search fallback wrapper
# FR-14: activated when BRAVE_API_KEY is set and Serper fails (429/5xx).
from __future__ import annotations

from datetime import datetime, timezone
from urllib.parse import urlparse

import httpx

from app.models import RawSource
from app.utils.domain_tiers import normalize_domain
from app.utils.serper import strip_tracking_params

# ---------------------------------------------------------------------------
# Custom exceptions
# ---------------------------------------------------------------------------


class BraveRateLimitError(Exception):
    """Raised on HTTP 429 from Brave Search."""


class BraveServerError(Exception):
    """Raised on HTTP 5xx or network timeout from Brave Search."""


# ---------------------------------------------------------------------------
# Brave Search
# ---------------------------------------------------------------------------

_BRAVE_URL = "https://api.search.brave.com/res/v1/web/search"
_TIMEOUT = 5.0


async def search_brave(query: str, api_key: str, num_results: int = 10) -> list[dict]:
    """GET Brave Search and return raw web result dicts.

    Raises:
        BraveRateLimitError: on HTTP 429
        BraveServerError: on HTTP 5xx or network timeout
    """
    headers = {
        "Accept": "application/json",
        "X-Subscription-Token": api_key,
    }
    params = {"q": query, "count": str(num_results)}

    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            response = await client.get(_BRAVE_URL, headers=headers, params=params)
    except httpx.TimeoutException as exc:
        raise BraveServerError(f"Brave timeout: {exc}") from exc

    if response.status_code == 429:
        raise BraveRateLimitError(f"Brave 429: {response.text[:200]}")
    if response.status_code >= 500:
        raise BraveServerError(f"Brave {response.status_code}: {response.text[:200]}")

    data = response.json()
    results = data.get("web", {}).get("results", [])

    # Strip tracking params from every result URL (FR-15)
    for result in results:
        if "url" in result:
            result["url"] = strip_tracking_params(result["url"])

    return results


# ---------------------------------------------------------------------------
# Result parser
# ---------------------------------------------------------------------------


def parse_brave_results(
    raw_results: list[dict], retrieved_at: datetime
) -> list[RawSource]:
    """Convert raw Brave web result dicts to RawSource objects.

    Drops results with snippets < 20 chars or invalid URLs (FR-15).
    """
    from dateutil import parser as dateutil_parser  # noqa: PLC0415 — deferred import

    sources: list[RawSource] = []
    for result in raw_results:
        url = strip_tracking_params(result.get("url", ""))
        title = result.get("title", "")
        snippet = result.get("description", "")

        # Drop short/empty snippets (FR-15)
        if not snippet or len(snippet) < 20:
            continue

        # Drop non-HTTP(S) URLs
        parsed_url = urlparse(url)
        if parsed_url.scheme not in ("http", "https"):
            continue

        # Parse published_at from page_age or age field if present.
        # Normalise to tz-aware UTC so downstream recency math (§9.2) never
        # mixes naive and aware datetimes.
        published_at = None
        raw_date = result.get("page_age") or result.get("age")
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
