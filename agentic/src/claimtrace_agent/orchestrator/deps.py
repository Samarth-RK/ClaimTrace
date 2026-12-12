"""Dependency container for a verification run (DESIGN §10.1): Deps, build_default_deps, aclose_deps."""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import httpx

from claimtrace_agent.config import Settings
from claimtrace_agent.providers.registry import ProviderRegistry
from claimtrace_agent.runtime.tool import Tool
from claimtrace_agent.search.fetch import PageFetcher, build_page_fetcher
from claimtrace_agent.search.service import SearchService, build_search_service
from claimtrace_agent.tools.credibility import make_credibility_tool
from claimtrace_agent.tools.research import make_fetch_page_tool, make_web_search_tool


def _utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass
class Deps:  # DESIGN §10.1 (+ optional `http`, `clock`: WP3 amendment)
    settings: Settings
    registry: ProviderRegistry
    search: SearchService
    fetcher: PageFetcher
    http: httpx.AsyncClient | None = None  # owned client closed by aclose_deps (None when injected)
    clock: Callable[[], datetime] = field(default=_utc_now)  # recency "now" (§12.2); tests inject


# DESIGN §10.1 — real backends from settings (no network until a request runs)
def build_default_deps(settings: Settings) -> Deps:
    http = httpx.AsyncClient(timeout=httpx.Timeout(settings.search_timeout_s), follow_redirects=False)
    return Deps(
        settings=settings,
        registry=ProviderRegistry(settings),
        search=build_search_service(settings, http),
        fetcher=build_page_fetcher(settings, http),
        http=http,
    )


# DESIGN §10.1 — close everything build_default_deps opened
async def aclose_deps(deps: Deps) -> None:
    await deps.search.aclose()
    fetcher_close = getattr(deps.fetcher, "aclose", None)  # its own DNS-pinned client (§0 wp7.3)
    if fetcher_close is not None:
        await fetcher_close()
    await deps.registry.aclose()
    if deps.http is not None:
        await deps.http.aclose()


# DESIGN §8.2 — the shared research tools, injected into AgentEnv.tools (WP3 amendment)
def build_research_tools(deps: Deps) -> dict[str, Tool[Any]]:
    tools: list[Tool[Any]] = [
        make_web_search_tool(deps.search, deps.settings),
        make_fetch_page_tool(deps.fetcher, deps.settings),
        make_credibility_tool(),
    ]
    return {t.name: t for t in tools}
