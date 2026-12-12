"""Research tools and deterministic research steps (DESIGN §8.2, §11.3, §11.4):
`web_search`, `fetch_page`, `run_seed_searches`, `prefetch_windows`.

Tool handlers require `ToolContext.scratch` to be a `ResearchScratch` (checkpoint UT-TL-01).
`fetch_page` accepts ledger ids only — never a URL (D-6, L-22).
"""

import asyncio
import json
import time
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field

from claimtrace_agent.config import Settings
from claimtrace_agent.deterministic.text import neutralise_tags
from claimtrace_agent.errors import AllBackendsFailed
from claimtrace_agent.evidence.ledger import EvidenceLedger, ResearchScratch
from claimtrace_agent.models.common import Degradation, FetchStatus, SearchBackendName, SearchPurpose, Stage
from claimtrace_agent.models.domain import SOURCE_ID_PATTERN, Claim, QueryRecord, SearchHit, SourceRecord
from claimtrace_agent.models.trace import ToolCallData, ToolResultData, TraceEventType
from claimtrace_agent.runtime.tool import Tool, ToolContext, ToolOutput, ToolValidationError
from claimtrace_agent.search.fetch import PageFetcher
from claimtrace_agent.search.service import SearchService
from claimtrace_agent.tracing import TraceEmitter

WEB_SEARCH_TOOL_NAME = "web_search"
FETCH_PAGE_TOOL_NAME = "fetch_page"
RESULT_SNIPPET_CHARS = 300  # DESIGN §8.2 — snippet (≤300) in web_search content
SEARCH_UNAVAILABLE = "Search is unavailable right now; continue with existing sources."
PREFETCH_CONCURRENCY = 6  # DESIGN §11.4

Clock = Callable[[], datetime]


def _utc_now() -> datetime:
    return datetime.now(UTC)


class WebSearchArgs(BaseModel):  # DESIGN §8.2
    query: str = Field(min_length=3, max_length=200, description="English search query, at most 12 words.")
    purpose: SearchPurpose = Field(description="Why this search is run.")
    max_results: int = Field(default=8, ge=1, le=10, description="Number of results (1-10).")


class FetchPageArgs(BaseModel):  # DESIGN §8.2
    source_id: str = Field(pattern=SOURCE_ID_PATTERN, description="Ledger id of the source, e.g. S3.")


def _scratch(ctx: ToolContext) -> ResearchScratch:
    # DESIGN §8.2 — handlers require ToolContext.scratch: ResearchScratch
    if not isinstance(ctx.scratch, ResearchScratch):
        raise TypeError("research tools need ToolContext.scratch to be a ResearchScratch")
    return ctx.scratch


def _published(src: SourceRecord) -> str:
    return src.published_at.date().isoformat() if src.published_at is not None else "unknown"


def _note_partial(scratch: ResearchScratch) -> None:
    # DESIGN §10.5 F6 — some queries failed while others succeeded → search_partial
    queries = scratch.ledger.queries
    if any(q.backend is None for q in queries) and any(q.backend is not None for q in queries):
        scratch.add_degradation(Degradation.SEARCH_PARTIAL)


def _note_backend(
    scratch: ResearchScratch, search: SearchService, backend: SearchBackendName, hit: bool
) -> None:
    # DESIGN §10.5 F5 / F26 — fallback backend used; snapshot replay miss
    if backend == SearchBackendName.SNAPSHOT:
        if not hit:
            scratch.add_degradation(Degradation.SNAPSHOT_MISS)
        return
    primary = search.primary_backend
    if primary is not None and backend != primary:
        scratch.add_degradation(Degradation.SEARCH_FALLBACK_USED)


async def _search_into_ledger(
    *,
    query: str,
    purpose: SearchPurpose,
    max_results: int,
    issued_by: str,
    scratch: ResearchScratch,
    search: SearchService,
    now: Clock,
) -> tuple[QueryRecord, list[SourceRecord], bool]:
    """One search registered in the ledger. Returns (record, sources, ok)."""
    try:
        hits, backend, snap_hit = await search.search(query, max_results=max_results)
    except AllBackendsFailed:
        record = _failed_record(query, purpose, issued_by, scratch, "all search backends failed")
        scratch.ledger.register_hits([], record, retrieved_at=now())
        _note_partial(scratch)
        return record, [], False
    record = QueryRecord(
        query=query[:300],
        purpose=purpose,
        backend=backend,
        result_count=len(hits),
        issued_by=issued_by,  # type: ignore[arg-type]
        round=scratch.round,
        snapshot_hit=snap_hit if search.mode != "off" else None,
    )
    sources = scratch.ledger.register_hits(hits, record, retrieved_at=now())
    _note_backend(scratch, search, backend, snap_hit)
    _note_partial(scratch)
    return record, sources, True


