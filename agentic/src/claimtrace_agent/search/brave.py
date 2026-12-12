"""Brave backend (DESIGN §11.1) — v1: C:/Claude/ClaimTrace/app/utils/brave.py.
GET https://api.search.brave.com/res/v1/web/search?q=&count=; header X-Subscription-Token;
web.results[] → url/title/description/age|page_age."""

from datetime import UTC, datetime

import httpx

from claimtrace_agent.deterministic.text import strip_html
from claimtrace_agent.models.common import SearchBackendName
from claimtrace_agent.models.domain import SearchHit
from claimtrace_agent.search.base import SearchError, as_list, build_hits, send_request

BRAVE_URL = "https://api.search.brave.com/res/v1/web/search"
BRAVE_MAX_COUNT = 20  # Brave API limit


class BraveBackend:  # DESIGN §11.1
    name = SearchBackendName.BRAVE

    # DESIGN §11.1
    def __init__(self, api_key: str, http: httpx.AsyncClient, timeout_s: float) -> None:
        self._api_key = api_key
        self._http = http
        self._timeout_s = timeout_s

    # DESIGN §11.1 — raises SearchError
    async def search(self, query: str, *, max_results: int) -> list[SearchHit]:
        request = self._http.build_request(
            "GET",
            BRAVE_URL,
            params={"q": query, "count": min(max_results, BRAVE_MAX_COUNT)},
            headers={"X-Subscription-Token": self._api_key, "Accept": "application/json"},
            timeout=self._timeout_s,
        )
        data = await send_request(self.name, self._http, request)
        web = data.get("web", {})
        if web is not None and not isinstance(web, dict):
            raise SearchError(self.name, "bad_response", "web is not an object")
        results = (web or {}).get("results", [])
        items = [
            (
                r.get("url", ""),
                r.get("title", ""),
                strip_html(str(r.get("description") or "")),
                r.get("page_age") or r.get("age"),
            )
            for r in as_list(results)
            if isinstance(r, dict)
        ]
        return build_hits(items, backend=self.name, retrieved_at=datetime.now(UTC), max_results=max_results)
