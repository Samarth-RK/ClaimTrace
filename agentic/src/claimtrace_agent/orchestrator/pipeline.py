"""run_verification (DESIGN §10.1, §10.2): the deterministic supervisor for one request.

Intake gates → ClaimExtractor → per-claim research/analysis/audit (bounded concurrency, per-claim
hard deadline) → barrier → CrossClaimAuditor → per-claim judgement (with the bounded re-research
loop) → deterministic assembly. Replaces v1 `C:\\Claude\\ClaimTrace\\app\\orchestrator.py`
(`run_pipeline` sentinel dicts → typed `RequestFailure`, L-36). Never raises except CancelledError.
"""

import asyncio
import dataclasses
import hashlib
import logging
import time
from collections.abc import Awaitable, Callable, Mapping

from claimtrace_agent.agents.cross_claim_auditor import run_cross_claim_auditor
from claimtrace_agent.agents.env import AgentEnv, run_summary
from claimtrace_agent.agents.extractor import ExtractionOutcome, run_extractor
from claimtrace_agent.deterministic.domains import normalize_host
from claimtrace_agent.deterministic.text import (
    clean_for_llm,
    detect_context_cues,
    is_confidently_non_english,
    normalize_for_match,
    normalize_text,
    prefilter_opinions,
)
from claimtrace_agent.errors import ConfigError
from claimtrace_agent.evidence.ledger import EvidenceLedger
from claimtrace_agent.logging_setup import hash_text
from claimtrace_agent.models.api import VerifyOptions
from claimtrace_agent.models.common import (
    AgentName,
    Degradation,
    ErrorFlag,
    ModelTier,
    RequestErrorCode,
    Stage,
)
from claimtrace_agent.models.domain import (
    Claim,
    ConflictPair,
    EvidenceBundle,
    RequestFailure,
    ScoredSource,
    VerificationResult,
)
from claimtrace_agent.models.trace import (
    AgentRunSummary,
    ClaimBrief,
    ClaimsExtractedData,
    ClaimVerdictData,
    DegradationData,
    RunErrorData,
    RunFinishedData,
    RunStartedData,
    StageData,
    TraceEventType,
)
from claimtrace_agent.orchestrator.assemble import build_claim_verdict, build_trace_summary, cancelled_runs
from claimtrace_agent.orchestrator.claim_flow import ClaimState, judge_claim, run_claim_research, set_error
from claimtrace_agent.orchestrator.deps import Deps, build_research_tools
from claimtrace_agent.prompts.versions import PROMPT_VERSION
from claimtrace_agent.runtime.agent import AgentRunStatus
from claimtrace_agent.runtime.budget import RequestBudget
from claimtrace_agent.tracing import TraceEmitter

logger = logging.getLogger(__name__)

SCHEMA_VERSION = "agentic-1"
DEFAULT_MAX_CLAIMS = 6
# DESIGN §8.1 — extractor failure flag → request-level error code
_EXTRACTION_UNAVAILABLE = {ErrorFlag.LLM_UNAVAILABLE, ErrorFlag.TIMEOUT, ErrorFlag.BUDGET_EXHAUSTED}
_EXTRACTION_NO_CLAIMS = {ErrorFlag.LLM_PARSE_ERROR, ErrorFlag.LLM_VALIDATION_ERROR, ErrorFlag.LLM_REFUSAL}


class _Stop(Exception):
    # internal: a request-level failure decided by the supervisor
    def __init__(self, code: RequestErrorCode, detail: str) -> None:
        super().__init__(code.value)
        self.code = code
        self.detail = detail


BUNDLE_KEY_CHARS = 16  # DESIGN §13.3


# DESIGN §10.1 / §13.3 level 2 — key of `frozen_bundles`: sha256(normalize_for_match(text))[:16]
def frozen_bundle_key(claim_text: str) -> str:
    return hashlib.sha256(normalize_for_match(claim_text).encode("utf-8")).hexdigest()[:BUNDLE_KEY_CHARS]


BundleSink = Callable[[Claim, EvidenceBundle], None]


