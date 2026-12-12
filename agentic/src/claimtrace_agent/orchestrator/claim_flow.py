"""Per-claim flow (DESIGN §10.2 T3/T5, §10.3): research → fetch → filter → analyse → score →
ground → conflict audit, the bounded re-research loop, and judgement.

Deterministic supervision only: agents return outputs, this module owns all claim state (§6.5
rule 4). Every step degrades instead of raising (L-19); the caller turns TimeoutError from the
per-claim deadline into `error_flag=timeout` (F21).
"""

import dataclasses
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal, cast

from claimtrace_agent.agents.analyst import default_assessment, run_analyst
from claimtrace_agent.agents.conflict_auditor import run_conflict_auditor
from claimtrace_agent.agents.env import AgentEnv, run_summary
from claimtrace_agent.agents.judge import JudgeInput, JudgeOutput, run_judge
from claimtrace_agent.agents.researcher import is_source_error, run_researcher
from claimtrace_agent.deterministic.metrics import compute_metrics, intra_conflict_gate, with_grounding
from claimtrace_agent.deterministic.scoring import build_scored_sources
from claimtrace_agent.deterministic.selection import filter_and_cap, select_top
from claimtrace_agent.deterministic.verdict_rules import advisory_verdict, should_fast_path
from claimtrace_agent.evidence.ledger import EvidenceLedger, ResearchScratch
from claimtrace_agent.models.common import (
    AgentName,
    Degradation,
    ErrorFlag,
    FetchStatus,
    Stage,
)
from claimtrace_agent.models.domain import (
    AdvisoryVerdict,
    Claim,
    ConflictPair,
    ContextAssessment,
    EvidenceAssessment,
    EvidenceBundle,
    EvidenceMetrics,
    IntraConflictResult,
    JudgeDecision,
    ResearchRequest,
    ScoredSource,
    SourceRecord,
)
from claimtrace_agent.models.trace import (
    AgentRunSummary,
    DegradationData,
    ResearchRequestedData,
    SourcesSelectedData,
    StageData,
    TraceEventType,
)
from claimtrace_agent.runtime.agent import AgentFailure, AgentResult, AgentRunStatus
from claimtrace_agent.search.fetch import PageFetcher
from claimtrace_agent.search.service import SearchService
from claimtrace_agent.tools.research import prefetch_windows, run_seed_searches
from claimtrace_agent.tracing import TraceEmitter

logger = logging.getLogger(__name__)

CONFLICT_MAX_SEARCHES = 2  # DESIGN §8.4
CONFLICT_MAX_FETCHES = 2
AUTO_RERESEARCH_MISSING = "Fewer than two credible sources were found."  # DESIGN §10.2 T3.h
RESEARCH_DENIED_NOTE = (
    "Additional research was not available (time or budget). Decide with the current evidence."
)
COERCED_PREFIX = "coerced:"


@dataclass
class ClaimState:  # DESIGN §10.2
    claim: Claim
    ledger: EvidenceLedger
    rounds: int = 1
    bundle: EvidenceBundle | None = None
    candidates: list[SourceRecord] = field(default_factory=list)
    assessment: EvidenceAssessment | None = None
    scored: list[ScoredSource] = field(default_factory=list)
    top: list[ScoredSource] = field(default_factory=list)
    context: ContextAssessment = field(default_factory=lambda: ContextAssessment(present=False))
    intra: IntraConflictResult | None = None
    degradations: list[str] = field(default_factory=list)
    error_flag: ErrorFlag | None = None
    agent_runs: list[AgentRunSummary] = field(default_factory=list)
    judge_result: AgentResult[JudgeOutput] | None = None
    # WP3 additions (internal bookkeeping; never serialised as-is)
    frozen: bool = False
    dropped_low_credibility: int = 0
    consistency_warnings: list[str] = field(default_factory=list)
    metrics: EvidenceMetrics | None = None
    advisory: AdvisoryVerdict | None = None
    fast_path: bool = False
    judge_decision: JudgeDecision | None = None
    judge_failure: AgentFailure | None = None
    prior_request: ResearchRequest | None = None
    trace: TraceEmitter | None = None

    @property
    def coverage_notes(self) -> str:
        return self.bundle.coverage_notes if self.bundle is not None else ""


