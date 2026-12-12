"""WP2 — search backends (DESIGN §11.1; UT-SRCH-01..02)."""

import json
import ssl
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
import respx

from claimtrace_agent.errors import SearchError
from claimtrace_agent.models.common import SearchBackendName
from claimtrace_agent.search.brave import BRAVE_URL, BraveBackend
from claimtrace_agent.search.serper import SERPER_URL, SerperBackend
from claimtrace_agent.search.tavily import TAVILY_URL, TavilyBackend

pytestmark = pytest.mark.unit

SSL = ssl.create_default_context()  # one context per module: AsyncClient() reloads CA certs (slow)


@respx.mock
async def test_ut_srch_01_serper_parses_fixture(load_fixture: Callable[[str], Any]) -> None:
    route = respx.post(SERPER_URL).mock(
        return_value=httpx.Response(200, json=load_fixture("search/serper_response.json"))
    )
    async with httpx.AsyncClient(verify=SSL) as http:
        hits = await SerperBackend("serper-key", http, 6.0).search("country z unemployment", max_results=8)
    request = route.calls.last.request
    assert request.headers["X-API-KEY"] == "serper-key"
    assert json.loads(request.content) == {"q": "country z unemployment", "num": 8}
    assert [h.url for h in hits] == [
        "https://www.stats.example.gov/release?id=42",
        "https://www.reuters.com/markets/jobs-analysis",
        "https://someone.substack.com/p/jobs",
    ]
    assert [h.position for h in hits] == [1, 2, 3]
    assert [h.domain for h in hits] == ["stats.example.gov", "reuters.com", "someone.substack.com"]
    assert all(h.backend == SearchBackendName.SERPER for h in hits)
    rel = hits[0].published_at
    assert rel is not None and rel.tzinfo is not None
    assert abs((datetime.now(UTC) - rel) - timedelta(days=3)) < timedelta(minutes=5)
    assert hits[1].published_at == datetime(2024, 3, 5, tzinfo=UTC)
    assert hits[2].published_at is None


@respx.mock
async def test_ut_srch_01_tavily_parses_fixture(load_fixture: Callable[[str], Any]) -> None:
    route = respx.post(TAVILY_URL).mock(
        return_value=httpx.Response(200, json=load_fixture("search/tavily_response.json"))
    )
    async with httpx.AsyncClient(verify=SSL) as http:
        hits = await TavilyBackend("tvly-key", http, 6.0).search("q text", max_results=5)
    body = json.loads(route.calls.last.request.content)
    assert body == {"api_key": "tvly-key", "query": "q text", "max_results": 5, "search_depth": "basic"}
    assert [h.url for h in hits] == ["https://www.ons.gov.uk/labour", "https://news.example.org/story"]
    assert hits[0].published_at == datetime(2026, 11, 20, 8, 0, tzinfo=UTC)
    assert hits[1].published_at is None
    assert hits[0].backend == SearchBackendName.TAVILY


@respx.mock
async def test_ut_srch_01_brave_parses_fixture(load_fixture: Callable[[str], Any]) -> None:
    route = respx.get(BRAVE_URL).mock(
        return_value=httpx.Response(200, json=load_fixture("search/brave_response.json"))
    )
    async with httpx.AsyncClient(verify=SSL) as http:
        hits = await BraveBackend("brave-key", http, 6.0).search("jobs", max_results=10)
    request = route.calls.last.request
    assert request.headers["X-Subscription-Token"] == "brave-key"
    assert request.url.params["q"] == "jobs" and request.url.params["count"] == "10"
    assert [h.domain for h in hits] == ["bls.gov", "apnews.com"]
    assert hits[0].snippet == "Official unemployment data from the household survey."
    assert hits[0].published_at == datetime(2026, 12, 1, tzinfo=UTC)
    week = hits[1].published_at
    assert week is not None and abs((datetime.now(UTC) - week) - timedelta(days=7)) < timedelta(minutes=5)


@respx.mock
async def test_ut_srch_01_max_results_truncates() -> None:
    organic = [
        {"title": f"T{i}", "link": f"https://s{i}.example.com/", "snippet": "a snippet that is long enough"}
        for i in range(10)
    ]
    respx.post(SERPER_URL).mock(return_value=httpx.Response(200, json={"organic": organic}))
    async with httpx.AsyncClient(verify=SSL) as http:
        hits = await SerperBackend("k", http, 6.0).search("q", max_results=3)
    assert len(hits) == 3


@pytest.mark.parametrize(
    ("response", "kind"),
    [
        (httpx.Response(429, text="slow down"), "rate_limited"),
        (httpx.Response(500, text="boom"), "unavailable"),
        (httpx.Response(503), "unavailable"),
        (httpx.Response(401), "auth"),
        (httpx.Response(403), "auth"),
        (httpx.Response(400), "bad_response"),
        (httpx.Response(200, text="<html>not json</html>"), "bad_response"),
        (httpx.Response(200, json=[1, 2]), "bad_response"),
        (httpx.Response(200, json={"organic": "nope"}), "bad_response"),
    ],
)
@respx.mock
async def test_ut_srch_02_error_classification(response: httpx.Response, kind: str) -> None:
    respx.post(SERPER_URL).mock(return_value=response)
    async with httpx.AsyncClient(verify=SSL) as http:
        with pytest.raises(SearchError) as info:
            await SerperBackend("k", http, 6.0).search("q", max_results=8)
    assert info.value.kind == kind
    assert info.value.backend == SearchBackendName.SERPER


@pytest.mark.parametrize(
    ("exc", "kind"),
    [
        (httpx.ReadTimeout("t"), "timeout"),
        (httpx.ConnectTimeout("t"), "timeout"),
        (httpx.ConnectError("refused"), "unavailable"),
    ],
)
@respx.mock
async def test_ut_srch_02_transport_errors(exc: Exception, kind: str) -> None:
    respx.get(BRAVE_URL).mock(side_effect=exc)
    respx.post(TAVILY_URL).mock(side_effect=exc)
    async with httpx.AsyncClient(verify=SSL) as http:
        with pytest.raises(SearchError) as brave_info:
            await BraveBackend("k", http, 6.0).search("q", max_results=8)
        with pytest.raises(SearchError) as tavily_info:
            await TavilyBackend("k", http, 6.0).search("q", max_results=8)
    assert brave_info.value.kind == kind and tavily_info.value.kind == kind
