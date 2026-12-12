"""Scenario builder for WP3 orchestrator integration tests (ScriptedProvider + fake search/fetch).

Invented entities only (Country Z timber / trade fair): nothing comes from the golden set.
"""

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from claimtrace_agent.config import Settings
from claimtrace_agent.errors import AllBackendsFailed, SearchError
from claimtrace_agent.models.common import AgentName, FetchStatus, ModelTier, SearchBackendName
from claimtrace_agent.models.domain import SearchHit
from claimtrace_agent.orchestrator.deps import Deps
from claimtrace_agent.providers.registry import ProviderRegistry
from claimtrace_agent.providers.scripted import ScriptedProvider, ScriptStep, tool_call_response
from claimtrace_agent.tracing import TraceEmitter

NOW = datetime(2026, 12, 11, 10, 0, tzinfo=UTC)

CLAIMS = {
    "c1": "Country Z banned the export of raw timber in early spring.",
    "c2": "The capital of Country Z hosted a large trade fair for timber.",
}
TEXT = " ".join(CLAIMS.values())
SLUG = {"c1": "ban", "c2": "fair"}
SNIPPET = {
    "c1": "Officials confirmed that Country Z banned the export of raw timber this spring.",
    "c2": "The capital of Country Z hosted a large trade fair for timber, organisers said.",
}
QUOTE = {
    "c1": "Country Z banned the export of raw timber",
    "c2": "hosted a large trade fair for timber",
}


def _claim_of(query: str) -> str:
    return "c1" if "banned" in query else "c2"


def default_hits(query: str) -> list[SearchHit]:
    """direct → S1,S2; official → S3; counter → S4 (ids per claim ledger)."""
    cid = _claim_of(query)
    if "criticism" in query:
        domains = ["critic.example.edu"]
    elif "official statistics" in query:
        domains = ["agency.example.gov"]
    elif "lifted" in query:
        domains = ["review.example.gov"]
    else:
        domains = ["stats.example.gov", "data.example.gov"]
    return [
        SearchHit(
            url=f"https://{d}/{SLUG[cid]}",
            title=f"{d} on the {SLUG[cid]}",
            snippet=SNIPPET[cid],
            domain=d,
            position=i + 1,
            backend=SearchBackendName.SERPER,
        )
        for i, d in enumerate(domains)
    ]


class _Backend:
    name = SearchBackendName.SERPER


class FakeSearch:
    mode = "off"

    def __init__(
        self,
        results: Callable[[str], list[SearchHit]] = default_hits,
        *,
        fail_for: set[str] | None = None,
    ) -> None:
        self.results = results
        self.fail_for = fail_for or set()
        self.calls: list[str] = []
        self.backends = [_Backend()]

    @property
    def primary_backend(self) -> SearchBackendName:
        return SearchBackendName.SERPER

    async def search(
        self, query: str, *, max_results: int
    ) -> tuple[list[SearchHit], SearchBackendName, bool]:
        self.calls.append(query)
        if _claim_of(query) in self.fail_for:
            raise AllBackendsFailed([SearchError(SearchBackendName.SERPER, "unavailable", "down")])
        return self.results(query)[:max_results], SearchBackendName.SERPER, False

    async def aclose(self) -> None:
        return None


class FakeFetcher:
    def __init__(self) -> None:
        self.calls: list[str] = []

    async def fetch_window(self, url: str, claim_text: str) -> tuple[FetchStatus, str | None]:
        self.calls.append(url)
        return FetchStatus.FAILED, None


def settings(settings_factory: Callable[..., Settings], **overrides: Any) -> Settings:
    base: dict[str, Any] = {
        "llm_provider_fast": "scripted",
        "llm_provider_smart": "scripted",
        "reresearch_min_seconds_left": 0.0,
        "judge_min_seconds_left": 0.0,
    }
    base.update(overrides)
    return settings_factory(**base)


