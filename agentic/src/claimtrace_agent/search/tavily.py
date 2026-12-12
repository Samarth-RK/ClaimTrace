"""Tavily backend (DESIGN §11.1) — v1: C:/Claude/ClaimTrace/app/utils/tavily.py.
POST https://api.tavily.com/search {"api_key","query","max_results","search_depth":"basic"};
results[] → url/title/content/published_date."""

from datetime import UTC, datetime

import httpx

from claimtrace_agent.models.common import SearchBackendName
from claimtrace_agent.models.domain import SearchHit
from claimtrace_agent.search.base import SearchError, as_list, build_hits, send_request

TAVILY_URL = "https://api.tavily.com/search"


class TavilyBackend:  # DESIGN §11.1
    name = SearchBackendName.TAVILY

    # DESIGN §11.1
    def __init__(self, api_key: str, http: httpx.AsyncClient, timeout_s: float) -> None:
        self._api_key = api_key
        self._http = http
        self._timeout_s = timeout_s

    # DESIGN §11.1 — raises SearchError
    async def search(self, query: str, *, max_results: int) -> list[SearchHit]:
        request = self._http.build_request(
            "POST",
            TAVILY_URL,
            json={
                "api_key": self._api_key,
                "query": query,
                "max_results": max_results,
                "search_depth": "basic",
            },
            timeout=self._timeout_s,
        )
        data = await send_request(self.name, self._http, request)
        results = data.get("results", [])
        if results is not None and not isinstance(results, list):
            raise SearchError(self.name, "bad_response", "results is not a list")
        items = [
            (r.get("url", ""), r.get("title", ""), r.get("content", ""), r.get("published_date"))
            for r in as_list(results)
            if isinstance(r, dict)
        ]
        return build_hits(items, backend=self.name, retrieved_at=datetime.now(UTC), max_results=max_results)
