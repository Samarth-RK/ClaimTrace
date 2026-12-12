"""IT-ORC-01..16 — orchestrator end to end (DESIGN §10, §16), no network."""

import asyncio
from typing import Any

import pytest
from wp3_orc_helpers import (
    CLAIMS,
    TEXT,
    FakeSearch,
    analyse,
    cross,
    default_hits,
    error_step,
    extract,
    happy_claim,
    make_deps,
    request_research,
    research,
    settings,
    step,
    trace,
    verdict,
)

from claimtrace_agent.models.common import (
    AgentName,
    ErrorFlag,
    RequestErrorCode,
    Verdict,
    VerdictBasis,
)
from claimtrace_agent.models.domain import (
    Claim,
    EvidenceBundle,
    RequestFailure,
    SearchHit,
    VerificationResult,
)
from claimtrace_agent.models.trace import TraceEventType
from claimtrace_agent.orchestrator.pipeline import frozen_bundle_key, run_verification
from claimtrace_agent.providers.base import ChatRequest, ChatResponse, ProviderError, ProviderErrorKind
from claimtrace_agent.providers.scripted import ScriptedProvider

URL = "https://example.org/article"
DOWN = ProviderError(ProviderErrorKind.UNAVAILABLE, "down")


async def run(
    settings_factory: Any,
    provider: ScriptedProvider,
    *,
    text: str = TEXT,
    search: FakeSearch | None = None,
    **kw: Any,
) -> tuple[VerificationResult | RequestFailure, Any, FakeSearch]:
    overrides = kw.pop("settings", {})
    search = search or FakeSearch()
    deps = make_deps(settings(settings_factory, **overrides), provider, search=search)
    tr = trace()
    result = await run_verification(text, URL, deps=deps, trace=tr, **kw)
    return result, tr, search


def ok(result: Any) -> VerificationResult:
    assert isinstance(result, VerificationResult), result
    return result


def agent_requests(
    provider: ScriptedProvider, agent: AgentName, claim_id: str | None = None
) -> list[ChatRequest]:
    return [
        r
        for r in provider.requests
        if r.metadata.agent == agent and (claim_id is None or r.metadata.claim_id == claim_id)
    ]


def types(tr: Any) -> list[TraceEventType]:
    return [e.type for e in tr.events]


async def test_it_orc_01_happy_path_two_claims(settings_factory: Any) -> None:
    provider = ScriptedProvider([extract("c1", "c2"), *happy_claim("c1"), *happy_claim("c2"), cross()])
    result, tr, _ = await run(settings_factory, provider)
    res = ok(result)
    VerificationResult.model_validate(res.model_dump(mode="json"))
    assert [v.claim_id for v in res.verdicts] == ["c1", "c2"]
    assert all(v.verdict == Verdict.VERIFIED and v.error_flag is None for v in res.verdicts)
    assert provider.remaining == []
    seen = types(tr)
    assert seen[0] == TraceEventType.RUN_STARTED and seen[-1] == TraceEventType.RUN_FINISHED
    assert seen.index(TraceEventType.CLAIMS_EXTRACTED) < seen.index(TraceEventType.CLAIM_VERDICT)
    assert [e.seq for e in tr.events] == sorted(e.seq for e in tr.events)
    summary = res.trace
    assert summary.llm_calls == seen.count(TraceEventType.LLM_CALL) == len(provider.requests)
    tool_results = [
        e for e in tr.events if e.type == TraceEventType.TOOL_RESULT and not e.data.get("skipped", False)
    ]
    assert summary.tool_calls == len(tool_results)
    assert summary.event_count == len(tr.events) - 1  # run_finished is emitted after the summary


async def test_it_orc_02_cross_claim_gate(settings_factory: Any) -> None:
    provider = ScriptedProvider([extract("c1"), *happy_claim("c1")])
    result, _, _ = await run(settings_factory, provider)
    ok(result)
    assert agent_requests(provider, AgentName.CROSS_CLAIM_AUDITOR) == []

    provider = ScriptedProvider([extract("c1", "c2"), *happy_claim("c1"), *happy_claim("c2"), cross()])
    result, _, _ = await run(settings_factory, provider)
    assert len(agent_requests(provider, AgentName.CROSS_CLAIM_AUDITOR)) == 1


