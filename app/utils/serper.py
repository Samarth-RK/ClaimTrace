# §8.2 EvidenceRetrievalAgent — Serper API wrapper
# FR-13, FR-14: 3 queries per claim; 20-30 results; retry + Brave fallback.
from __future__ import annotations

from datetime import datetime, timezone
from urllib.parse import urlencode, urlparse, urlunparse, parse_qs

import httpx

from app.models import RawSource
from app.utils.domain_tiers import normalize_domain

# ---------------------------------------------------------------------------
# Custom exceptions
# ---------------------------------------------------------------------------


class SerperRateLimitError(Exception):
    """Raised on HTTP 429 from Serper."""


class SerperServerError(Exception):
    """Raised on HTTP 5xx or network timeout from Serper."""


# ---------------------------------------------------------------------------
# Tracking-param stripping (FR-15)
# ---------------------------------------------------------------------------

_TRACKING_PARAMS = frozenset(
    {
        "utm_source",
        "utm_medium",
        "utm_campaign",
        "utm_term",
        "utm_content",
        "fbclid",
        "gclid",
        "ref",
    }
)


def strip_tracking_params(url: str) -> str:
    """Remove known tracking query parameters from a URL."""
    try:
        parsed = urlparse(url)
        qs = parse_qs(parsed.query, keep_blank_values=True)
        clean_qs = {k: v for k, v in qs.items() if k not in _TRACKING_PARAMS}
        new_query = urlencode(clean_qs, doseq=True)
        cleaned = parsed._replace(query=new_query)
        return urlunparse(cleaned)
    except Exception:
        return url


# ---------------------------------------------------------------------------
# Serper search
# ---------------------------------------------------------------------------

_SERPER_URL = "https://google.serper.dev/search"
_TIMEOUT = 5.0


async def search_serper(query: str, api_key: str, num_results: int = 10) -> list[dict]:
    """POST to Serper and return the raw organic results list.

    Raises:
        SerperRateLimitError: on HTTP 429
        SerperServerError: on HTTP 5xx or network timeout
    """
    headers = {"X-API-KEY": api_key, "Content-Type": "application/json"}
    payload = {"q": query, "num": num_results}

    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            response = await client.post(_SERPER_URL, json=payload, headers=headers)
    except httpx.TimeoutException as exc:
        raise SerperServerError(f"Serper timeout: {exc}") from exc

    if response.status_code == 429:
        raise SerperRateLimitError(f"Serper 429: {response.text[:200]}")
    if response.status_code >= 500:
        raise SerperServerError(f"Serper {response.status_code}: {response.text[:200]}")

    data = response.json()
    organic = data.get("organic", [])

    # Strip tracking params from every result URL (FR-15)
    for result in organic:
        if "link" in result:
            result["link"] = strip_tracking_params(result["link"])

    return organic


# ---------------------------------------------------------------------------
# Result parser
# ---------------------------------------------------------------------------


def parse_serper_results(
    raw_results: list[dict], retrieved_at: datetime
) -> list[RawSource]:
    """Convert raw Serper organic dicts to RawSource objects.

    Drops results with snippets < 20 chars or invalid URLs (FR-15).
    """
    from dateutil import parser as dateutil_parser  # noqa: PLC0415 — deferred import

    sources: list[RawSource] = []
    for result in raw_results:
        url = strip_tracking_params(result.get("link", ""))
        title = result.get("title", "")
        snippet = result.get("snippet", "")

        # Drop short/empty snippets (FR-15)
        if not snippet or len(snippet) < 20:
            continue

        # Drop non-HTTP(S) URLs
        parsed_url = urlparse(url)
        if parsed_url.scheme not in ("http", "https"):
            continue

        # Parse published_at from Serper date string if present.
        # Normalise to tz-aware UTC so downstream recency math (§9.2) never
        # mixes naive and aware datetimes.
        published_at = None
        raw_date = result.get("date")
        if raw_date:
            try:
                parsed_date = dateutil_parser.parse(raw_date)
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