# DESIGN §8.1 — map an extraction outcome to a request failure (None = proceed)
def extraction_failure(outcome: ExtractionOutcome) -> RequestFailure | None:
    if outcome.failure is not None:
        flag = outcome.failure.error_flag
        if flag in _EXTRACTION_UNAVAILABLE:
            return RequestFailure(
                code=RequestErrorCode.LLM_UNAVAILABLE, detail="The language model is unavailable."
            )
        if flag in _EXTRACTION_NO_CLAIMS:
            return RequestFailure(code=RequestErrorCode.NO_CLAIMS, detail="No checkable claims were found.")
        return RequestFailure(code=RequestErrorCode.INTERNAL_ERROR, detail="Claim extraction failed.")
    if not outcome.claims:
        return RequestFailure(code=RequestErrorCode.NO_CLAIMS, detail="No checkable claims were found.")
    return None


# DESIGN §10.2 T2 — orchestrator helper: deterministic context cues (§12.7) on each claim
def with_context_cues(claims: list[Claim]) -> list[Claim]:
    return [c.model_copy(update={"context_cues": detect_context_cues(c.text)}) for c in claims]


def _models(deps: Deps) -> dict[str, str]:
    # DESIGN §7.3 — {"fast": "<provider>:<model>", "smart": ...}
    out: dict[str, str] = {}
    for tier in ModelTier:
        try:
            p = deps.registry.get(tier)
            out[tier.value] = f"{p.name}:{p.model}"
        except ConfigError:
            out[tier.value] = f"{deps.settings.provider_kind(tier)}:{deps.settings.model_for(tier)}"
    return out


