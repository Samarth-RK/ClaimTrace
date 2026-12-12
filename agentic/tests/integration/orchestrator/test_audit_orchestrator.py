"""Audit remediation — orchestrator (CORRECTNESS H-1, M-2, M-3, L-3, L-4, L-5).

Every test runs on the yielding ScriptedProvider (AUDIT-COR-M-4), so asyncio timeouts can fire.
"""

from collections import Counter
from typing import Any

from wp3_orc_helpers import (
    QUOTE,
    TEXT,
    FakeSearch,
    analyse,
    cross,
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

from claimtrace_agent.models.common import AgentName, Degradation, ErrorFlag, Verdict, VerdictBasis
from claimtrace_agent.models.domain import RequestFailure, VerificationResult
from claimtrace_agent.models.llm import StopReason
from claimtrace_agent.models.trace import TraceEvent, TraceEventType
from claimtrace_agent.orchestrator.pipeline import run_verification
from claimtrace_agent.providers.base import ChatResponse, ProviderError, ProviderErrorKind
from claimtrace_agent.providers.scripted import ScriptedProvider, ScriptStep, text_response

URL = "https://example.org/article"
DOWN = ProviderError(ProviderErrorKind.UNAVAILABLE, "down")


async def _run(
    settings_factory: Any, provider: ScriptedProvider, *, text: str = TEXT, **overrides: Any
) -> tuple[VerificationResult, list[TraceEvent]]:
    deps = make_deps(settings(settings_factory, **overrides), provider, search=FakeSearch())
    tr = trace()
    result = await run_verification(text, URL, deps=deps, trace=tr)
    assert isinstance(result, VerificationResult), result
    return result, list(tr.events)


def _judge_requests(provider: ScriptedProvider, cid: str) -> int:
    return sum(
        1
        for r in provider.requests
        if r.metadata.agent == AgentName.VERDICT_JUDGE and r.metadata.claim_id == cid
    )


def assert_trace_balanced(events: list[TraceEvent]) -> None:
    """AUDIT-COR-M-2 invariant: every agent_started has an agent_finished; every tool_call a tool_result."""
    started = Counter((e.agent, e.claim_id) for e in events if e.type == TraceEventType.AGENT_STARTED)
    finished = Counter((e.agent, e.claim_id) for e in events if e.type == TraceEventType.AGENT_FINISHED)
    assert started == finished, f"unmatched agents: started={dict(started)} finished={dict(finished)}"
    calls = {e.data["call_id"] for e in events if e.type == TraceEventType.TOOL_CALL}
    results = {e.data["call_id"] for e in events if e.type == TraceEventType.TOOL_RESULT}
    assert calls <= results, f"tool calls without results: {calls - results}"
    s_started = Counter(
        (e.data["stage"], e.claim_id) for e in events if e.type == TraceEventType.STAGE_STARTED
    )
    s_finished = Counter(
        (e.data["stage"], e.claim_id) for e in events if e.type == TraceEventType.STAGE_FINISHED
    )
    assert s_started == s_finished, f"unmatched stages: {s_started - s_finished} / {s_finished - s_started}"


# ---------------------------------------------------------------- H-1 / M-2


async def test_audit_cor_h1_slow_sibling_does_not_starve_fast_claims_judge(settings_factory: Any) -> None:
    v1 = verdict("c1")
    v1.delay_s = 0.05  # any real I/O inside the judge call
    provider = ScriptedProvider(
        [extract("c1", "c2"), research("c1"), analyse("c1"), v1, research("c2", delay_s=3.0)]
    )
    result, events = await _run(settings_factory, provider, claim_hard_timeout_s=1.0)
    c1, c2 = result.verdicts
    assert c1.error_flag is None and c1.verdict == Verdict.VERIFIED
    assert c2.error_flag == ErrorFlag.TIMEOUT and c2.verdict == Verdict.UNVERIFIABLE
    assert _judge_requests(provider, "c1") == 1
    assert_trace_balanced(events)  # AUDIT-COR-M-2: the cancelled researcher still finishes in the trace


async def test_audit_cor_h1_queued_claims_clock_starts_at_the_semaphore(settings_factory: Any) -> None:
    # concurrency 1: c2 waits ~0.6 s for c1 to finish research; its own clock starts afterwards
    provider = ScriptedProvider(
        [
            extract("c1", "c2"),
            research("c1", delay_s=0.6),
            analyse("c1"),
            research("c2"),
            analyse("c2"),
            cross(),
            verdict("c1"),
            verdict("c2"),
        ]
    )
    result, events = await _run(settings_factory, provider, claim_hard_timeout_s=1.0, claim_concurrency=1)
    assert [v.error_flag for v in result.verdicts] == [None, None]
    assert_trace_balanced(events)


async def test_audit_cor_m2_timed_out_agent_is_accounted(settings_factory: Any) -> None:
    provider = ScriptedProvider([extract("c1"), research("c1", delay_s=3.0)])
    result, events = await _run(settings_factory, provider, claim_hard_timeout_s=0.5)
    assert result.verdicts[0].error_flag == ErrorFlag.TIMEOUT
    assert_trace_balanced(events)
    fin = [e for e in events if e.type == TraceEventType.AGENT_FINISHED and e.agent == AgentName.RESEARCHER]
    assert (
        fin
        and fin[0].data["status"] == "defaulted"
        and fin[0].data["failure_reason"] in ("timeout", "cancelled")
    )
    runs = [r for r in result.trace.agent_runs if r.agent == AgentName.RESEARCHER]
    assert runs and runs[0].status == "defaulted"
    # the reserved, in-flight call is counted
    assert result.trace.llm_calls >= 2
    # AUDIT-COR-L-5: the summary's degradations hold only Degradation values
    assert all(d in {x.value for x in Degradation} for d in result.trace.degradations)


# ---------------------------------------------------------------- M-3 failure matrix


def _mixed_analysis(cid: str) -> ScriptStep:
    """S1,S2 support; S3,S4 contradict the literal core — a real disagreement on the fact."""
    rows = [
        ("S1", "SUPPORTING"),
        ("S2", "SUPPORTING"),
        ("S3", "CONTRADICTING"),
        ("S4", "CONTRADICTING"),
    ]
    assessments = [
        {
            "source_id": sid,
            "relevance_score": 8,
            "stance": st,
            "core_stance": st,
            "evidence_quote": QUOTE[cid],
            "rationale": "takes a side on the fact",
        }
        for sid, st in rows
    ]
    ctx = {
        "present": False,
        "archetype": None,
        "severity": 0.0,
        "missing_context": None,
        "grounding_source_ids": [],
    }
    return step(
        AgentName.EVIDENCE_ANALYST, cid, "submit_assessment", {"assessments": assessments, "context": ctx}
    )


async def test_audit_cor_m3_f14_conflict_audit_defaulted(settings_factory: Any) -> None:
    disputed = verdict(
        "c1",
        verdict="DISPUTED",
        verdict_basis="evidence_split",
        reasoning="Credible sources [S1] and [S3] disagree on whether the ban happened.",
        key_source_ids=["S1", "S3"],
    )
    provider = ScriptedProvider(
        [
            extract("c1"),
            research("c1"),
            _mixed_analysis("c1"),
            *error_step(AgentName.CONFLICT_AUDITOR, "c1", DOWN, times=8),
            disputed,
        ]
    )
    result, events = await _run(settings_factory, provider)
    v = result.verdicts[0]
    assert Degradation.CONFLICT_AUDIT_DEFAULTED.value in v.degradations
    assert v.error_flag is None
    assert v.metrics.intra_conflict_severity == 0.0  # §18 default: audited, no conflict asserted
    assert_trace_balanced(events)


async def test_audit_cor_m3_f15_cross_claim_failed_on_every_verdict(settings_factory: Any) -> None:
    provider = ScriptedProvider(
        [
            extract("c1", "c2"),
            *happy_claim("c1")[:2],
            *happy_claim("c2")[:2],
            *error_step(AgentName.CROSS_CLAIM_AUDITOR, None, DOWN, times=8),
            verdict("c1"),
            verdict("c2"),
        ]
    )
    result, events = await _run(settings_factory, provider)
    for v in result.verdicts:
        assert Degradation.CROSS_CLAIM_FAILED.value in v.degradations
    assert Degradation.CROSS_CLAIM_FAILED.value in result.trace.degradations
    assert_trace_balanced(events)


async def test_audit_cor_m3_f19_judge_forced(settings_factory: Any) -> None:
    chatter = [
        ScriptStep(
            match_agent=AgentName.VERDICT_JUDGE,
            match_claim_id="c1",
            response=text_response("Thinking about it."),
        )
    ] * 2
    provider = ScriptedProvider([extract("c1"), research("c1"), analyse("c1"), *chatter, verdict("c1")])
    result, events = await _run(settings_factory, provider)
    v = result.verdicts[0]
    assert Degradation.JUDGE_FORCED.value in v.degradations
    assert v.verdict == Verdict.VERIFIED and v.error_flag is None
    judge = [r for r in result.trace.agent_runs if r.agent == AgentName.VERDICT_JUDGE]
    assert judge[-1].status == "forced"
    assert_trace_balanced(events)


async def test_audit_cor_m3_f20_judge_refusal_end_to_end(settings_factory: Any) -> None:
    refusal = ChatResponse(stop_reason=StopReason.REFUSAL, provider="scripted", model="scripted-1")
    provider = ScriptedProvider(
        [extract("c1"), research("c1"), analyse("c1")]
        + [ScriptStep(match_agent=AgentName.VERDICT_JUDGE, match_claim_id="c1", response=refusal)] * 4
    )
    result, events = await _run(settings_factory, provider)
    v = result.verdicts[0]
    assert v.verdict == Verdict.UNVERIFIABLE and v.verdict_basis == VerdictBasis.SYSTEM_ERROR
    assert v.error_flag == ErrorFlag.LLM_REFUSAL
    assert v.confidence_source == "deterministic"
    assert_trace_balanced(events)


async def test_audit_cor_m3_f22_budget_exhausted_flag(settings_factory: Any) -> None:
    provider = ScriptedProvider([extract("c1"), *happy_claim("c1")])
    result, events = await _run(settings_factory, provider, max_llm_calls_per_request=3)
    v = result.verdicts[0]
    assert v.verdict == Verdict.UNVERIFIABLE
    assert v.error_flag == ErrorFlag.BUDGET_EXHAUSTED
    assert v.confidence_source == "deterministic"
    judge = [r for r in result.trace.agent_runs if r.agent == AgentName.VERDICT_JUDGE]
    assert judge and judge[-1].status == "defaulted" and judge[-1].failure_reason == "budget_exhausted"
    assert len(provider.requests) <= 3
    assert_trace_balanced(events)


async def test_audit_cor_m3_f23_no_judge_call_without_time_to_finish(settings_factory: Any) -> None:
    provider = ScriptedProvider([extract("c1"), research("c1", delay_s=0.7), analyse("c1"), verdict("c1")])
    result, events = await _run(
        settings_factory,
        provider,
        request_timeout_s=1.0,
        claim_hard_timeout_s=1.0,
        judge_min_seconds_left=0.5,
    )
    v = result.verdicts[0]
    assert v.error_flag == ErrorFlag.TIMEOUT and v.verdict == Verdict.UNVERIFIABLE
    assert _judge_requests(provider, "c1") == 0  # never pay for a judge call that cannot finish
    assert_trace_balanced(events)


async def test_audit_cor_m3_f25_reresearch_denied_at_grant(settings_factory: Any) -> None:
    ask = request_research("c1")
    ask.delay_s = 0.7
    provider = ScriptedProvider([extract("c1"), research("c1"), analyse("c1"), ask, verdict("c1")])
    result, events = await _run(
        settings_factory,
        provider,
        request_timeout_s=60.0,
        claim_hard_timeout_s=60.0,
        reresearch_min_seconds_left=59.5,
    )
    v = result.verdicts[0]
    assert Degradation.RE_RESEARCH_SKIPPED.value in v.degradations
    asked = [e for e in events if e.type == TraceEventType.RESEARCH_REQUESTED]
    assert asked and asked[0].data["granted"] is False
    rerun = [r for r in provider.requests if r.metadata.agent == AgentName.VERDICT_JUDGE][-1]
    assert [t.name for t in rerun.tools] == ["submit_verdict"]
    assert v.verdict == Verdict.VERIFIED
    assert_trace_balanced(events)


# ---------------------------------------------------------------- L-3


async def test_audit_cor_l3_cross_claim_timeout_is_traced(settings_factory: Any) -> None:
    slow_cross = cross()
    slow_cross.delay_s = 5.0
    provider = ScriptedProvider(
        [
            extract("c1", "c2"),
            *happy_claim("c1")[:2],
            *happy_claim("c2")[:2],
            slow_cross,
            verdict("c1"),
            verdict("c2"),
        ]
    )
    result, events = await _run(
        settings_factory,
        provider,
        request_timeout_s=1.5,
        claim_hard_timeout_s=1.5,
        judge_min_seconds_left=0.0,
    )
    assert Degradation.CROSS_CLAIM_FAILED.value in result.trace.degradations
    assert any(r.agent == AgentName.CROSS_CLAIM_AUDITOR for r in result.trace.agent_runs)
    assert_trace_balanced(events)


async def test_audit_cor_request_failure_shape_unchanged(settings_factory: Any) -> None:
    provider = ScriptedProvider(error_step(AgentName.CLAIM_EXTRACTOR, None, DOWN, times=6))
    deps = make_deps(settings(settings_factory), provider, search=FakeSearch())
    out = await run_verification(TEXT, URL, deps=deps, trace=trace())
    assert isinstance(out, RequestFailure)


# ---------------------------------------------------------------- AGENTIC F-07


async def test_audit_agt_f07_call_budget_scales_with_claim_count(settings_factory: Any) -> None:
    # 1 claim: cap = base 2 + 1 per claim = 3 → the judge cannot be reserved (extract, research,
    # analyse use 3), although the request-wide ceiling (60) would allow it
    provider = ScriptedProvider([extract("c1"), *happy_claim("c1")])
    result, events = await _run(
        settings_factory, provider, max_llm_calls_per_request=60, llm_calls_base=2, llm_calls_per_claim=1
    )
    assert result.verdicts[0].error_flag == ErrorFlag.BUDGET_EXHAUSTED
    # 2 claims with the default scaling (12 + 10 per claim): all judges run
    provider2 = ScriptedProvider(
        [
            extract("c1", "c2"),
            *happy_claim("c1")[:2],
            *happy_claim("c2")[:2],
            cross(),
            verdict("c1"),
            verdict("c2"),
        ]
    )
    result2, _ = await _run(settings_factory, provider2)
    assert [v.error_flag for v in result2.verdicts] == [None, None]
    assert_trace_balanced(events)
