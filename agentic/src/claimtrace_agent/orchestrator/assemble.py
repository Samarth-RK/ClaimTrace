"""Deterministic verdict assembly (DESIGN §10.4) and TraceSummary (§4.1, §7.3).

This is the only module that builds `ClaimVerdict`s. Ported from v1
`C:\\Claude\\ClaimTrace\\app\\agents\\verdict_synthesizer.py` (Option 2: judge decides, VERIFIED
floor is the only veto, judge failure → UNVERIFIABLE + error flag + deterministic confidence;
`build_error_verdict` rule string "UNVERIFIABLE: pipeline error — <flag>").
"""

from collections.abc import Mapping, Sequence

from claimtrace_agent.deterministic.verdict_rules import apply_verified_floor, calibrated_confidence
from claimtrace_agent.models.common import Degradation, ErrorFlag, SearchPurpose, Verdict, VerdictBasis
from claimtrace_agent.models.domain import (
    ClaimVerdict,
    ConflictPair,
    IntraConflictResult,
    ReasoningChain,
)
from claimtrace_agent.models.llm import Usage
from claimtrace_agent.models.trace import AgentRunSummary, TraceEvent, TraceEventType, TraceSummary
from claimtrace_agent.orchestrator.claim_flow import ClaimState
from claimtrace_agent.pricing import estimate_cost

CONTEXT_GAP_MIN_RISK = 0.3  # DESIGN §9.4 — ClaimVerdict.context_gap shown when context_risk ≥ 0.3


def _retrieval_step(state: ClaimState) -> str:
    queries = state.ledger.queries
    counter = sum(1 for q in queries if q.purpose == SearchPurpose.COUNTER)
    context = sum(1 for q in queries if q.purpose == SearchPurpose.CONTEXT)
    selected = len(state.bundle.sources) if state.bundle is not None else 0
    return (
        f"{len(queries)} searches ({counter} counter, {context} context) over {state.rounds} round(s); "
        f"{len(state.ledger.sources)} sources registered, {selected} selected"
    )


def _context_step(state: ClaimState) -> str:
    c = state.context
    if not c.present or not c.missing_context:
        return "No context gap detected"
    return f"{c.missing_context} (severity {c.severity:.2f}, {'grounded' if c.grounded else 'ungrounded'})"


def _conflict_step(intra: IntraConflictResult, cross: Sequence[ConflictPair]) -> str:
    return (
        f"Intra-conflict: {intra.intra_conflict}, severity={intra.severity:.2f}"
        f"{', audited' if intra.audited else ''}. Cross-conflicts: {len(cross)}"
    )


def _metrics_step(state: ClaimState) -> str:
    m = state.metrics
    if m is None:
        return "Metrics not computed"
    return (
        f"support={m.support_score:.2f}, contradiction={m.contradiction_score:.2f}, "
        f"core_support={m.core_support_score:.2f}, context_risk={m.context_risk:.2f}, "
        f"avg_credibility={m.avg_credibility:.2f}, confidence={m.confidence:.2f}"
    )


