"""Agent environment (DESIGN §8.0): AgentEnv, tier_for, and the AgentRunSummary helper."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol

from claimtrace_agent.config import Settings
from claimtrace_agent.models.common import AgentName, FetchStatus, ModelTier, SearchBackendName
from claimtrace_agent.models.domain import SearchHit
from claimtrace_agent.models.trace import AgentRunSummary
from claimtrace_agent.providers.base import ChatProvider
from claimtrace_agent.providers.registry import ProviderRegistry
from claimtrace_agent.runtime.agent import AgentContext, AgentResult, AgentRunStatus
from claimtrace_agent.runtime.budget import RequestBudget
from claimtrace_agent.runtime.tool import Tool
from claimtrace_agent.tracing import TraceEmitter


# WP3 amendment (DESIGN §19 note): `agents-no-search-impl` is a forbidden contract that also
# counts indirect and TYPE_CHECKING imports, and `search.service` / `search.fetch` reach the
# backends and httpx. AgentEnv therefore types these fields structurally; the orchestrator passes
# the real `SearchService` / `PageFetcher`, which satisfy these protocols.
class SearchServiceLike(Protocol):  # DESIGN §11.1 (structural view)
    async def search(
        self, query: str, *, max_results: int
    ) -> tuple[list[SearchHit], SearchBackendName, bool]: ...


class PageFetcherLike(Protocol):  # DESIGN §11.4 (structural view)
    async def fetch_window(self, url: str, claim_text: str) -> tuple[FetchStatus, str | None]: ...


# DESIGN §5.3 — §5.3 default table + AGENT_TIER_* overrides (Settings.agent_tier_map)
def tier_for(agent: AgentName, settings: Settings) -> ModelTier:
    return settings.agent_tier_map()[agent]


@dataclass
class AgentEnv:  # DESIGN §8.0
    request_id: str
    settings: Settings
    registry: ProviderRegistry
    budget: RequestBudget
    trace: TraceEmitter
    search: SearchServiceLike
    fetcher: PageFetcherLike
    # WP3 amendment: the shared research tools (web_search, fetch_page, lookup_source_credibility)
    # are built by the orchestrator from `search` / `fetcher` and injected here, because
    # `tools.research` imports `search.service` (→ backends, httpx), which the
    # `agents-no-search-impl` import contract forbids agents to reach, even indirectly.
    tools: Mapping[str, Tool[Any]] = field(default_factory=dict)

    # DESIGN §8.2 — a shared tool by name (KeyError with a clear message when not injected)
    def tool(self, name: str) -> Tool[Any]:
        try:
            return self.tools[name]
        except KeyError:
            raise KeyError(f"shared tool {name!r} was not injected into AgentEnv.tools") from None

    # DESIGN §8.0 — the provider for an agent's tier (process-wide singleton per tier, L-26);
    # §0 wp8.3 — with an AGENT_MODEL_* override, the tier's provider kind on the override model
    def provider_for(self, agent: AgentName) -> ChatProvider:
        return self.registry.get(tier_for(agent, self.settings), self.settings.agent_model_override(agent))

    # DESIGN §8.0 — provider = registry.get(tier_for(agent)); trace = trace.child(agent, claim_id)
    def context(
        self, *, agent: AgentName, claim_id: str | None, scratch: Any = None, round: int = 1
    ) -> AgentContext:
        return AgentContext(
            request_id=self.request_id,
            claim_id=claim_id,
            provider=self.provider_for(agent),
            budget=self.budget,
            trace=self.trace.child(agent=agent, claim_id=claim_id),
            scratch=scratch,
            round=round,
        )


# DESIGN §7.3 — AgentRunSummary for TraceSummary.agent_runs (no free text)
def run_summary(
    agent: AgentName,
    claim_id: str | None,
    result: AgentResult[Any],
    *,
    model: str,
    round: int = 1,
) -> AgentRunSummary:
    status = {
        AgentRunStatus.COMPLETED: "completed",
        AgentRunStatus.FORCED: "forced",
        AgentRunStatus.DEFAULTED: "defaulted",
    }[result.status]
    return AgentRunSummary(
        agent=agent,
        claim_id=claim_id,
        round=round,
        status=status,  # type: ignore[arg-type]
        turns=result.turns,
        tool_calls=result.tool_calls,
        usage=result.usage,
        duration_ms=result.duration_ms,
        model=model,
        failure_reason=result.failure.reason.value if result.failure else None,
    )
