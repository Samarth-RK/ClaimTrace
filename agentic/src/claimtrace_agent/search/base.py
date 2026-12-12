"""Search backend protocol and shared result post-processing (DESIGN §11.1).

`SearchError` and `AllBackendsFailed` live in `errors.py` (WP1) and are re-exported here.
"""

import email.utils
import json
import re
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

import httpx

from claimtrace_agent.deterministic.domains import normalize_host
from claimtrace_agent.deterministic.urls import is_http_url, strip_tracking_params
from claimtrace_agent.errors import AllBackendsFailed, SearchError, SearchErrorKind
from claimtrace_agent.models.common import SearchBackendName
from claimtrace_agent.models.domain import SearchHit

__all__ = [
    "AllBackendsFailed",
    "SearchBackend",
    "SearchError",
    "build_hits",
    "classify_http_error",
    "decode_json",
    "parse_published_date",
]

MIN_SNIPPET_CHARS = 20  # DESIGN §11.1 — v1 FR-15
TITLE_MAX = 500
SNIPPET_MAX = 1000


class SearchBackend(Protocol):  # DESIGN §11.1
    name: SearchBackendName

    async def search(self, query: str, *, max_results: int) -> list[SearchHit]:  # raises SearchError
        ...


# ---------------------------------------------------------------------------
# Dates (DESIGN §11.1, L-34)
# ---------------------------------------------------------------------------

_RELATIVE = re.compile(
    r"^(?P<n>\d+|an?|one)\s+(?P<unit>sec(?:ond)?|min(?:ute)?|hour|hr|day|week|month|mo|year|yr)s?\s+ago$"
)
_UNIT_DAYS = {
    "sec": 1 / 86400,
    "second": 1 / 86400,
    "min": 1 / 1440,
    "minute": 1 / 1440,
    "hour": 1 / 24,
    "hr": 1 / 24,
    "day": 1.0,
    "week": 7.0,
    "month": 30.44,
    "mo": 30.44,
    "year": 365.25,
    "yr": 365.25,
}
_PLAIN_FORMATS = (
    "%Y-%m-%d",
    "%Y/%m/%d",
    "%b %d, %Y",
    "%B %d, %Y",
    "%b %d %Y",
    "%B %d %Y",
    "%d %b %Y",
    "%d %B %Y",
    "%d %b, %Y",
    "%d %B, %Y",
    "%m/%d/%Y",
    "%b. %d, %Y",
    "%b %Y",
    "%B %Y",
    "%Y-%m",
    "%Y",
)


def _to_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


# DESIGN §4.1 / §11.1 — ISO, RFC-2822, plain dates, and "N unit(s) ago" relative to
# retrieved_at (L-34); always tz-aware UTC; garbage → None. v1: serper/tavily/brave date parsing
# (dateutil, which lost relative dates).
def parse_published_date(raw: str | None, retrieved_at: datetime) -> datetime | None:
    if raw is None:
        return None
    s = str(raw).strip().strip("·").strip()
    if not s:
        return None
    lowered = s.lower()
    base = _to_utc(retrieved_at)
    if lowered in {"today", "just now", "now"}:
        return base
    if lowered == "yesterday":
        return base - timedelta(days=1)
    m = _RELATIVE.match(lowered)
    if m:
        n_raw = m.group("n")
        n = 1 if n_raw in {"a", "an", "one"} else int(n_raw)
        return base - timedelta(days=n * _UNIT_DAYS[m.group("unit")])
    iso = s[:-1] + "+00:00" if s.endswith(("Z", "z")) else s
    try:
        return _to_utc(datetime.fromisoformat(iso))
    except ValueError:
        pass
    try:
        parsed = email.utils.parsedate_to_datetime(s)
        if parsed is not None:
            return _to_utc(parsed)
    except (TypeError, ValueError, IndexError):
        pass
    cleaned = re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", s)
    for fmt in _PLAIN_FORMATS:
        try:
            return datetime.strptime(cleaned, fmt).replace(tzinfo=UTC)
        except ValueError:
            continue
    return None


# ---------------------------------------------------------------------------
# Result post-processing (DESIGN §11.1)
# ---------------------------------------------------------------------------


# DESIGN §11.1 — strip tracking params, drop non-http(s) URLs and snippets < 20 chars,
# domain = normalize_host(url), published_at parsed, positions 1-based (after filtering).
def build_hits(
    items: Iterable[tuple[str, str, str, str | None]],
    *,
    backend: SearchBackendName,
    retrieved_at: datetime,
    max_results: int,
) -> list[SearchHit]:
    hits: list[SearchHit] = []
    for url_raw, title, snippet, raw_date in items:
        if len(hits) >= max_results:
            break
        url = strip_tracking_params(str(url_raw or "").strip())
        snippet = " ".join(str(snippet or "").split())
        if not is_http_url(url) or len(snippet) < MIN_SNIPPET_CHARS:
            continue
        domain = normalize_host(url)
        if not domain:
            continue
        hits.append(
            SearchHit(
                url=url,
                title=" ".join(str(title or "").split())[:TITLE_MAX],
                snippet=snippet[:SNIPPET_MAX],
                domain=domain,
                published_at=parse_published_date(raw_date, retrieved_at),
                position=len(hits) + 1,
                backend=backend,
            )
        )
    return hits


# DESIGN §11.1 — 429→rate_limited, 5xx→unavailable, 401/403→auth, other non-2xx→bad_response.
def classify_http_error(status: int) -> SearchErrorKind | None:
    if 200 <= status < 300:
        return None
    if status == 429:
        return "rate_limited"
    if status in (401, 403):
        return "auth"
    if status >= 500:
        return "unavailable"
    return "bad_response"


# DESIGN §11.1 — perform one backend HTTP call with the §11.1 error classification.
async def send_request(
    backend: SearchBackendName, http: httpx.AsyncClient, request: httpx.Request
) -> Mapping[str, Any]:
    try:
        response = await http.send(request, follow_redirects=False)
    except httpx.TimeoutException as exc:
        raise SearchError(backend, "timeout", "request timed out") from exc
    except httpx.HTTPError as exc:
        raise SearchError(backend, "unavailable", type(exc).__name__) from exc
    kind = classify_http_error(response.status_code)
    if kind is not None:
        raise SearchError(backend, kind, f"HTTP {response.status_code}")
    return decode_json(backend, response)


# DESIGN §11.1 — bad JSON or a non-object body → bad_response.
def decode_json(backend: SearchBackendName, response: httpx.Response) -> Mapping[str, Any]:
    try:
        data = json.loads(response.content)
    except (ValueError, UnicodeDecodeError) as exc:
        raise SearchError(backend, "bad_response", "invalid JSON") from exc
    if not isinstance(data, dict):
        raise SearchError(backend, "bad_response", "unexpected JSON shape")
    return data


def as_list(value: Any) -> list[Any]:
    # DESIGN §11.1 — tolerate missing/odd result arrays
    return list(value) if isinstance(value, list) else []
