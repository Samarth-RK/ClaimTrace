"""WP2 — research and credibility tools, seed searches, prefetch (DESIGN §8.2, §11.3, §11.4;
UT-TL-01..06)."""

import asyncio
import json
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import pytest

from claimtrace_agent.config import Settings
from claimtrace_agent.errors import SearchError
from claimtrace_agent.evidence.ledger import EvidenceLedger, ResearchScratch
from claimtrace_agent.models.common import (
    AgentName,
    ClaimType,
    Degradation,
    FetchStatus,
    SearchBackendName,
    SearchPurpose,
)
from claimtrace_agent.models.domain import Claim, SearchHit
from claimtrace_agent.models.trace import TraceEventType
from claimtrace_agent.runtime.budget import RequestBudget
from claimtrace_agent.runtime.tool import ToolContext, ToolValidationError
from claimtrace_agent.search.service import SearchService
from claimtrace_agent.tools.credibility import CredibilityArgs, make_credibility_tool
from claimtrace_agent.tools.research import (
    SEARCH_UNAVAILABLE,
    FetchPageArgs,
    WebSearchArgs,
    make_fetch_page_tool,
    make_web_search_tool,
    prefetch_windows,
    run_seed_searches,
)
from claimtrace_agent.tracing import TraceEmitter

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 11, 10, 0, tzinfo=UTC)
SERPER, TAVILY = SearchBackendName.SERPER, SearchBackendName.TAVILY

CLAIM = Claim(
    id="c1",
    text="Country Z has the most electric vehicles of any country in the world.",
    type=ClaimType.OTHER,
    verbatim_span="the most electric vehicles",
    literal_core="Country Z has the most electric vehicles.",
)


def hit(n: int, domain: str = "", backend: SearchBackendName = SERPER) -> SearchHit:
    host = domain or f"site{n}.example.org"
    return SearchHit(
        url=f"https://{host}/page{n}",
        title=f"Title {n}",
        snippet=f"Snippet number {n} about electric vehicles in Country Z " + "x" * 400,
        domain=host,
        published_at=datetime(2026, 5, 1, tzinfo=UTC),
        position=1,
        backend=backend,
    )


class FakeBackend:
    def __init__(self, name: SearchBackendName, outcome: Any, delay: float = 0.0) -> None:
        self.name = name
        self.outcome = outcome
        self.delay = delay
        self.queries: list[str] = []

    async def search(self, query: str, *, max_results: int) -> list[SearchHit]:
        self.queries.append(query)
        if self.delay:
            await asyncio.sleep(self.delay)
        outcome = self.outcome(query) if callable(self.outcome) else self.outcome
        if isinstance(outcome, Exception):
            raise outcome
        return list(outcome)


class FakeFetcher:
    def __init__(
        self, results: dict[str, tuple[FetchStatus, str | None]], delay: dict[str, float] | None = None
    ):
        self.results = results
        self.delay = delay or {}
        self.calls: list[str] = []
        self.active = 0
        self.max_active = 0

    async def fetch_window(self, url: str, claim_text: str) -> tuple[FetchStatus, str | None]:
        self.calls.append(url)
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        try:
            await asyncio.sleep(self.delay.get(url, 0.0))
        finally:
            self.active -= 1
        return self.results.get(url, (FetchStatus.FAILED, None))


def make_ctx(
    scratch: Any, trace: TraceEmitter, budget: RequestBudget, agent: AgentName = AgentName.RESEARCHER
) -> ToolContext:
    return ToolContext(
        request_id="req-test", agent=agent, claim_id="c1", turn=1, trace=trace, scratch=scratch, budget=budget
    )


def new_scratch(**kw: Any) -> ResearchScratch:
    return ResearchScratch(claim=CLAIM, ledger=EvidenceLedger("c1"), **kw)


