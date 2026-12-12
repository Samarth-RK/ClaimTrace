"""Factories and fakes for WP3 agent unit tests (no network; LLM behaviour from ScriptedProvider).

All entities are invented (Country Z, Drug Q, ...): nothing here comes from the golden set.
"""

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from claimtrace_agent.agents.env import AgentEnv
from claimtrace_agent.config import Settings
from claimtrace_agent.errors import AllBackendsFailed, SearchError
from claimtrace_agent.evidence.ledger import EvidenceLedger, ResearchScratch
from claimtrace_agent.models.common import (
    ClaimType,
    FetchStatus,
    ModelTier,
    SearchBackendName,
    SearchPurpose,
    Stance,
)
from claimtrace_agent.models.domain import Claim, QueryRecord, ScoredSource, SearchHit, SourceRecord
from claimtrace_agent.models.trace import TraceEvent
from claimtrace_agent.providers.registry import ProviderRegistry
from claimtrace_agent.providers.scripted import ScriptedProvider
from claimtrace_agent.runtime.budget import RequestBudget
from claimtrace_agent.tools.credibility import make_credibility_tool
from claimtrace_agent.tools.research import make_fetch_page_tool, make_web_search_tool
from claimtrace_agent.tracing import TraceEmitter

NOW = datetime(2026, 12, 11, 10, 0, tzinfo=UTC)


class _Backend:
    name = SearchBackendName.SERPER


class FakeSearch:
    """Duck-typed SearchService: per-query hits from a callable, or every backend failing."""

    mode = "off"

    def __init__(
        self, results: Callable[[str], list[SearchHit]] | None = None, *, fail: bool = False
    ) -> None:
        self.results = results or (lambda q: [])
        self.fail = fail
        self.calls: list[str] = []
        self.backends = [_Backend()]

    @property
    def primary_backend(self) -> SearchBackendName:
        return SearchBackendName.SERPER

    async def search(
        self, query: str, *, max_results: int
    ) -> tuple[list[SearchHit], SearchBackendName, bool]:
        self.calls.append(query)
        if self.fail:
            raise AllBackendsFailed([SearchError(SearchBackendName.SERPER, "unavailable", "down")])
        return self.results(query)[:max_results], SearchBackendName.SERPER, False

    async def aclose(self) -> None:
        return None


class FakeFetcher:
    """Duck-typed PageFetcher: url → window, otherwise FAILED."""

    def __init__(self, windows: dict[str, str] | None = None) -> None:
        self.windows = windows or {}
        self.calls: list[str] = []

    async def fetch_window(self, url: str, claim_text: str) -> tuple[FetchStatus, str | None]:
        self.calls.append(url)
        if url in self.windows:
            return FetchStatus.OK, self.windows[url]
        return FetchStatus.FAILED, None


def hit(
    n: int, domain: str = "stats.example.gov", snippet: str | None = None, title: str | None = None
) -> SearchHit:
    return SearchHit(
        url=f"https://{domain}/page-{n}",
        title=title or f"Report {n} on Country Z exports",
        snippet=snippet or f"Country Z exports rose 12 percent in 2023 according to report {n}.",
        domain=domain,
        position=1,
        backend=SearchBackendName.SERPER,
    )


def make_claim(
    claim_id: str = "c1",
    *,
    text: str = "Exports from Country Z rose 12 percent in 2023.",
    implied: str | None = None,
    cues: list[str] | None = None,
    claim_type: ClaimType = ClaimType.ECONOMIC,
) -> Claim:
    return Claim(
        id=claim_id,
        text=text,
        type=claim_type,
        verbatim_span="Exports from Country Z rose",
        literal_core=text.rstrip("."),
        implied_conclusion=implied,
        context_cues=cues or [],
    )


def make_source(
    n: int,
    *,
    domain: str = "stats.example.gov",
    credibility: float = 8.5,
    snippet: str = "Country Z exports rose 12 percent in 2023, the statistics office said.",
    window: str | None = None,
    title: str | None = None,
) -> SourceRecord:
    return SourceRecord(
        source_id=f"S{n}",
        url=f"https://{domain}/page-{n}",
        canonical_url=f"https://{domain}/page-{n}",
        title=title or f"Report {n}",
        domain=domain,
        snippet=snippet,
        retrieved_at=NOW,
        credibility_score=credibility,
        credibility_tier="tier1_official",
        domain_unknown=False,
        first_purpose=SearchPurpose.DIRECT,
        fetch_status=FetchStatus.OK if window else FetchStatus.NOT_FETCHED,
        page_window=window,
    )