async def test_it_orc_03_judge_requested_research_round_two(settings_factory: Any) -> None:
    round2_search = step(
        AgentName.RESEARCHER,
        "c1",
        "web_search",
        {"query": "Country Z banned timber lifted", "purpose": "counter"},
    )
    provider = ScriptedProvider(
        [
            extract("c1"),
            research("c1"),
            analyse("c1"),
            request_research("c1"),
            round2_search,
            research("c1", ["S1", "S2", "S3", "S4", "S5"]),
            analyse("c1", ["S1", "S2", "S3", "S4", "S5"]),
            verdict("c1"),
        ]
    )
    result, tr, _ = await run(settings_factory, provider)
    v = ok(result).verdicts[0]
    assert v.research_rounds == 2 and v.verdict == Verdict.VERIFIED
    assert provider.remaining == []
    requested = [e for e in tr.events if e.type == TraceEventType.RESEARCH_REQUESTED]
    assert len(requested) == 1 and requested[0].data["granted"] is True
    judges = agent_requests(provider, AgentName.VERDICT_JUDGE)
    assert [t.name for t in judges[0].tools] == ["submit_verdict", "request_more_research"]
    assert [t.name for t in judges[-1].tools] == ["submit_verdict"]


async def test_it_orc_04_auto_reresearch_then_fast_path(settings_factory: Any) -> None:
    def one_source(query: str) -> list[SearchHit]:
        return default_hits(query)[:1] if "official" not in query and "criticism" not in query else []

    provider = ScriptedProvider(
        [
            extract("c1"),
            research("c1", ["S1"]),
            analyse("c1", ["S1"]),
            research("c1", ["S1"]),
            analyse("c1", ["S1"]),
        ]
    )
    result, tr, _ = await run(settings_factory, provider, search=FakeSearch(one_source))
    v = ok(result).verdicts[0]
    assert v.research_rounds == 2
    assert v.verdict == Verdict.UNVERIFIABLE and v.verdict_basis == VerdictBasis.INSUFFICIENT_EVIDENCE
    assert agent_requests(provider, AgentName.VERDICT_JUDGE) == []
    assert any(
        e.type == TraceEventType.RESEARCH_REQUESTED and e.data["target"] == "authoritative" for e in tr.events
    )


async def test_it_orc_05_source_error_isolated(settings_factory: Any) -> None:
    provider = ScriptedProvider(
        [extract("c1", "c2"), *happy_claim("c1"), *error_step(AgentName.RESEARCHER, "c2", DOWN, times=6)]
    )
    result, _, _ = await run(settings_factory, provider, search=FakeSearch(fail_for={"c2"}))
    v1, v2 = ok(result).verdicts
    assert v1.verdict == Verdict.VERIFIED and v1.error_flag is None
    assert v2.verdict == Verdict.UNVERIFIABLE and v2.error_flag == ErrorFlag.SOURCE_ERROR
    assert agent_requests(provider, AgentName.CROSS_CLAIM_AUDITOR) == []  # only one claim has sources


async def test_it_orc_06_judge_provider_failure(settings_factory: Any) -> None:
    provider = ScriptedProvider(
        [
            extract("c1"),
            research("c1"),
            analyse("c1"),
            *error_step(AgentName.VERDICT_JUDGE, "c1", DOWN, times=6),
        ]
    )
    result, _, _ = await run(settings_factory, provider)
    v = ok(result).verdicts[0]
    assert v.verdict == Verdict.UNVERIFIABLE and v.verdict_basis == VerdictBasis.SYSTEM_ERROR
    assert v.error_flag == ErrorFlag.LLM_UNAVAILABLE
    assert v.confidence_source == "deterministic"
    assert v.advisory_verdict is not None