# ---- helpers ---------------------------------------------------------------------------------


def _trace(env: AgentEnv, state: ClaimState, stage: Stage | None = None) -> TraceEmitter:
    base = state.trace or env.trace.child(claim_id=state.claim.id)
    return base.child(stage=stage) if stage is not None else base


def _env_for(env: AgentEnv, state: ClaimState, stage: Stage) -> AgentEnv:
    # DESIGN §6.7 — agents' events carry the claim id and the stage
    return dataclasses.replace(env, trace=_trace(env, state, stage))


# DESIGN §10.5 — non-fatal degradation: recorded once on the claim and emitted as a trace event
def add_degradation(env: AgentEnv, state: ClaimState, flag: Degradation, detail: str = "") -> None:
    if flag.value in state.degradations:
        return
    state.degradations.append(flag.value)
    _trace(env, state).emit(TraceEventType.DEGRADATION, data=DegradationData(flag=flag, detail=detail[:200]))


# DESIGN §10.5 — fatal per-claim flag (the claim's verdict becomes UNVERIFIABLE / system_error)
def set_error(env: AgentEnv, state: ClaimState, flag: ErrorFlag, detail: str = "") -> None:
    if state.error_flag is not None:
        return
    state.error_flag = flag
    _trace(env, state).emit(TraceEventType.DEGRADATION, data=DegradationData(flag=flag, detail=detail[:200]))


def _record_warnings(env: AgentEnv, state: ClaimState, warnings: list[str]) -> None:
    # DESIGN §10.5 F13/F19 — relaxed rules become `consistency_warning`; plain coercions do not
    state.consistency_warnings.extend(warnings)
    if any(not w.startswith(COERCED_PREFIX) for w in warnings):
        add_degradation(env, state, Degradation.CONSISTENCY_WARNING)


def _record_run(
    env: AgentEnv, state: ClaimState, agent: AgentName, result: AgentResult[Any], round_: int
) -> None:
    state.agent_runs.append(
        run_summary(agent, state.claim.id, result, model=env.provider_for(agent).model, round=round_)
    )


StageStatus = Literal["started", "ok", "partial", "failed", "skipped"]


def _stage(
    env: AgentEnv, state: ClaimState, stage: Stage, status: StageStatus, *, duration_ms: int | None = None
) -> None:
    event = TraceEventType.STAGE_STARTED if status == "started" else TraceEventType.STAGE_FINISHED
    _trace(env, state, stage).emit(event, data=StageData(stage=stage, status=status, duration_ms=duration_ms))


# DESIGN §10.3 — re-research policy (auto or judge-requested; at most one round 2 per claim)
def reresearch_allowed(
    env: AgentEnv, state: ClaimState, time_left: Callable[[], float] | None = None
) -> bool:
    budget = env.budget
    left = budget.seconds_left() if time_left is None else min(budget.seconds_left(), time_left())
    return (
        env.settings.max_reresearch_per_claim >= 1
        and state.rounds < 2
        and not state.frozen
        and left >= env.settings.reresearch_min_seconds_left
        and not budget.near_exhaustion
    )


# §0 AUDIT-COR-H-1 / F23 — never start a judge call that cannot finish before the claim's stage
# deadline or the request deadline (its tokens would be paid for and the answer discarded).
def _no_time_for_judge(env: AgentEnv, state: ClaimState, time_left: Callable[[], float] | None) -> bool:
    left = env.budget.seconds_left() if time_left is None else min(env.budget.seconds_left(), time_left())
    if left > 0 and left >= env.settings.judge_min_seconds_left:
        return False
    set_error(env, state, ErrorFlag.TIMEOUT, "not enough time left for judgement")
    return True


# ---- T3.a research -------------------------------------------------------------------------------