async def test_ut_tl_01_web_search_registers_and_returns_shape(
    settings_factory: Callable[..., Settings],
    trace_emitter: TraceEmitter,
    budget_factory: Callable[..., RequestBudget],
) -> None:
    svc = SearchService(
        [FakeBackend(SERPER, [hit(1, "www.cdc.gov"), hit(2), hit(1, "www.cdc.gov")])],
        snapshot=None,
        mode="off",
    )
    tool = make_web_search_tool(svc, settings_factory(), now=lambda: NOW)
    assert tool.name == "web_search" and tool.spec().input_schema["additionalProperties"] is False
    scratch = new_scratch(max_searches=2)
    ctx = make_ctx(scratch, trace_emitter, budget_factory())
    out = await tool.handler(WebSearchArgs(query="EV totals Country Z", purpose=SearchPurpose.DIRECT), ctx)
    assert not out.is_error
    data = json.loads(out.content)
    assert set(data) == {"query", "backend", "results", "new"}
    assert (data["query"], data["backend"], data["new"]) == ("EV totals Country Z", "serper", 2)
    assert [r["source_id"] for r in data["results"]] == ["S1", "S2"]
    first = data["results"][0]
    assert set(first) == {"source_id", "title", "domain", "credibility", "tier", "published", "snippet"}
    assert (first["domain"], first["credibility"], first["tier"], first["published"]) == (
        "www.cdc.gov",
        9.5,
        "tier1_official",
        "2026-05-01",
    )
    assert len(first["snippet"]) == 300
    assert out.summary == "3 results (2 new) via serper"
    q = scratch.ledger.queries[0]
    assert (q.issued_by, q.round, q.purpose, q.backend, q.result_count) == (
        "researcher",
        1,
        SearchPurpose.DIRECT,
        SERPER,
        3,
    )
    assert scratch.searches_used == 1 and scratch.degradations == []

    await tool.handler(WebSearchArgs(query="EV per capita Country Z", purpose=SearchPurpose.CONTEXT), ctx)
    with pytest.raises(ToolValidationError, match="search limit reached"):
        await tool.handler(WebSearchArgs(query="third search", purpose=SearchPurpose.COUNTER), ctx)
    assert len(scratch.ledger.queries) == 2


async def test_ut_tl_01_adjudication_purpose_reserved(
    settings_factory: Callable[..., Settings],
    trace_emitter: TraceEmitter,
    budget_factory: Callable[..., RequestBudget],
) -> None:
    svc = SearchService([FakeBackend(SERPER, [hit(1)])], snapshot=None, mode="off")
    tool = make_web_search_tool(svc, settings_factory(), now=lambda: NOW)
    researcher = new_scratch()
    with pytest.raises(ToolValidationError, match="adjudication"):
        await tool.handler(
            WebSearchArgs(query="which study is right", purpose=SearchPurpose.ADJUDICATION),
            make_ctx(researcher, trace_emitter, budget_factory()),
        )
    assert researcher.searches_used == 0
    auditor = new_scratch(issued_by="conflict_auditor", max_searches=2, round=1)
    out = await tool.handler(
        WebSearchArgs(query="which study is right", purpose=SearchPurpose.ADJUDICATION),
        make_ctx(auditor, trace_emitter, budget_factory(), AgentName.CONFLICT_AUDITOR),
    )
    assert not out.is_error and auditor.ledger.queries[0].issued_by == "conflict_auditor"


async def test_ut_tl_01_requires_research_scratch(
    settings_factory: Callable[..., Settings],
    trace_emitter: TraceEmitter,
    budget_factory: Callable[..., RequestBudget],
) -> None:
    svc = SearchService([FakeBackend(SERPER, [])], snapshot=None, mode="off")
    tool = make_web_search_tool(svc, settings_factory())
    with pytest.raises(TypeError):
        await tool.handler(
            WebSearchArgs(query="abc", purpose=SearchPurpose.DIRECT),
            make_ctx(None, trace_emitter, budget_factory()),
        )