async def test_it_orc_07_parse_vs_validation_exhaustion(settings_factory: Any) -> None:
    malformed = ProviderError(ProviderErrorKind.MALFORMED_TOOL_CALL, "bad json")
    invalid = [verdict("c2", key_source_ids=["S9"]) for _ in range(4)]
    provider = ScriptedProvider(
        [
            extract("c1", "c2"),
            research("c1"),
            analyse("c1"),
            research("c2"),
            analyse("c2"),
            cross(),
            *error_step(AgentName.VERDICT_JUDGE, "c1", malformed, times=4),
            *invalid,
        ]
    )
    result, _, _ = await run(settings_factory, provider)
    v1, v2 = ok(result).verdicts
    assert v1.error_flag == ErrorFlag.LLM_PARSE_ERROR
    assert v2.error_flag == ErrorFlag.LLM_VALIDATION_ERROR
    assert v1.verdict == v2.verdict == Verdict.UNVERIFIABLE


async def test_it_orc_08_per_claim_hard_timeout(settings_factory: Any) -> None:
    provider = ScriptedProvider(
        [extract("c1", "c2"), *happy_claim("c1"), research("c2", delay_s=3.0), analyse("c2"), verdict("c2")]
    )
    result, _, _ = await run(settings_factory, provider, settings={"claim_hard_timeout_s": 1.0})
    v1, v2 = ok(result).verdicts
    assert v1.verdict == Verdict.VERIFIED and v1.error_flag is None
    assert v2.error_flag == ErrorFlag.TIMEOUT and v2.verdict == Verdict.UNVERIFIABLE


async def test_it_orc_09_analyst_failure_still_assembles(settings_factory: Any) -> None:
    unverifiable = verdict(
        "c1",
        verdict="UNVERIFIABLE",
        verdict_basis="insufficient_evidence",
        reasoning="No source took a position on the claim.",
        key_source_ids=[],
    )
    provider = ScriptedProvider(
        [
            extract("c1"),
            research("c1"),
            *error_step(AgentName.EVIDENCE_ANALYST, "c1", DOWN, times=6),
            unverifiable,
        ]
    )
    result, _, _ = await run(settings_factory, provider)
    v = ok(result).verdicts[0]
    assert "analysis_defaulted" in v.degradations
    assert v.verdict == Verdict.UNVERIFIABLE and v.error_flag is None


async def test_it_orc_10_budget_exhaustion_no_exception(settings_factory: Any) -> None:
    provider = ScriptedProvider([extract("c1"), *happy_claim("c1")])
    result, _, _ = await run(settings_factory, provider, settings={"max_llm_calls_per_request": 3})
    v = ok(result).verdicts[0]
    assert len(provider.requests) <= 3
    assert v.verdict == Verdict.UNVERIFIABLE


async def test_it_orc_11_extractor_failures(settings_factory: Any) -> None:
    provider = ScriptedProvider(error_step(AgentName.CLAIM_EXTRACTOR, None, DOWN, times=6))
    result, tr, _ = await run(settings_factory, provider)
    assert isinstance(result, RequestFailure) and result.code == RequestErrorCode.LLM_UNAVAILABLE
    assert types(tr)[-1] == TraceEventType.RUN_ERROR

    provider = ScriptedProvider([step(AgentName.CLAIM_EXTRACTOR, None, "submit_claims", {"claims": []})])
    result, _, _ = await run(settings_factory, provider)
    assert isinstance(result, RequestFailure) and result.code == RequestErrorCode.NO_CLAIMS


async def test_it_orc_12_non_english_zero_provider_calls(settings_factory: Any) -> None:
    provider = ScriptedProvider([])
    french = (
        "Le gouvernement du pays a annoncé hier une nouvelle loi sur les forêts et les exportations "
        "de bois, qui entrera en vigueur au printemps prochain selon le ministre."
    )
    result, _, search = await run(settings_factory, provider, text=french)
    assert isinstance(result, RequestFailure) and result.code == RequestErrorCode.LANGUAGE_NOT_SUPPORTED
    assert provider.requests == [] and search.calls == []


