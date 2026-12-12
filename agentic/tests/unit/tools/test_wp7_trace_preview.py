"""WP7 — fetch_page tool_call previews carry the ledger domain (DESIGN §7.3, §0 wp7.6; WP5 Q4)."""

from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import BaseModel

from claimtrace_agent.config import Settings
from claimtrace_agent.evidence.ledger import EvidenceLedger, ResearchScratch
from claimtrace_agent.models.common import (
    AgentName,
    ClaimType,
    FetchStatus,
    ModelTier,
    SearchBackendName,
    SearchPurpose,
)
from claimtrace_agent.models.domain import Claim, QueryRecord, SearchHit
from claimtrace_agent.models.trace import TraceEventType
from claimtrace_agent.providers.scripted import ScriptedProvider, ScriptStep, tool_call_response
from claimtrace_agent.runtime import AgentContext, AgentSpec, Tool, ToolContext, ToolOutput, run_agent
from claimtrace_agent.tools.research import make_fetch_page_tool

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 11, 10, 0, tzinfo=UTC)
CLAIM = Claim(
    id="c1",
    text="Country Z has the most electric vehicles of any country in the world.",
    type=ClaimType.OTHER,
    verbatim_span="the most electric vehicles",
    literal_core="Country Z has the most electric vehicles.",
)


class FakeFetcher:
    async def fetch_window(self, url: str, claim_text: str) -> tuple[FetchStatus, str | None]:
        return FetchStatus.OK, "electric vehicles in Country Z window text"


class DoneArgs(BaseModel):
    ok: bool


async def _done(args: DoneArgs, ctx: ToolContext) -> ToolOutput:
    return ToolOutput(content="done", payload=args.ok)


DONE = Tool(name="done", description="finish", args_model=DoneArgs, handler=_done, terminal=True)


def scratch_with_source() -> ResearchScratch:
    scratch = ResearchScratch(claim=CLAIM, ledger=EvidenceLedger("c1"), max_fetches=2)
    hit = SearchHit(
        url="https://data.example.gov/ev",
        title="EV stats",
        snippet="Country Z electric vehicles",
        domain="data.example.gov",
        published_at=NOW,
        position=1,
        backend=SearchBackendName.SERPER,
    )
    record = QueryRecord(
        query="q", purpose=SearchPurpose.DIRECT, backend=SearchBackendName.SERPER, result_count=1,
        issued_by="seed", round=1,
    )  # fmt: skip
    scratch.ledger.register_hits([hit], record, retrieved_at=NOW)
    return scratch


def test_wp7_fetch_trace_preview_function(settings_factory: Callable[..., Settings]) -> None:
    tool = make_fetch_page_tool(FakeFetcher(), settings_factory())  # type: ignore[arg-type]
    assert tool.trace_preview is not None
    scratch = scratch_with_source()
    assert tool.trace_preview({"source_id": "S1"}, scratch) == {"domain": "data.example.gov"}
    assert tool.trace_preview({"source_id": "S9"}, scratch) == {}
    assert tool.trace_preview({"source_id": 3}, scratch) == {}
    assert tool.trace_preview({"source_id": "S1"}, None) == {}


async def test_wp7_runtime_tool_call_event_includes_domain(
    settings_factory: Callable[..., Settings], agent_context_factory: Callable[..., AgentContext]
) -> None:
    fetch = make_fetch_page_tool(FakeFetcher(), settings_factory())  # type: ignore[arg-type]
    provider = ScriptedProvider(
        [
            ScriptStep(response=tool_call_response("fetch_page", {"source_id": "S1"})),
            ScriptStep(response=tool_call_response("done", {"ok": True})),
        ]
    )
    spec: AgentSpec[bool] = AgentSpec(
        name=AgentName.RESEARCHER, system_prompt="t", tools=(fetch, DONE), tier=ModelTier.FAST,
        max_turns=3, timeout_s=5.0, max_output_tokens=256, max_tool_calls=3, final_tool="done",
    )  # fmt: skip
    ctx = agent_context_factory(provider, claim_id="c1", scratch=scratch_with_source())
    result = await run_agent(spec, task="go", ctx=ctx, on_failure=lambda f, c: False)
    assert result.output is True
    calls = [e for e in ctx.trace.events if e.type == TraceEventType.TOOL_CALL]
    assert calls[0].data["args_preview"] == {"source_id": "S1", "domain": "data.example.gov"}


async def test_wp7_broken_trace_preview_never_breaks_the_loop(
    agent_context_factory: Callable[..., AgentContext],
) -> None:
    def boom(args: Mapping[str, Any], scratch: Any) -> Mapping[str, Any]:
        raise RuntimeError("preview failed")

    done = Tool(name="done", description="finish", args_model=DoneArgs, handler=_done, terminal=True,
                trace_preview=boom)  # fmt: skip
    provider = ScriptedProvider([ScriptStep(response=tool_call_response("done", {"ok": True}))])
    spec: AgentSpec[bool] = AgentSpec(
        name=AgentName.RESEARCHER, system_prompt="t", tools=(done,), tier=ModelTier.FAST,
        max_turns=2, timeout_s=5.0, max_output_tokens=256, max_tool_calls=0, final_tool="done",
    )  # fmt: skip
    ctx = agent_context_factory(provider)
    result = await run_agent(spec, task="go", ctx=ctx, on_failure=lambda f, c: False)
    assert result.output is True