def _failed_record(
    query: str, purpose: SearchPurpose, issued_by: str, scratch: ResearchScratch, error: str
) -> QueryRecord:
    return QueryRecord(
        query=query[:300],
        purpose=purpose,
        backend=None,
        result_count=0,
        issued_by=issued_by,  # type: ignore[arg-type]
        round=scratch.round,
        error=error[:200],
    )


def _results_content(record: QueryRecord, sources: Sequence[SourceRecord]) -> str:
    # DESIGN §8.2 — {"query","backend","results":[…], "new": n}
    payload = {
        "query": record.query,
        "backend": record.backend.value if record.backend is not None else None,
        "results": [
            {
                "source_id": s.source_id,
                "title": neutralise_tags(s.title),
                "domain": s.domain,
                "credibility": s.credibility_score,
                "tier": s.credibility_tier,
                "published": _published(s),
                "snippet": neutralise_tags(s.snippet[:RESULT_SNIPPET_CHARS]),
            }
            for s in sources
        ],
        "new": len(record.new_source_ids),
    }
    return json.dumps(payload, ensure_ascii=False)


# DESIGN §8.2 — web_search tool. `now` is an additive test seam (amendment WP2-1).
def make_web_search_tool(
    search: SearchService, settings: Settings, *, now: Clock | None = None
) -> Tool[WebSearchArgs]:
    clock = now or _utc_now

    async def handler(args: WebSearchArgs, ctx: ToolContext) -> ToolOutput:
        scratch = _scratch(ctx)
        if args.purpose == SearchPurpose.ADJUDICATION and scratch.issued_by != "conflict_auditor":
            raise ToolValidationError(
                "purpose 'adjudication' is reserved for the conflict auditor; "
                "use direct, official, counter, context or followup"
            )
        key = (" ".join(args.query.lower().split()), args.purpose.value)
        cached = scratch.search_cache.get(key)
        if cached is not None:  # §0 AUDIT-AGT-F-15 — no budget, no backend call
            payload = {"note": "already searched; results unchanged", **json.loads(cached)}
            return ToolOutput(
                content=json.dumps(payload, ensure_ascii=False), summary="repeat search (cached)"
            )
        if scratch.searches_used >= scratch.max_searches:
            raise ToolValidationError(
                f"search limit reached ({scratch.max_searches} searches); "
                "work with the sources already found and call your submit tool"
            )
        scratch.searches_used += 1
        record, sources, ok = await _search_into_ledger(
            query=args.query,
            purpose=args.purpose,
            max_results=args.max_results,
            issued_by=scratch.issued_by,
            scratch=scratch,
            search=search,
            now=clock,
        )
        if not ok:
            return ToolOutput(content=SEARCH_UNAVAILABLE, is_error=True, summary="search unavailable")
        backend = record.backend.value if record.backend is not None else "none"
        content = _results_content(record, sources)
        scratch.search_cache[key] = content
        return ToolOutput(
            content=content,
            summary=f"{record.result_count} results ({len(record.new_source_ids)} new) via {backend}",
        )

    return Tool(
        name=WEB_SEARCH_TOOL_NAME,
        description=(
            "Search the web. Results are registered in the evidence ledger and returned with source ids "
            "(S1, S2, ...), domain, pre-computed credibility (0-10), tier, publication date and a "
            "snippet. Purposes: direct, official, counter (evidence that could prove the claim wrong), "
            "context (denominators, base rates, longer time windows, comparison groups), followup, and "
            "adjudication (conflict auditor only)."
        ),
        args_model=WebSearchArgs,
        handler=handler,
        timeout_s=settings.search_timeout_s * max(1, len(search.backends)) + 2.0,
    )


def _fetch_content(src: SourceRecord) -> str:
    # DESIGN §8.2 — {"source_id","domain","status","text"}; failed fetch → the search snippet.
    text = src.page_window if src.fetch_status == FetchStatus.OK and src.page_window else src.snippet
    return json.dumps(
        {
            "source_id": src.source_id,
            "domain": src.domain,
            "status": src.fetch_status.value,
            "text": neutralise_tags(text),
        },
        ensure_ascii=False,
    )