# DESIGN §10.4 — one ClaimVerdict per claim
def build_claim_verdict(
    state: ClaimState, *, cross: Sequence[ConflictPair], request_degradations: Sequence[str] = ()
) -> ClaimVerdict:
    claim = state.claim
    intra = state.intra or IntraConflictResult(claim_id=claim.id, audited=False)
    metrics, advisory = state.metrics, state.advisory
    floor_note: str | None = None
    judge_reasoning: str | None = None
    missing_context: str | None = None
    checkability = claim.checkability_hint
    error_flag: ErrorFlag | None = None

    if state.error_flag is not None:
        verdict, basis = Verdict.UNVERIFIABLE, VerdictBasis.SYSTEM_ERROR
        confidence, source = 0.0, "none"
        error_flag = state.error_flag
        verdict_step = (
            f"Pipeline error ({error_flag.value}); no verdict could be reached. Final: UNVERIFIABLE"
        )
    elif state.fast_path or metrics is None:
        verdict, basis = Verdict.UNVERIFIABLE, VerdictBasis.INSUFFICIENT_EVIDENCE
        confidence, source = (metrics.confidence if metrics else 0.0), "deterministic"
        rule = advisory.rule if advisory else "n/a"
        verdict_step = (
            f"Deterministic rule (advisory): {rule}. Fast-path UNVERIFIABLE (insufficient evidence)."
        )
    elif state.judge_decision is None:
        failure = state.judge_failure
        verdict, basis = Verdict.UNVERIFIABLE, VerdictBasis.SYSTEM_ERROR
        confidence, source = metrics.confidence, "deterministic"
        error_flag = failure.error_flag if failure is not None else ErrorFlag.INTERNAL_ERROR
        rule = advisory.rule if advisory else "n/a"
        verdict_step = (
            f"Deterministic rule (advisory): {rule}. "
            f"LLM judge failed ({error_flag.value}). Final: UNVERIFIABLE"
        )
    else:
        d = state.judge_decision
        verdict, floor_note = apply_verified_floor(d.verdict, metrics)
        basis = VerdictBasis.INSUFFICIENT_EVIDENCE if floor_note else d.verdict_basis
        confidence, source = calibrated_confidence(d.confidence, metrics), "calibrated_llm"
        judge_reasoning, missing_context, checkability = d.reasoning, d.missing_context, d.checkability
        rule = advisory.rule if advisory else "n/a"
        verdict_step = (
            f"Deterministic rule (advisory): {rule}. LLM judge: {d.verdict.value}. Final: {verdict.value}"
        )
        if floor_note:
            verdict_step += f" [{floor_note}]"

    if error_flag is not None:
        verdict_rule = f"UNVERIFIABLE: pipeline error — {error_flag.value}"
    else:
        verdict_rule = advisory.rule if advisory else "UNVERIFIABLE: no evidence"
    chain = ReasoningChain(
        step_extraction=f"Claim type: {claim.type.value}. Verbatim span: '{claim.verbatim_span}'",
        step_retrieval=_retrieval_step(state),
        step_ranking=(
            f"Top {len(state.top)} sources by composite score. "
            f"Avg credibility: {metrics.avg_credibility if metrics else 0.0:.2f}"
        ),
        step_context=_context_step(state),
        step_conflict=_conflict_step(intra, cross),
        step_metrics=_metrics_step(state),
        step_verdict=verdict_step,
        arbiter_note=intra.adjudication_note,
    )
    context_gap = (
        state.context.missing_context
        if metrics is not None and metrics.context_risk >= CONTEXT_GAP_MIN_RISK
        else None
    )
    degradations = list(dict.fromkeys([*state.degradations, *request_degradations]))
    return ClaimVerdict(
        claim_id=claim.id,
        claim_text=claim.text,
        verdict=verdict,
        confidence=round(max(0.0, min(1.0, confidence)), 2),
        verdict_rule=verdict_rule[:400],
        reasoning_chain=chain,
        sources=state.top[:5],
        context_gap=context_gap,
        error_flag=error_flag,
        claim_type=claim.type,
        verdict_basis=basis,
        checkability=checkability,
        advisory_verdict=advisory.verdict if advisory else None,
        rule_agrees=(verdict == advisory.verdict) if advisory else None,
        floor_applied=floor_note is not None,
        confidence_source=source,  # type: ignore[arg-type]
        judge_reasoning=judge_reasoning,
        missing_context=missing_context,
        literal_core=claim.literal_core,  # §0 wp7.5
        implied_conclusion=claim.implied_conclusion,
        metrics=metrics,
        context=state.context if state.assessment is not None else None,
        intra_conflict=state.intra,
        queries=list(state.ledger.queries),
        research_rounds=state.rounds,
        degradations=degradations,
        consistency_warnings=list(state.consistency_warnings),
    )


_DEGRADATION_VALUES = frozenset(d.value for d in Degradation)


# §0 AUDIT-COR-M-2 — an agent cancelled from outside (per-claim stage deadline, cross-claim
# wait_for) never returns an AgentResult, but run_agent still emits agent_finished with
# failure_reason "cancelled". Those runs are summarised from the events so TraceSummary is complete.
def cancelled_runs(events: Sequence[TraceEvent]) -> list[AgentRunSummary]:
    started: dict[tuple[str | None, str | None], list[TraceEvent]] = {}
    out: list[AgentRunSummary] = []
    for e in events:
        key = (e.agent.value if e.agent else None, e.claim_id)
        if e.type == TraceEventType.AGENT_STARTED:
            started.setdefault(key, []).append(e)
        elif e.type == TraceEventType.AGENT_FINISHED:
            begin = started.get(key, [])
            first = begin.pop(0) if begin else None
            if e.agent is None or e.data.get("failure_reason") != "cancelled":
                continue
            out.append(
                AgentRunSummary(
                    agent=e.agent,
                    claim_id=e.claim_id,
                    round=int(first.data.get("round", 1)) if first else 1,
                    status="defaulted",
                    turns=int(e.data.get("turns", 0)),
                    tool_calls=int(e.data.get("tool_calls", 0)),
                    usage=Usage.model_validate(e.data.get("usage", {})),
                    duration_ms=int(e.data.get("duration_ms", 0)),
                    model=str(first.data.get("model", "")) if first else "",
                    failure_reason="cancelled",
                )
            )
    return out


# DESIGN §4.1 — totals are derived from the events so they always equal the sum of the events
def build_trace_summary(
    events: Sequence[TraceEvent], agent_runs: Sequence[AgentRunSummary], models: Mapping[str, str]
) -> TraceSummary:
    usage = Usage()
    cost = 0.0
    llm_calls = 0
    tool_calls = 0
    degradations: list[str] = []
    for e in events:
        if e.type == TraceEventType.LLM_CALL:
            llm_calls += 1
            call_usage = Usage.model_validate(e.data.get("usage", {}))
            usage = usage + call_usage
            cost += estimate_cost(call_usage, str(e.data.get("model", "")))
        elif e.type == TraceEventType.TOOL_RESULT and not e.data.get("skipped", False):
            tool_calls += 1
        elif e.type == TraceEventType.DEGRADATION:
            # §0 AUDIT-COR-L-5 — only Degradation values; ErrorFlags live on the verdicts
            flag = str(e.data.get("flag", ""))
            if flag in _DEGRADATION_VALUES and flag not in degradations:
                degradations.append(flag)
    return TraceSummary(
        llm_calls=llm_calls,
        tool_calls=tool_calls,
        usage=usage,
        estimated_cost_usd=round(cost, 6),
        agent_runs=list(agent_runs),
        event_count=len(events),
        degradations=degradations,
        models=dict(models),
    )