# DESIGN §10.2 T3.a — seed searches (round 1) + Researcher; partial bundle on failure (F8)
async def research(env: AgentEnv, state: ClaimState, *, round: int, request: ResearchRequest | None) -> None:
    settings = env.settings
    state.rounds = round
    if state.frozen:  # IT-ORC-15 — level-2 freeze: the bundle is given, no search, no researcher
        return
    stage = Stage.RESEARCH if round == 1 else Stage.RE_RESEARCH
    renv = _env_for(env, state, stage)
    _stage(env, state, stage, "started")
    scratch = ResearchScratch(
        claim=state.claim,
        ledger=state.ledger,
        round=round,
        issued_by="researcher",
        max_searches=settings.researcher_max_searches,
        max_fetches=settings.researcher_max_fetches,
    )
    try:
        if round == 1 and settings.seed_queries:
            await run_seed_searches(
                state.claim, scratch, cast(SearchService, env.search), settings, renv.trace
            )
        result = await run_researcher(renv, state.claim, scratch, round=round, request=request)
    except BaseException:
        # §0 AUDIT-COR-M-2 — every stage_started gets a stage_finished, even when cancelled
        _stage(env, state, stage, "failed")
        raise
    _record_run(env, state, AgentName.RESEARCHER, result, round)
    _record_warnings(env, state, result.consistency_warnings)
    bundle = result.output
    for flag in (*scratch.degradations, *bundle.degradations):
        add_degradation(env, state, flag)
    if result.status == AgentRunStatus.DEFAULTED:
        add_degradation(
            env, state, Degradation.RESEARCH_DEFAULTED, result.failure.reason.value if result.failure else ""
        )
    if bundle.error_flag == ErrorFlag.SOURCE_ERROR or (not bundle.sources and is_source_error(state.ledger)):
        set_error(env, state, ErrorFlag.SOURCE_ERROR, "every search backend failed")
    state.bundle = bundle
    _stage(
        env,
        state,
        stage,
        "ok" if result.status != AgentRunStatus.DEFAULTED else "partial",
        duration_ms=result.duration_ms,
    )


# ---- T3.b-g evidence pass ------------------------------------------------------------------------


def _current_sources(state: ClaimState) -> list[SourceRecord]:
    # the ledger holds the fetched windows; the bundle holds copies taken before the fetch
    assert state.bundle is not None  # noqa: S101 — callers check
    out: list[SourceRecord] = []
    for s in state.bundle.sources:
        rec = state.ledger.get(s.source_id)
        out.append(rec if rec is not None else s)
    return out


# DESIGN §10.2 T3.b — page fetch + window extraction for selected sources not yet fetched (F9)
async def fetch_stage(env: AgentEnv, state: ClaimState) -> None:
    if state.frozen or state.bundle is None:
        return
    sources = _current_sources(state)
    if not any(s.fetch_status == FetchStatus.NOT_FETCHED for s in sources):
        return
    fenv = _env_for(env, state, Stage.FETCH)
    fetcher = cast(PageFetcher, env.fetcher)  # the orchestrator builds AgentEnv with the real fetcher
    # all selected ids: prefetch skips fetched ones and reports FETCH_PARTIAL over the selection
    ids = [s.source_id for s in sources]
    flags = await prefetch_windows(state.claim, ids, state.ledger, fetcher, env.settings, fenv.trace)
    for flag in flags:
        add_degradation(env, state, flag)


# DESIGN §10.2 T3.c — credibility filter + cap; emits sources_selected
def select_candidates(env: AgentEnv, state: ClaimState) -> None:
    sources = _current_sources(state) if state.bundle is not None else []
    candidates, dropped = filter_and_cap(sources, max_assessed=env.settings.max_sources_assessed)
    state.candidates = candidates
    state.dropped_low_credibility = dropped
    _trace(env, state, Stage.RESEARCH).emit(
        TraceEventType.SOURCES_SELECTED,
        data=SourcesSelectedData(
            round=state.rounds,
            source_ids=[s.source_id for s in candidates],
            domains=[s.domain for s in candidates],
            counter_evidence_found=bool(state.bundle and state.bundle.counter_evidence_found),
            dropped_low_credibility=dropped,
        ),
    )