# DESIGN §8.2 — fetch_page tool: ledger ids only; cached windows are free; max_fetches enforced.
def make_fetch_page_tool(fetcher: PageFetcher, settings: Settings) -> Tool[FetchPageArgs]:
    async def handler(args: FetchPageArgs, ctx: ToolContext) -> ToolOutput:
        scratch = _scratch(ctx)
        src = scratch.ledger.get(args.source_id)
        if src is None:
            raise ToolValidationError(
                f"unknown source id {args.source_id}; fetch_page only accepts ids already in the "
                "ledger (from web_search results or the source listing)"
            )
        if src.fetch_status != FetchStatus.NOT_FETCHED:
            return ToolOutput(
                content=_fetch_content(src), summary=f"cached {src.fetch_status.value} ({src.domain})"
            )
        if scratch.fetches_used >= scratch.max_fetches:
            raise ToolValidationError(
                f"fetch limit reached ({scratch.max_fetches} pages); use the snippets you already have"
            )
        scratch.fetches_used += 1
        status, window = await fetcher.fetch_window(src.url, scratch.claim.text)
        src = scratch.ledger.update_fetch(src.source_id, status, window)
        if status == FetchStatus.SNAPSHOT_MISS:
            scratch.add_degradation(Degradation.SNAPSHOT_MISS)
        if status == FetchStatus.OK and window is not None:
            summary = f"fetched {len(window)} chars ({src.domain})"
        else:
            summary = f"{status.value} ({src.domain})"
        return ToolOutput(content=_fetch_content(src), summary=summary)

    return Tool(
        name=FETCH_PAGE_TOOL_NAME,
        description=(
            "Read the claim-relevant passage of a page already in the evidence ledger, by source id "
            "(e.g. S3). Use it only when a snippet is ambiguous. URLs are not accepted. If the page "
            "cannot be read, the search snippet is returned with its status."
        ),
        args_model=FetchPageArgs,
        handler=handler,
        timeout_s=settings.fetch_timeout_s + 2.0,
        trace_preview=_fetch_trace_preview,
    )


# DESIGN §7.3, §0 wp7.6 (WP5 Q4) — label agent fetch chips with the ledger domain immediately
def _fetch_trace_preview(args: Mapping[str, Any], scratch: Any) -> dict[str, Any]:
    sid = args.get("source_id")
    ledger = getattr(scratch, "ledger", None)
    if not isinstance(sid, str) or ledger is None:
        return {}
    src = ledger.get(sid)
    return {"domain": src.domain} if src is not None else {}


# ---------------------------------------------------------------------------
# Deterministic steps run by the orchestrator
# ---------------------------------------------------------------------------


# DESIGN §11.3 — v1 `_fallback_queries` templates (exact), with purposes.
def seed_queries(claim: Claim) -> list[tuple[str, SearchPurpose]]:
    return [
        (claim.text[:120], SearchPurpose.DIRECT),
        (f"{claim.text[:80]} official statistics", SearchPurpose.OFFICIAL),
        (f"{claim.text[:80]} criticism OR conflicting evidence OR debate", SearchPurpose.COUNTER),
    ]


def _emit_call(trace: TraceEmitter, stage: Stage, claim_id: str, call_id: str, tool: str,
               preview: dict[str, object]) -> None:  # fmt: skip
    trace.emit(
        TraceEventType.TOOL_CALL,
        stage=stage,
        claim_id=claim_id,
        data=ToolCallData(tool=tool, call_id=call_id, args_preview=dict(preview)),
    )


def _emit_result(trace: TraceEmitter, stage: Stage, claim_id: str, call_id: str, tool: str, ok: bool,
                 summary: str, started: float) -> None:  # fmt: skip
    trace.emit(
        TraceEventType.TOOL_RESULT,
        stage=stage,
        claim_id=claim_id,
        data=ToolResultData(
            tool=tool,
            call_id=call_id,
            ok=ok,
            summary=summary[:160],
            latency_ms=int((time.monotonic() - started) * 1000),
        ),
    )