async def test_ut_tl_01_fallback_degradation(
    settings_factory: Callable[..., Settings],
    trace_emitter: TraceEmitter,
    budget_factory: Callable[..., RequestBudget],
) -> None:
    svc = SearchService(
        [
            FakeBackend(SERPER, SearchError(SERPER, "rate_limited", "429")),
            FakeBackend(TAVILY, [hit(1, backend=TAVILY)]),
        ],
        snapshot=None,
        mode="off",
    )
    scratch = new_scratch()
    out = await make_web_search_tool(svc, settings_factory(), now=lambda: NOW).handler(
        WebSearchArgs(query="abc def", purpose=SearchPurpose.DIRECT),
        make_ctx(scratch, trace_emitter, budget_factory()),
    )
    assert out.summary.endswith("via tavily")
    assert scratch.degradations == [Degradation.SEARCH_FALLBACK_USED]


async def test_ut_tl_02_all_backends_failed(
    settings_factory: Callable[..., Settings],
    trace_emitter: TraceEmitter,
    budget_factory: Callable[..., RequestBudget],
) -> None:
    svc = SearchService(
        [FakeBackend(SERPER, SearchError(SERPER, "unavailable", "503"))], snapshot=None, mode="off"
    )
    scratch = new_scratch()
    out = await make_web_search_tool(svc, settings_factory(), now=lambda: NOW).handler(
        WebSearchArgs(query="abc def", purpose=SearchPurpose.COUNTER),
        make_ctx(scratch, trace_emitter, budget_factory()),
    )
    assert out.is_error and out.content == SEARCH_UNAVAILABLE
    (q,) = scratch.ledger.queries
    assert (q.backend, q.result_count, q.purpose) == (None, 0, SearchPurpose.COUNTER)
    assert q.error is not None
    assert scratch.ledger.has_purpose(SearchPurpose.COUNTER)  # the attempt is recorded
    assert scratch.degradations == []  # nothing succeeded, so not "partial"


async def test_ut_tl_03_fetch_page(
    settings_factory: Callable[..., Settings],
    trace_emitter: TraceEmitter,
    budget_factory: Callable[..., RequestBudget],
) -> None:
    scratch = new_scratch(max_fetches=1)
    scratch.ledger.register_hits([hit(1), hit(2), hit(3)], _record(), retrieved_at=NOW)
    fetcher = FakeFetcher(
        {
            "https://site1.example.org/page1": (FetchStatus.OK, "window text for S1"),
            "https://site2.example.org/page2": (FetchStatus.SNAPSHOT_MISS, None),
        }
    )
    tool = make_fetch_page_tool(fetcher, settings_factory())  # type: ignore[arg-type]
    ctx = make_ctx(scratch, trace_emitter, budget_factory())
    # no URL accepted at all — the schema only has source_id with the S-pattern
    assert set(tool.spec().input_schema["properties"]) == {"source_id"}
    with pytest.raises(ValueError):
        FetchPageArgs.model_validate({"source_id": "https://evil.example/"})
    with pytest.raises(ToolValidationError, match="unknown source id"):
        await tool.handler(FetchPageArgs(source_id="S9"), ctx)
    out = await tool.handler(FetchPageArgs(source_id="S1"), ctx)
    assert json.loads(out.content) == {
        "source_id": "S1",
        "domain": "site1.example.org",
        "status": "ok",
        "text": "window text for S1",
    }
    assert out.summary == "fetched 18 chars (site1.example.org)"
    assert scratch.fetches_used == 1
    again = await tool.handler(FetchPageArgs(source_id="S1"), ctx)  # cached: free
    assert json.loads(again.content)["text"] == "window text for S1"
    assert scratch.fetches_used == 1 and len(fetcher.calls) == 1
    with pytest.raises(ToolValidationError, match="fetch limit reached"):
        await tool.handler(FetchPageArgs(source_id="S2"), ctx)
    scratch.max_fetches = 2
    miss = await tool.handler(FetchPageArgs(source_id="S2"), ctx)
    body = json.loads(miss.content)
    assert body["status"] == "snapshot_miss" and body["text"].startswith("Snippet number 2")
    assert scratch.degradations == [Degradation.SNAPSHOT_MISS]
    assert scratch.ledger.get("S2").fetch_status == FetchStatus.SNAPSHOT_MISS  # type: ignore[union-attr]