class _Run:
    # DESIGN §10.2 — state of one request
    def __init__(
        self,
        text: str,
        source_url: str,
        deps: Deps,
        trace: TraceEmitter,
        options: VerifyOptions | None,
        frozen: Mapping[str, EvidenceBundle] | None,
        bundle_sink: BundleSink | None = None,
    ) -> None:
        self.bundle_sink = bundle_sink
        self.text = text
        self.source_url = source_url
        self.deps = deps
        self.settings = deps.settings
        self.trace = trace
        self.max_claims = options.max_claims if options is not None else DEFAULT_MAX_CLAIMS
        self.frozen = frozen or {}
        self.start = time.monotonic()
        self.budget = RequestBudget(
            max_llm_calls=self.settings.max_llm_calls_per_request,
            max_total_tokens=self.settings.max_tokens_per_request,
            deadline_monotonic=self.start + self.settings.request_timeout_s,
            warn_fraction=self.settings.budget_warn_fraction,
        )
        self.env = AgentEnv(
            request_id=trace.request_id,
            settings=self.settings,
            registry=deps.registry,
            budget=self.budget,
            trace=trace,
            search=deps.search,
            fetcher=deps.fetcher,
            tools=build_research_tools(deps),
        )
        self.agent_runs: list[AgentRunSummary] = []
        self.models: dict[str, str] = {}
        self.sem = asyncio.Semaphore(max(1, self.settings.claim_concurrency))

    def _stage(
        self, stage: Stage, status: str, started: float | None = None, detail: str | None = None
    ) -> None:
        event = TraceEventType.STAGE_STARTED if status == "started" else TraceEventType.STAGE_FINISHED
        duration = int((time.monotonic() - started) * 1000) if started is not None else None
        self.trace.emit(
            event,
            stage=stage,
            data=StageData(stage=stage, status=status, duration_ms=duration, detail=detail),  # type: ignore[arg-type]
        )

    # T0
    def started(self) -> None:
        sha, length = hash_text(self.text)
        self.models = _models(self.deps)
        self.trace.emit(
            TraceEventType.RUN_STARTED,
            stage=Stage.INTAKE,
            data=RunStartedData(
                text_sha256=sha,
                text_len=length,
                source_host=normalize_host(self.source_url),
                schema_version=SCHEMA_VERSION,
                prompt_version=PROMPT_VERSION,
                models=self.models,
            ),
        )

    # T1 — deterministic intake gates (F1, F2)
    def intake(self) -> str:
        t0 = time.monotonic()
        self._stage(Stage.INTAKE, "started")
        cleaned = clean_for_llm(prefilter_opinions(normalize_text(self.text))).strip()
        if not cleaned:
            self._stage(Stage.INTAKE, "failed", t0)
            raise _Stop(RequestErrorCode.NO_CLAIMS, "The text contains no checkable content.")
        if is_confidently_non_english(cleaned, 0.9):
            self._stage(Stage.INTAKE, "failed", t0)
            raise _Stop(RequestErrorCode.LANGUAGE_NOT_SUPPORTED, "Only English text is supported.")
        self._stage(Stage.INTAKE, "ok", t0)
        return cleaned

    # T2 — extraction (F3, F4)
    async def extract(self, cleaned: str) -> list[Claim]:
        t0 = time.monotonic()
        self._stage(Stage.EXTRACTION, "started")
        env = dataclasses.replace(self.env, trace=self.trace.child(stage=Stage.EXTRACTION))
        outcome = await run_extractor(env, cleaned, max_claims=self.max_claims)
        self.agent_runs.append(outcome.result_meta)
        failure = extraction_failure(outcome)
        if failure is not None:
            self._stage(Stage.EXTRACTION, "failed", t0)
            raise _Stop(failure.code, failure.detail)
        claims = with_context_cues(outcome.claims[: self.max_claims])
        self._stage(Stage.EXTRACTION, "ok", t0, detail=f"{len(claims)} claims, {outcome.dropped} dropped")
        self.trace.emit(
            TraceEventType.CLAIMS_EXTRACTED,
            stage=Stage.EXTRACTION,
            data=ClaimsExtractedData(
                claims=[
                    ClaimBrief(
                        id=c.id,
                        text=c.text,
                        type=c.type,
                        checkability_hint=c.checkability_hint,
                        has_implied_conclusion=c.implied_conclusion is not None,
                    )
                    for c in claims
                ]
            ),
        )
        return claims

    def new_state(self, claim: Claim) -> ClaimState:
        state = ClaimState(claim=claim, ledger=EvidenceLedger(claim.id))
        state.trace = self.trace.child(claim_id=claim.id)
        bundle = self.frozen.get(frozen_bundle_key(claim.text))
        if bundle is not None:
            frozen = bundle.model_copy(deep=True, update={"claim_id": claim.id})
            state.frozen = True
            state.bundle = frozen
            state.rounds = frozen.research_rounds
            state.ledger = EvidenceLedger.load(
                {
                    "claim_id": claim.id,
                    "sources": [s.model_dump(mode="json") for s in frozen.sources],
                    "queries": [q.model_dump(mode="json") for q in frozen.queries],
                }
            )
        return state

    async def _guarded(
        self,
        state: ClaimState,
        stage_budget_s: float,
        step: Callable[[Callable[[], float]], Awaitable[None]],
        what: str,
    ) -> None:
        # DESIGN §10.2 / L-19 — per-claim, per-STAGE hard deadline (F21) and isolation (one claim
        # never fails the request). §0 AUDIT-COR-H-1: the clock starts when the claim acquires the
        # semaphore, and each stage (T3 research, T5 judgement) gets its own deadline =
        # min(now + CLAIM_HARD_TIMEOUT_S, request deadline). Time spent queued or waiting at the
        # T3 barrier for a slow sibling is never charged to a healthy claim.
        if state.error_flag is not None:
            return
        loop = asyncio.get_running_loop()
        try:
            async with self.sem:
                deadline = loop.time() + max(0.0, min(stage_budget_s, self.budget.seconds_left()))
                async with asyncio.timeout_at(deadline):
                    await step(lambda: deadline - loop.time())
        except TimeoutError:
            set_error(self.env, state, ErrorFlag.TIMEOUT, f"claim hard timeout during {what}")
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning(
                "claim_flow_error",
                extra={
                    "request_id": self.trace.request_id,
                    "claim_id": state.claim.id,
                    "exc_type": type(exc).__name__,
                },
            )
            set_error(self.env, state, ErrorFlag.INTERNAL_ERROR, type(exc).__name__)

    # WP3 amendment (WP6 A-1) — hand the final bundle the Analyst saw (fetched windows, after any
    # round 2) to the eval harness. Skipped for frozen claims and claims without research output;
    # sink errors are swallowed like trace-sink errors.
    def emit_bundles(self, states: list[ClaimState]) -> None:
        if self.bundle_sink is None:
            return
        for s in states:
            if s.frozen or s.bundle is None:
                continue
            sources = [s.ledger.get(x.source_id) or x for x in s.bundle.sources]
            bundle = s.bundle.model_copy(
                deep=True,
                update={"sources": [x.model_copy(deep=True) for x in sources], "research_rounds": s.rounds},
            )
            try:
                self.bundle_sink(s.claim, bundle)
            except Exception as exc:
                logger.debug("bundle_sink_error", extra={"exc_type": type(exc).__name__})

    # T4 — cross-claim audit (gate §8.5; F15)
    async def cross_claim(self, states: list[ClaimState]) -> tuple[list[ConflictPair], list[str]]:
        items: list[tuple[Claim, list[ScoredSource]]] = [
            (s.claim, s.top) for s in states if s.error_flag is None and len(s.top) >= 2
        ]
        if len(items) < 2:
            return [], []
        t0 = time.monotonic()
        self._stage(Stage.CROSS_CLAIM_AUDIT, "started")
        env = dataclasses.replace(self.env, trace=self.trace.child(stage=Stage.CROSS_CLAIM_AUDIT))
        try:
            result = await asyncio.wait_for(
                run_cross_claim_auditor(env, items),
                timeout=max(0.0, self.budget.seconds_left()),
            )
        except TimeoutError:
            # §0 AUDIT-COR-L-3 — the timeout path is traced like the DEFAULTED path
            self.trace.emit(
                TraceEventType.DEGRADATION,
                stage=Stage.CROSS_CLAIM_AUDIT,
                data=DegradationData(flag=Degradation.CROSS_CLAIM_FAILED, detail="timeout"),
            )
            self._stage(Stage.CROSS_CLAIM_AUDIT, "failed", t0)
            return [], [Degradation.CROSS_CLAIM_FAILED.value]
        model = env.provider_for(AgentName.CROSS_CLAIM_AUDITOR).model
        self.agent_runs.append(run_summary(AgentName.CROSS_CLAIM_AUDITOR, None, result, model=model))
        if result.status == AgentRunStatus.DEFAULTED:
            self.trace.emit(
                TraceEventType.DEGRADATION,
                stage=Stage.CROSS_CLAIM_AUDIT,
                data=DegradationData(flag=Degradation.CROSS_CLAIM_FAILED),
            )
            self._stage(Stage.CROSS_CLAIM_AUDIT, "failed", t0)
            return [], [Degradation.CROSS_CLAIM_FAILED.value]
        self._stage(Stage.CROSS_CLAIM_AUDIT, "ok", t0)
        return list(result.output), []

    async def run(self) -> VerificationResult:
        self.started()
        cleaned = self.intake()
        claims = await self.extract(cleaned)
        # §0 AUDIT-AGT-F-07 — scale the request's LLM-call cap with the claim count
        self.budget.max_llm_calls = min(
            self.settings.max_llm_calls_per_request,
            self.settings.llm_calls_base + self.settings.llm_calls_per_claim * len(claims),
        )
        states = [self.new_state(c) for c in claims]
        stage_budget = self.settings.claim_hard_timeout_s
        now = self.deps.clock

        def research_step(s: ClaimState) -> Callable[[Callable[[], float]], Awaitable[None]]:
            async def go(time_left: Callable[[], float]) -> None:
                await run_claim_research(self.env, s, now)

            return go

        def judge_step(
            s: ClaimState, mine: list[ConflictPair]
        ) -> Callable[[Callable[[], float]], Awaitable[None]]:
            async def go(time_left: Callable[[], float]) -> None:
                await judge_claim(self.env, s, mine, now, time_left=time_left)

            return go

        # T3 — per-claim research / analysis / audit, bounded concurrency
        async with asyncio.TaskGroup() as group:
            for s in states:
                group.create_task(self._guarded(s, stage_budget, research_step(s), "research"))

        # T4 — barrier, then the cross-claim audit
        cross, request_degradations = await self.cross_claim(states)

        # T5 — judgement per claim (same semaphore, a fresh per-claim stage deadline: AUDIT-COR-H-1)
        t0 = time.monotonic()
        self._stage(Stage.JUDGEMENT, "started")
        async with asyncio.TaskGroup() as group:
            for s in states:
                mine = [p for p in cross if s.claim.id in (p.claim_a_id, p.claim_b_id)]
                group.create_task(self._guarded(s, stage_budget, judge_step(s, mine), "judgement"))
        self._stage(Stage.JUDGEMENT, "ok", t0)

        self.emit_bundles(states)

        # T6 — deterministic assembly, input order
        self._stage(Stage.ASSEMBLY, "started")
        verdicts = []
        for s in states:
            mine = [p for p in cross if s.claim.id in (p.claim_a_id, p.claim_b_id)]
            verdict = build_claim_verdict(s, cross=mine, request_degradations=request_degradations)
            verdicts.append(verdict)
            self.agent_runs.extend(s.agent_runs)
            self.trace.emit(
                TraceEventType.CLAIM_VERDICT,
                stage=Stage.ASSEMBLY,
                claim_id=s.claim.id,
                data=ClaimVerdictData(
                    claim_id=s.claim.id,
                    verdict=verdict.verdict,
                    verdict_basis=verdict.verdict_basis,
                    confidence=verdict.confidence,
                    floor_applied=verdict.floor_applied,
                    rule_agrees=verdict.rule_agrees,
                    error_flag=verdict.error_flag,
                ),
            )
        self._stage(Stage.ASSEMBLY, "ok")

        # T7 — result + run_finished (agents cancelled from outside are accounted: AUDIT-COR-M-2)
        self.agent_runs.extend(cancelled_runs(self.trace.events))
        summary = build_trace_summary(self.trace.events, self.agent_runs, self.models)
        duration_ms = int((time.monotonic() - self.start) * 1000)
        self.trace.emit(
            TraceEventType.RUN_FINISHED,
            data=RunFinishedData(
                duration_ms=duration_ms,
                llm_calls=summary.llm_calls,
                tool_calls=summary.tool_calls,
                usage=summary.usage,
                estimated_cost_usd=summary.estimated_cost_usd,
            ),
        )
        return VerificationResult(
            request_id=self.trace.request_id,
            source_url=self.source_url,
            claims_processed=len(verdicts),
            verdicts=verdicts,
            inter_claim_conflicts=cross,
            pipeline_duration_ms=duration_ms,
            cache_hit=False,
            timestamp=self.deps.clock(),
            prompt_version=PROMPT_VERSION,
            trace=summary,
        )


# DESIGN §10.1 — never raises except CancelledError
async def run_verification(
    highlighted_text: str,
    source_url: str,
    *,
    deps: Deps,
    trace: TraceEmitter,
    options: VerifyOptions | None = None,
    frozen_bundles: Mapping[str, EvidenceBundle] | None = None,
    bundle_sink: BundleSink | None = None,
) -> VerificationResult | RequestFailure:
    try:
        run = _Run(highlighted_text, source_url, deps, trace, options, frozen_bundles, bundle_sink)
        return await run.run()
    except asyncio.CancelledError:
        raise
    except _Stop as stop:
        failure = RequestFailure(code=stop.code, detail=stop.detail[:300])
    except Exception as exc:
        logger.error(
            "pipeline_internal_error",
            extra={"request_id": trace.request_id, "exc_type": type(exc).__name__},
        )
        failure = RequestFailure(code=RequestErrorCode.INTERNAL_ERROR, detail="Internal error.")
    trace.emit(TraceEventType.RUN_ERROR, data=RunErrorData(error=failure.code, detail=failure.detail[:200]))
    return failure