# DESIGN §10.2 T3.d-f — Analyst, scoring + top-5, grounding (F12, F13)
async def analyse_and_score(env: AgentEnv, state: ClaimState, now: Callable[[], datetime]) -> None:
    claim, candidates = state.claim, state.candidates
    if candidates:
        aenv = _env_for(env, state, Stage.ANALYSIS)
        result = await run_analyst(aenv, claim, candidates, round=state.rounds)
        _record_run(env, state, AgentName.EVIDENCE_ANALYST, result, state.rounds)
        _record_warnings(env, state, result.consistency_warnings)
        if result.status == AgentRunStatus.DEFAULTED:
            add_degradation(
                env,
                state,
                Degradation.ANALYSIS_DEFAULTED,
                result.failure.reason.value if result.failure else "",
            )
        assessment = result.output
    else:
        assessment = default_assessment(claim, [])
    state.assessment = assessment
    state.scored = build_scored_sources(claim, candidates, assessment, now=now())
    state.top = select_top(state.scored)
    state.context = with_grounding(assessment.context, {s.source_id for s in candidates})


# DESIGN §10.2 T3.g — deterministic gate (D-3), then the ConflictAuditor (F14)
async def audit_conflict(env: AgentEnv, state: ClaimState) -> None:
    claim = state.claim
    if not intra_conflict_gate(state.top):
        state.intra = IntraConflictResult(claim_id=claim.id, audited=False)
        return
    cenv = _env_for(env, state, Stage.CONFLICT_AUDIT)
    scratch = ResearchScratch(
        claim=claim,
        ledger=state.ledger,
        round=state.rounds,
        issued_by="conflict_auditor",
        max_searches=0 if state.frozen else CONFLICT_MAX_SEARCHES,
        max_fetches=0 if state.frozen else CONFLICT_MAX_FETCHES,
    )
    result = await run_conflict_auditor(cenv, claim, state.top, scratch, round=state.rounds)
    _record_run(env, state, AgentName.CONFLICT_AUDITOR, result, state.rounds)
    _record_warnings(env, state, result.consistency_warnings)
    for flag in scratch.degradations:
        add_degradation(env, state, flag)
    if result.status == AgentRunStatus.DEFAULTED:
        add_degradation(
            env,
            state,
            Degradation.CONFLICT_AUDIT_DEFAULTED,
            result.failure.reason.value if result.failure else "",
        )
    state.intra = result.output


# DESIGN §10.2 T3.b-g
async def evidence_pass(env: AgentEnv, state: ClaimState, now: Callable[[], datetime]) -> None:
    await fetch_stage(env, state)
    select_candidates(env, state)
    await analyse_and_score(env, state, now)
    await audit_conflict(env, state)


# DESIGN §10.2 T3 — research round 1, evidence pass, and the auto re-research (F11)
async def run_claim_research(env: AgentEnv, state: ClaimState, now: Callable[[], datetime]) -> None:
    await research(env, state, round=1, request=None)
    if state.error_flag is not None:
        return
    await evidence_pass(env, state, now)
    if len(state.top) < 2 and state.rounds == 1 and reresearch_allowed(env, state):
        request = ResearchRequest(
            target="authoritative",
            missing=AUTO_RERESEARCH_MISSING,
            suggested_queries=[state.claim.literal_core[:120]],
        )
        _emit_research_requested(env, state, request, granted=True, round_=2)
        await research(env, state, round=2, request=request)
        if state.error_flag is None:
            await evidence_pass(env, state, now)


# ---- T5 judgement --------------------------------------------------------------------------------


def _emit_research_requested(
    env: AgentEnv, state: ClaimState, request: ResearchRequest, *, granted: bool, round_: int
) -> None:
    _trace(env, state, Stage.JUDGEMENT).emit(
        TraceEventType.RESEARCH_REQUESTED,
        data=ResearchRequestedData(
            round=round_,
            target=request.target,
            missing=request.missing[:300],
            suggested_queries=list(request.suggested_queries),
            granted=granted,
        ),
    )