# DESIGN §11.3 — round 1 seed searches: three v1 templates, concurrent, within
# SEARCH_STAGE_BUDGET_S; completed results are kept, pending ones cancelled and recorded as
# failed queries (L-18). Ledger registration happens in template order, so ids are stable.
# `now` is an additive test seam (amendment WP2-1).
async def run_seed_searches(
    claim: Claim,
    scratch: ResearchScratch,
    search: SearchService,
    settings: Settings,
    trace: TraceEmitter,
    *,
    now: Clock | None = None,
) -> None:
    if not settings.seed_queries:
        return
    clock = now or _utc_now
    templates = seed_queries(claim)
    max_results = settings.search_results_per_query
    started = time.monotonic()
    for i, (query, purpose) in enumerate(templates, start=1):
        _emit_call(trace, Stage.RESEARCH, claim.id, f"seed-{i}", WEB_SEARCH_TOOL_NAME,
                   {"query": query, "purpose": purpose.value})  # fmt: skip
    tasks = [asyncio.ensure_future(search.search(query, max_results=max_results)) for query, _ in templates]
    _done, pending = await asyncio.wait(tasks, timeout=settings.search_stage_budget_s)
    for task in pending:
        task.cancel()
    if pending:
        await asyncio.gather(*pending, return_exceptions=True)

    for i, ((query, purpose), task) in enumerate(zip(templates, tasks, strict=True), start=1):
        call_id = f"seed-{i}"
        outcome: tuple[list[SearchHit], SearchBackendName, bool] | None = None
        error = "seed search timed out"
        if task.done() and not task.cancelled():
            exc = task.exception()
            if exc is None:
                outcome = task.result()
            elif isinstance(exc, AllBackendsFailed):
                error = "all search backends failed"
            else:
                error = "search error"
        if outcome is None:
            record = _failed_record(query, purpose, "seed", scratch, error)
            scratch.ledger.register_hits([], record, retrieved_at=clock())
            _note_partial(scratch)
            _emit_result(
                trace, Stage.RESEARCH, claim.id, call_id, WEB_SEARCH_TOOL_NAME, False, error, started
            )
            continue
        hits, backend, snap_hit = outcome
        record = QueryRecord(
            query=query[:300],
            purpose=purpose,
            backend=backend,
            result_count=len(hits),
            issued_by="seed",
            round=scratch.round,
            snapshot_hit=snap_hit if search.mode != "off" else None,
        )
        scratch.ledger.register_hits(hits, record, retrieved_at=clock())
        _note_backend(scratch, search, backend, snap_hit)
        _note_partial(scratch)
        _emit_result(
            trace, Stage.RESEARCH, claim.id, call_id, WEB_SEARCH_TOOL_NAME, True,
            f"{len(hits)} results ({len(record.new_source_ids)} new) via {backend.value}", started,
        )  # fmt: skip


# DESIGN §11.4 — fetch the selected, not-yet-fetched sources concurrently (≤ 6 at a time)
# within FETCH_STAGE_BUDGET_S; pending fetches are cancelled and stay NOT_FETCHED. Returns
# FETCH_PARTIAL when any selected source is not OK afterwards (F9/F10), and SNAPSHOT_MISS when
# any selected fetch missed the snapshot (F26).
async def prefetch_windows(
    claim: Claim,
    source_ids: list[str],
    ledger: EvidenceLedger,
    fetcher: PageFetcher,
    settings: Settings,
    trace: TraceEmitter,
) -> list[Degradation]:
    selected = [sid for sid in dict.fromkeys(source_ids) if ledger.get(sid) is not None]
    targets = [sid for sid in selected if ledger.get(sid).fetch_status == FetchStatus.NOT_FETCHED]  # type: ignore[union-attr]
    sem = asyncio.Semaphore(PREFETCH_CONCURRENCY)

    async def one(sid: str) -> None:
        src = ledger.get(sid)
        assert src is not None  # noqa: S101 — filtered above
        async with sem:
            started = time.monotonic()
            _emit_call(trace, Stage.FETCH, claim.id, f"prefetch-{sid}", FETCH_PAGE_TOOL_NAME,
                       {"source_id": sid, "domain": src.domain})  # fmt: skip
            status, window = await fetcher.fetch_window(src.url, claim.text)
            ledger.update_fetch(sid, status, window)
            summary = (
                f"fetched {len(window)} chars ({src.domain})"
                if status == FetchStatus.OK and window is not None
                else f"{status.value} ({src.domain})"
            )
            _emit_result(trace, Stage.FETCH, claim.id, f"prefetch-{sid}", FETCH_PAGE_TOOL_NAME,
                         status == FetchStatus.OK, summary, started)  # fmt: skip

    if targets:
        tasks = [asyncio.ensure_future(one(sid)) for sid in targets]
        _done, pending = await asyncio.wait(tasks, timeout=settings.fetch_stage_budget_s)
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        for task in _done:
            if not task.cancelled():
                task.exception()  # retrieve so asyncio does not warn; fetch_window never raises

    flags: list[Degradation] = []
    statuses = [ledger.get(sid).fetch_status for sid in selected]  # type: ignore[union-attr]
    if any(s != FetchStatus.OK for s in statuses):
        flags.append(Degradation.FETCH_PARTIAL)
    if any(s == FetchStatus.SNAPSHOT_MISS for s in statuses):
        flags.append(Degradation.SNAPSHOT_MISS)
    return flags