async def test_it_orc_13_verified_floor_end_to_end(settings_factory: Any) -> None:
    def weak_domains(query: str) -> list[SearchHit]:
        return [
            h.model_copy(update={"domain": d, "url": f"https://{d}/{i}"})
            for i, (h, d) in enumerate(
                zip(default_hits(query), ["blog-a.example.net", "blog-b.example.net"], strict=False)
            )
            if "criticism" not in query and "official" not in query
        ]

    provider = ScriptedProvider(
        [
            extract("c1"),
            research("c1", ["S1", "S2"]),
            analyse("c1", ["S1", "S2"]),
            verdict("c1", key_source_ids=["S1"]),
        ]
    )
    result, _, _ = await run(settings_factory, provider, search=FakeSearch(weak_domains))
    v = ok(result).verdicts[0]
    assert v.floor_applied is True and v.verdict == Verdict.UNVERIFIABLE
    assert v.rule_agrees is not None and v.advisory_verdict is not None
    chain = v.reasoning_chain
    for field in (
        "step_extraction",
        "step_retrieval",
        "step_ranking",
        "step_context",
        "step_metrics",
        "step_verdict",
    ):
        assert getattr(chain, field), field


async def test_it_orc_14_cancellation_leaves_no_tasks(settings_factory: Any) -> None:
    provider = ScriptedProvider([extract("c1", "c2"), research("c1", delay_s=30), research("c2", delay_s=30)])
    deps = make_deps(settings(settings_factory), provider)
    before = asyncio.all_tasks()
    task = asyncio.create_task(run_verification(TEXT, URL, deps=deps, trace=trace()))
    for _ in range(50):
        await asyncio.sleep(0.01)
        if len(agent_requests(provider, AgentName.RESEARCHER)) == 2:
            break
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.sleep(0)
    assert {t for t in asyncio.all_tasks() if not t.done()} - before == set()


async def test_it_orc_15_frozen_bundles_skip_research(settings_factory: Any) -> None:
    captured: dict[str, EvidenceBundle] = {}

    def sink(claim: Claim, bundle: EvidenceBundle) -> None:
        captured[frozen_bundle_key(claim.text)] = bundle

    provider = ScriptedProvider([extract("c1"), *happy_claim("c1")])
    result, _, _ = await run(settings_factory, provider, bundle_sink=sink)
    ok(result)
    key = frozen_bundle_key(CLAIMS["c1"])
    assert list(captured) == [key] and len(key) == 16
    assert len(captured[key].sources) == 4

    provider = ScriptedProvider([extract("c1"), analyse("c1"), verdict("c1")])
    calls: list[str] = []
    result, _, search = await run(
        settings_factory, provider, frozen_bundles=captured, bundle_sink=lambda c, b: calls.append(c.id)
    )
    v = ok(result).verdicts[0]
    assert v.verdict == Verdict.VERIFIED
    assert search.calls == [] and agent_requests(provider, AgentName.RESEARCHER) == []
    assert calls == []  # frozen claims are not handed to the sink


async def test_it_orc_15b_bundle_sink_errors_are_swallowed(settings_factory: Any) -> None:
    def boom(claim: Claim, bundle: EvidenceBundle) -> None:
        raise RuntimeError("sink broke")

    provider = ScriptedProvider([extract("c1"), *happy_claim("c1")])
    result, _, _ = await run(settings_factory, provider, bundle_sink=boom)
    assert ok(result).verdicts[0].verdict == Verdict.VERIFIED


class _Counting(ScriptedProvider):
    def __init__(self, *a: Any, **kw: Any) -> None:
        super().__init__(*a, **kw)
        self.inflight = 0
        self.peak = 0

    async def complete(self, request: ChatRequest) -> ChatResponse:
        if request.metadata.agent != AgentName.RESEARCHER:
            return await super().complete(request)
        self.inflight += 1
        self.peak = max(self.peak, self.inflight)
        try:
            return await super().complete(request)
        finally:
            self.inflight -= 1


@pytest.mark.parametrize("limit", [1, 2])
async def test_it_orc_16_claim_concurrency_respected(settings_factory: Any, limit: int) -> None:
    provider = _Counting(
        [
            extract("c1", "c2"),
            research("c1", delay_s=0.2),
            research("c2", delay_s=0.2),
            analyse("c1"),
            analyse("c2"),
            cross(),
            verdict("c1"),
            verdict("c2"),
        ]
    )
    result, _, _ = await run(settings_factory, provider, settings={"claim_concurrency": limit})
    ok(result)
    assert provider.peak == limit