# DESIGN §10.2 T5 — metrics + advisory for the current evidence
def compute_state_metrics(state: ClaimState, cross: list[ConflictPair]) -> None:
    intra = state.intra or IntraConflictResult(claim_id=state.claim.id, audited=False)
    state.metrics = compute_metrics(state.claim, state.top, state.context, intra, cross)
    state.advisory = advisory_verdict(state.metrics)


def _judge_input(state: ClaimState, cross: list[ConflictPair], *, note: str | None = None) -> JudgeInput:
    assert state.metrics is not None and state.advisory is not None  # noqa: S101 — set just before
    windows = {s.source_id: (s.page_window or s.snippet) for s in state.candidates}
    return JudgeInput(
        claim=state.claim,
        top=state.top,
        metrics=state.metrics,
        advisory=state.advisory,
        context=state.context,
        intra=state.intra or IntraConflictResult(claim_id=state.claim.id, audited=False),
        cross=cross,
        research_round=state.rounds,
        coverage_notes=state.coverage_notes,
        prior_request=state.prior_request,
        windows=windows,
        research_note=note,
    )


async def _call_judge(
    env: AgentEnv,
    state: ClaimState,
    cross: list[ConflictPair],
    *,
    allow_research: bool,
    note: str | None = None,
) -> AgentResult[JudgeOutput]:
    jenv = _env_for(env, state, Stage.JUDGEMENT)
    result = await run_judge(jenv, _judge_input(state, cross, note=note), allow_research=allow_research)
    _record_run(env, state, AgentName.VERDICT_JUDGE, result, state.rounds)
    return result


def _finish_judgement(env: AgentEnv, state: ClaimState, result: AgentResult[JudgeOutput]) -> None:
    state.judge_result = result
    out = result.output
    if isinstance(out, JudgeDecision):
        state.judge_decision = out
        _record_warnings(env, state, result.consistency_warnings)
        if result.status == AgentRunStatus.FORCED:
            add_degradation(env, state, Degradation.JUDGE_FORCED)
        return
    # defaulted (None) — or, defensively, a research request where none was offered
    state.judge_failure = result.failure or AgentFailure.model_validate(
        {
            "reason": "validation_exhausted",
            "detail": "no verdict submitted",
            "error_flag": "llm_validation_error",
        }
    )


# DESIGN §10.2 T5 + §10.3 — fast path, judge, optional judge-requested round 2, judge again
async def judge_claim(
    env: AgentEnv,
    state: ClaimState,
    cross: list[ConflictPair],
    now: Callable[[], datetime],
    *,
    time_left: Callable[[], float] | None = None,
) -> None:
    if state.error_flag is not None:
        return
    compute_state_metrics(state, cross)
    assert state.metrics is not None  # noqa: S101
    if should_fast_path(state.metrics):
        state.fast_path = True
        return
    if _no_time_for_judge(env, state, time_left):  # F23
        return
    result = await _call_judge(env, state, cross, allow_research=reresearch_allowed(env, state, time_left))
    if isinstance(result.output, ResearchRequest):
        request = result.output
        if reresearch_allowed(env, state, time_left):
            _emit_research_requested(env, state, request, granted=True, round_=2)
            state.prior_request = request
            await research(env, state, round=2, request=request)
            if state.error_flag is not None:
                return
            await evidence_pass(env, state, now)
            # cross-claim conflicts are NOT recomputed (§10.2 T5)
            compute_state_metrics(state, cross)
            if should_fast_path(state.metrics):
                state.fast_path = True
                return
            if _no_time_for_judge(env, state, time_left):
                return
            result = await _call_judge(env, state, cross, allow_research=False)
        else:  # F25 — denied at grant time
            _emit_research_requested(env, state, request, granted=False, round_=2)
            add_degradation(env, state, Degradation.RE_RESEARCH_SKIPPED)
            if _no_time_for_judge(env, state, time_left):
                return
            result = await _call_judge(env, state, cross, allow_research=False, note=RESEARCH_DENIED_NOTE)
    _finish_judgement(env, state, result)