def _record(purpose: SearchPurpose = SearchPurpose.DIRECT) -> Any:
    from claimtrace_agent.models.domain import QueryRecord

    return QueryRecord(
        query="seed", purpose=purpose, backend=SERPER, result_count=3, issued_by="seed", round=1
    )


async def test_ut_tl_04_lookup_source_credibility(
    trace_emitter: TraceEmitter, budget_factory: Callable[..., RequestBudget]
) -> None:
    tool = make_credibility_tool()
    assert tool.deterministic is True and tool.name == "lookup_source_credibility"
    out = await tool.handler(
        CredibilityArgs(domains=["https://www.cdc.gov/x", "breitbart.com", "unknown-site.example"]),
        make_ctx(None, trace_emitter, budget_factory()),
    )
    rows = json.loads(out.content)
    assert rows == [
        {
            "domain": "cdc.gov",
            "score": 9.5,
            "tier": "tier1_official",
            "unknown": False,
            "excluded_below_3": False,
        },
        {
            "domain": "breitbart.com",
            "score": 1.5,
            "tier": "wprsp_deprecated",
            "unknown": False,
            "excluded_below_3": True,
        },
        {
            "domain": "unknown-site.example",
            "score": 4.5,
            "tier": "unknown",
            "unknown": True,
            "excluded_below_3": False,
        },
    ]
    assert out.summary == "3 domains"
    with pytest.raises(ValueError):
        CredibilityArgs(domains=[])
    with pytest.raises(ValueError):
        CredibilityArgs(domains=[f"d{i}.com" for i in range(11)])


async def test_ut_tl_05_seed_searches_exact_templates(
    settings_factory: Callable[..., Settings], trace_emitter: TraceEmitter
) -> None:
    backend = FakeBackend(SERPER, lambda q: [hit(len(q))])
    svc = SearchService([backend], snapshot=None, mode="off")
    scratch = new_scratch()
    await run_seed_searches(CLAIM, scratch, svc, settings_factory(), trace_emitter, now=lambda: NOW)
    t = CLAIM.text
    expected = [
        (t[:120], SearchPurpose.DIRECT),
        (f"{t[:80]} official statistics", SearchPurpose.OFFICIAL),
        (f"{t[:80]} criticism OR conflicting evidence OR debate", SearchPurpose.COUNTER),
    ]
    assert sorted(backend.queries) == sorted(q for q, _ in expected)
    assert [(q.query, q.purpose) for q in scratch.ledger.queries] == expected  # template order
    assert all(q.issued_by == "seed" and q.round == 1 for q in scratch.ledger.queries)
    assert scratch.searches_used == 0  # seeds do not count
    assert [s.source_id for s in scratch.ledger.sources] == ["S1", "S2", "S3"]
    types = [e.type for e in trace_emitter.events]
    assert types.count(TraceEventType.TOOL_CALL) == 3 and types.count(TraceEventType.TOOL_RESULT) == 3


async def test_ut_tl_05_seed_searches_keep_partial_results_at_budget(
    settings_factory: Callable[..., Settings], trace_emitter: TraceEmitter
) -> None:
    def outcome(q: str) -> Any:
        return [hit(1)] if "official" not in q else [hit(2)]

    class SlowCounter(FakeBackend):
        async def search(self, query: str, *, max_results: int) -> list[SearchHit]:
            if "criticism" in query:
                await asyncio.sleep(5)
            return await super().search(query, max_results=max_results)

    svc = SearchService([SlowCounter(SERPER, outcome)], snapshot=None, mode="off")
    scratch = new_scratch()
    await run_seed_searches(
        CLAIM, scratch, svc, settings_factory(search_stage_budget_s=0.1), trace_emitter, now=lambda: NOW
    )
    queries = scratch.ledger.queries
    assert [q.backend for q in queries] == [SERPER, SERPER, None]
    assert queries[2].error == "seed search timed out" and queries[2].purpose == SearchPurpose.COUNTER
    assert len(scratch.ledger.sources) == 2
    assert scratch.degradations == [Degradation.SEARCH_PARTIAL]