def make_scored(
    n: int,
    *,
    role: Stance = Stance.SUPPORTING,
    core: Stance | None = None,
    credibility: float = 8.5,
    composite: float = 8.0,
    domain: str | None = None,
    url: str | None = None,
    quote: str = "",
) -> ScoredSource:
    domain = domain or f"site{n}.example.org"
    return ScoredSource(
        source_id=f"S{n}",
        url=url or f"https://{domain}/a-{n}",
        title=f"Source {n}",
        snippet="Country Z exports rose 12 percent in 2023.",
        domain=domain,
        published_at=None,
        retrieved_at=NOW,
        credibility_score=credibility,
        relevance_score=8.0,
        recency_score=6.0,
        composite_score=composite,
        role=role,
        core_stance=core or role,
        recency_estimated=True,
        summary="Country Z exports rose 12 percent in 2023.",
        domain_unknown=False,
        credibility_tier="tier1_official",
        evidence_quote=quote,
    )


def make_settings(settings_factory: Callable[..., Settings], **overrides: Any) -> Settings:
    return settings_factory(llm_provider_fast="scripted", llm_provider_smart="scripted", **overrides)


def make_env(
    settings: Settings,
    provider: ScriptedProvider,
    *,
    search: FakeSearch | None = None,
    fetcher: FakeFetcher | None = None,
    budget: RequestBudget | None = None,
    trace: TraceEmitter | None = None,
) -> AgentEnv:
    registry = ProviderRegistry(settings)
    registry.set_provider(ModelTier.FAST, provider)
    registry.set_provider(ModelTier.SMART, provider)
    search = search or FakeSearch()
    fetcher = fetcher or FakeFetcher()
    tools = [
        make_web_search_tool(search, settings, now=lambda: NOW),  # type: ignore[arg-type]
        make_fetch_page_tool(fetcher, settings),  # type: ignore[arg-type]
        make_credibility_tool(),
    ]
    return AgentEnv(
        request_id="req-test",
        settings=settings,
        registry=registry,
        budget=budget
        or RequestBudget(max_llm_calls=60, max_total_tokens=600_000, deadline_monotonic=_far_deadline()),
        trace=trace or TraceEmitter("req-test", now=lambda: NOW),
        search=search,
        fetcher=fetcher,
        tools={t.name: t for t in tools},
    )


def _far_deadline() -> float:
    import time

    return time.monotonic() + 120.0


def ledger_with(
    claim: Claim, hits: list[SearchHit], purpose: SearchPurpose = SearchPurpose.DIRECT
) -> EvidenceLedger:
    ledger = EvidenceLedger(claim.id)
    record = QueryRecord(
        query=f"{claim.text[:60]} {purpose.value}",
        purpose=purpose,
        backend=SearchBackendName.SERPER,
        result_count=len(hits),
        issued_by="seed",
        round=1,
    )
    ledger.register_hits(hits, record, retrieved_at=NOW)
    return ledger


def add_query(ledger: EvidenceLedger, purpose: SearchPurpose, hits: list[SearchHit], round_: int = 1) -> None:
    record = QueryRecord(
        query=f"query {purpose.value} {len(ledger.queries)}",
        purpose=purpose,
        backend=SearchBackendName.SERPER,
        result_count=len(hits),
        issued_by="seed" if round_ == 1 else "researcher",
        round=round_,
    )
    ledger.register_hits(hits, record, retrieved_at=NOW)


def scratch_for(claim: Claim, ledger: EvidenceLedger, **kw: Any) -> ResearchScratch:
    return ResearchScratch(claim=claim, ledger=ledger, **kw)


def event_types(events: list[TraceEvent]) -> list[str]:
    return [e.type.value for e in events]


def tool_results(provider: ScriptedProvider, index: int) -> list[Any]:
    """Tool results the runtime sent back in request `index` (last user message)."""
    last = provider.requests[index].messages[-1]
    return list(getattr(last, "tool_results", []))
