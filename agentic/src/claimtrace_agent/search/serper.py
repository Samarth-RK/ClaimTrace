"""Serper backend (DESIGN §11.1) — v1: C:/Claude/ClaimTrace/app/utils/serper.py.
POST https://google.serper.dev/search {"q","num"}; header X-API-KEY; organic[] → link/title/snippet/date."""

from datetime import UTC, datetime

import httpx

from claimtrace_agent.models.common import SearchBackendName
from claimtrace_agent.models.domain import SearchHit
from claimtrace_agent.search.base import SearchError, as_list, build_hits, send_request

SERPER_URL = "https://google.serper.dev/search"


class SerperBackend:  # DESIGN §11.1
    name = SearchBackendName.SERPER

    # DESIGN §11.1
    def __init__(self, api_key: str, http: httpx.AsyncClient, timeout_s: float) -> None:
        self._api_key = api_key
        self._http = http
        self._timeout_s = timeout_s

    # DESIGN §11.1 — raises SearchError
    async def search(self, query: str, *, max_results: int) -> list[SearchHit]:
        request = self._http.build_request(
            "POST",
            SERPER_URL,
            json={"q": query, "num": max_results},
            headers={"X-API-KEY": self._api_key, "Content-Type": "application/json"},
            timeout=self._timeout_s,
        )
        data = await send_request(self.name, self._http, request)
        organic = data.get("organic", [])
        if organic is not None and not isinstance(organic, list):
            raise SearchError(self.name, "bad_response", "organic is not a list")
        items = [
            (r.get("link", ""), r.get("title", ""), r.get("snippet", ""), r.get("date"))
            for r in as_list(organic)
            if isinstance(r, dict)
        ]
        return build_hits(items, backend=self.name, retrieved_at=datetime.now(UTC), max_results=max_results)