def make_deps(
    s: Settings,
    provider: ScriptedProvider,
    *,
    search: FakeSearch | None = None,
    fetcher: FakeFetcher | None = None,
) -> Deps:
    registry = ProviderRegistry(s)
    registry.set_provider(ModelTier.FAST, provider)
    registry.set_provider(ModelTier.SMART, provider)
    return Deps(
        settings=s,
        registry=registry,
        search=search or FakeSearch(),  # type: ignore[arg-type]
        fetcher=fetcher or FakeFetcher(),  # type: ignore[arg-type]
        clock=lambda: NOW,
    )


def trace() -> TraceEmitter:
    return TraceEmitter("req-it", now=lambda: NOW)


# ---- scripted steps ------------------------------------------------------------------------------


def step(
    agent: AgentName, claim_id: str | None, tool: str, args: dict[str, Any], *, delay_s: float = 0.0
) -> ScriptStep:
    return ScriptStep(
        match_agent=agent, match_claim_id=claim_id, response=tool_call_response(tool, args), delay_s=delay_s
    )


def extract(*claim_ids: str) -> ScriptStep:
    items = [
        {
            "text": CLAIMS[c],
            "type": "economic",
            "verbatim_span": CLAIMS[c].rstrip("."),
            "literal_core": CLAIMS[c],
            "implied_conclusion": None,
            "checkability_hint": "checkable",
        }
        for c in claim_ids
    ]
    return step(AgentName.CLAIM_EXTRACTOR, None, "submit_claims", {"claims": items})


def research(cid: str, ids: list[str] | None = None, *, delay_s: float = 0.0) -> ScriptStep:
    args = {
        "selected_source_ids": ids or ["S1", "S2", "S3", "S4"],
        "counter_evidence_found": False,
        "coverage_notes": "direct, official and counter searches run",
    }
    return step(AgentName.RESEARCHER, cid, "submit_evidence", args, delay_s=delay_s)


def analyse(cid: str, ids: list[str] | None = None) -> ScriptStep:
    ids = ids or ["S1", "S2", "S3", "S4"]
    assessments = [
        {
            "source_id": sid,
            "relevance_score": 8,
            "stance": "SUPPORTING",
            "core_stance": "SUPPORTING",
            "evidence_quote": QUOTE[cid],
            "rationale": "confirms the claim",
        }
        for sid in ids
    ]
    context = {
        "present": False,
        "archetype": None,
        "severity": 0.0,
        "missing_context": None,
        "grounding_source_ids": [],
    }
    return step(
        AgentName.EVIDENCE_ANALYST, cid, "submit_assessment", {"assessments": assessments, "context": context}
    )


def verdict(cid: str, **kw: Any) -> ScriptStep:
    args: dict[str, Any] = {
        "verdict": "VERIFIED",
        "verdict_basis": "evidence_supports",
        "checkability": "checkable",
        "confidence": 0.9,
        "reasoning": "Official sources [S1] and [S3] confirm the claim directly.",
        "missing_context": None,
        "key_source_ids": ["S1", "S3"],
    }
    args.update(kw)
    return step(AgentName.VERDICT_JUDGE, cid, "submit_verdict", args)


def request_research(cid: str) -> ScriptStep:
    args = {
        "target": "counter",
        "missing": "no source tested whether the ban was later lifted",
        "suggested_queries": ["Country Z timber ban lifted"],
    }
    return step(AgentName.VERDICT_JUDGE, cid, "request_more_research", args)


def cross(pairs: list[dict[str, Any]] | None = None) -> ScriptStep:
    return step(AgentName.CROSS_CLAIM_AUDITOR, None, "submit_cross_conflicts", {"pairs": pairs or []})


def happy_claim(cid: str) -> list[ScriptStep]:
    return [research(cid), analyse(cid), verdict(cid)]


def error_step(agent: AgentName, cid: str | None, error: Any, *, times: int = 1) -> list[ScriptStep]:
    return [ScriptStep(match_agent=agent, match_claim_id=cid, error=error) for _ in range(times)]