async def test_ut_tl_05_seed_searches_disabled_and_all_failed(
    settings_factory: Callable[..., Settings], trace_emitter: TraceEmitter
) -> None:
    backend = FakeBackend(SERPER, [hit(1)])
    scratch = new_scratch()
    await run_seed_searches(CLAIM, scratch, SearchService([backend], snapshot=None, mode="off"),
                            settings_factory(seed_queries=False), trace_emitter)  # fmt: skip
    assert backend.queries == [] and scratch.ledger.queries == []
    failing = SearchService(
        [FakeBackend(SERPER, SearchError(SERPER, "timeout", "t"))], snapshot=None, mode="off"
    )
    await run_seed_searches(CLAIM, scratch, failing, settings_factory(), trace_emitter)
    assert scratch.ledger.sources == []
    assert [q.backend for q in scratch.ledger.queries] == [None, None, None]  # → source_error upstream


async def test_ut_tl_06_prefetch_concurrency_budget_and_degradation(
    settings_factory: Callable[..., Settings], trace_emitter: TraceEmitter
) -> None:
    ledger = EvidenceLedger("c1")
    ledger.register_hits([hit(i) for i in range(1, 10)], _record(), retrieved_at=NOW)
    ledger.update_fetch("S9", FetchStatus.OK, "already fetched")
    urls = {s.source_id: s.url for s in ledger.sources}
    results = {urls[f"S{i}"]: (FetchStatus.OK, f"window {i}") for i in range(1, 9)}
    results[urls["S3"]] = (FetchStatus.BLOCKED, None)
    fetcher = FakeFetcher(results, delay={u: 0.05 for u in results} | {urls["S8"]: 5.0})
    flags = await prefetch_windows(
        CLAIM,
        [f"S{i}" for i in range(1, 10)] + ["S1", "S77"],
        ledger,
        fetcher,  # type: ignore[arg-type]
        settings_factory(fetch_stage_budget_s=0.5),
        trace_emitter,
    )
    assert fetcher.max_active <= 6
    assert urls["S9"] not in fetcher.calls  # already fetched → skipped
    assert ledger.get("S1").page_window == "window 1"  # type: ignore[union-attr]
    assert ledger.get("S3").fetch_status == FetchStatus.BLOCKED  # type: ignore[union-attr]
    assert ledger.get("S8").fetch_status == FetchStatus.NOT_FETCHED  # type: ignore[union-attr] — cancelled at budget
    assert flags == [Degradation.FETCH_PARTIAL]
    assert any(e.type == TraceEventType.TOOL_RESULT for e in trace_emitter.events)


async def test_ut_tl_06_prefetch_all_ok_and_snapshot_miss(
    settings_factory: Callable[..., Settings], trace_emitter: TraceEmitter
) -> None:
    ledger = EvidenceLedger("c1")
    ledger.register_hits([hit(1), hit(2)], _record(), retrieved_at=NOW)
    ok = FakeFetcher({s.url: (FetchStatus.OK, "w") for s in ledger.sources})
    assert await prefetch_windows(CLAIM, ["S1", "S2"], ledger, ok, settings_factory(), trace_emitter) == []  # type: ignore[arg-type]
    ledger2 = EvidenceLedger("c1")
    ledger2.register_hits([hit(1)], _record(), retrieved_at=NOW)
    miss = FakeFetcher({ledger2.sources[0].url: (FetchStatus.SNAPSHOT_MISS, None)})
    flags = await prefetch_windows(CLAIM, ["S1"], ledger2, miss, settings_factory(), trace_emitter)  # type: ignore[arg-type]
    assert flags == [Degradation.FETCH_PARTIAL, Degradation.SNAPSHOT_MISS]
    assert await prefetch_windows(CLAIM, [], ledger2, miss, settings_factory(), trace_emitter) == []  # type: ignore[arg-type]
