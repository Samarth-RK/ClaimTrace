"""WP4 shared test fakes (DESIGN §14.8): fixture VerificationResult + scripted fake runner.

Loaded by the WP4 conftest files via importlib (tests/ is not a package).
"""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from claimtrace_agent.models.common import (
    AgentName,
    Checkability,
    ClaimType,
    ErrorFlag,
    ModelTier,
    RequestErrorCode,
    SearchBackendName,
    SearchPurpose,
    Stage,
    Stance,
    Verdict,
    VerdictBasis,
)
from claimtrace_agent.models.domain import (
    ClaimVerdict,
    EvidenceMetrics,
    QueryRecord,
    ReasoningChain,
    RequestFailure,
    ScoredSource,
    VerificationResult,
)
from claimtrace_agent.models.llm import StopReason, Usage
from claimtrace_agent.models.trace import (
    AgentFinishedData,
    AgentRunSummary,
    AgentStartedData,
    ClaimBrief,
    ClaimsExtractedData,
    ClaimVerdictData,
    LLMCallData,
    RunFinishedData,
    RunStartedData,
    StageData,
    ToolCallData,
    ToolResultData,
    TraceEventType,
    TraceSummary,
)
from claimtrace_agent.tracing import TraceEmitter

NOW = datetime(2026, 12, 11, 10, 0, tzinfo=UTC)
# Unique, greppable user-ish strings so privacy tests can assert they never reach the logs.
SECRET_TEXT = "Zorblaxian marmosets produce 42 percent of the global quinoa supply every year."  # noqa: S105
CLAIM_TEXT = "Zorblaxian marmosets produce 42 percent of global quinoa."
QUERY_TEXT = "zorblaxian marmoset quinoa share statistics"
PAGE_WINDOW = "Window: the marmoset cooperative of Zorblax reported harvest numbers."
SOURCE_URL = "https://news.example.com/article/123?utm_source=secretpath"
CLIENT_IP = "203.0.113.77"


def make_body(text: str = SECRET_TEXT, url: str = SOURCE_URL, **options: Any) -> dict[str, Any]:
    body: dict[str, Any] = {"highlighted_text": text, "source_url": url}
    if options:
        body["options"] = options
    return body


def make_result(
    request_id: str = "req-fixture",
    *,
    claim_type: ClaimType = ClaimType.ECONOMIC,
    error_flag: ErrorFlag | None = None,
    degradations: list[str] | None = None,
    verdict: Verdict = Verdict.VERIFIED,
) -> VerificationResult:
    usage = Usage(input_tokens=1000, output_tokens=200, cache_read_tokens=300, cache_write_tokens=50)
    source = ScoredSource(
        source_id="S1",
        url="https://www.iea.org/report",
        title="Report",
        snippet="snippet",
        domain="iea.org",
        published_at=NOW,
        retrieved_at=NOW,
        credibility_score=9.0,
        relevance_score=9.0,
        recency_score=10.0,
        composite_score=9.2,
        role=Stance.SUPPORTING,
        core_stance=Stance.SUPPORTING,
        recency_estimated=False,
        summary="summary",
        domain_unknown=False,
        credibility_tier="tier1_official",
        evidence_quote="quote",
        stance_rationale="because",
    )
    metrics = EvidenceMetrics(
        claim_id="c1",
        source_count=1,
        support_count=1,
        contradict_count=0,
        neutral_count=0,
        support_score=1.0,
        contradiction_score=0.0,
        core_support_score=1.0,
        core_contradiction_score=0.0,
        context_risk=0.0,
        intra_conflict_severity=0.0,
        max_cross_conflict_severity=0.0,
        avg_credibility=9.2,
        agreement_factor=1.0,
        confidence=0.92,
        any_domain_unknown=False,
        true_premise_signal=False,
    )
    cv = ClaimVerdict(
        claim_id="c1",
        claim_text=CLAIM_TEXT,
        verdict=verdict,
        confidence=0.7,
        verdict_rule="VERIFIED: support_score(1.00) >= 0.6",
        reasoning_chain=ReasoningChain(
            step_extraction="e",
            step_retrieval="r",
            step_ranking="k",
            step_context="No context gap detected",
            step_conflict="c",
            step_metrics="m",
            step_verdict="v",
        ),
        sources=[source],
        error_flag=error_flag,
        claim_type=claim_type,
        verdict_basis=VerdictBasis.SYSTEM_ERROR if error_flag else VerdictBasis.EVIDENCE_SUPPORTS,
        checkability=Checkability.CHECKABLE,
        advisory_verdict=Verdict.VERIFIED,
        rule_agrees=verdict == Verdict.VERIFIED,
        confidence_source="calibrated_llm",
        judge_reasoning="S1 shows the figure.",
        metrics=metrics,
        queries=[
            QueryRecord(
                query=QUERY_TEXT,
                purpose=SearchPurpose.DIRECT,
                backend=SearchBackendName.SERPER,
                result_count=5,
                issued_by="seed",
                round=1,
            ),
            QueryRecord(
                query=QUERY_TEXT + " counter",
                purpose=SearchPurpose.COUNTER,
                backend=None,
                result_count=0,
                issued_by="researcher",
                round=1,
                error="all backends failed",
            ),
        ],
        degradations=list(degradations or []),
    )
    return VerificationResult(
        request_id=request_id,
        source_url=SOURCE_URL,
        claims_processed=1,
        verdicts=[cv],
        pipeline_duration_ms=1234,
        timestamp=NOW,
        prompt_version="p2.0.0",
        trace=TraceSummary(
            llm_calls=2,
            tool_calls=1,
            usage=usage,
            estimated_cost_usd=0.05,
            agent_runs=[
                AgentRunSummary(
                    agent=AgentName.RESEARCHER,
                    claim_id="c1",
                    status="completed",
                    turns=2,
                    tool_calls=1,
                    usage=usage,
                    duration_ms=100,
                    model="claude-haiku-5-5",
                )
            ],
            event_count=10,
            models={"fast": "anthropic:claude-haiku-5-5", "smart": "anthropic:claude-opus-5-5"},
        ),
    )


def emit_script(trace: TraceEmitter) -> None:
    """A representative public/internal event sequence (DESIGN §7.3)."""
    usage = Usage(input_tokens=500, output_tokens=100)
    trace.emit(
        TraceEventType.RUN_STARTED,
        stage=Stage.INTAKE,
        data=RunStartedData(
            text_sha256="0" * 64,
            text_len=len(SECRET_TEXT),
            source_host="news.example.com",
            schema_version="agentic-1",
            prompt_version="p2.0.0",
            models={"fast": "x"},
        ),
    )
    trace.emit(
        TraceEventType.CLAIMS_EXTRACTED,
        stage=Stage.EXTRACTION,
        data=ClaimsExtractedData(
            claims=[
                ClaimBrief(
                    id="c1",
                    text=CLAIM_TEXT,
                    type=ClaimType.ECONOMIC,
                    checkability_hint=Checkability.CHECKABLE,
                    has_implied_conclusion=False,
                )
            ]
        ),
    )
    r = trace.child(stage=Stage.RESEARCH, agent=AgentName.RESEARCHER, claim_id="c1")
    r.emit(
        TraceEventType.AGENT_STARTED,
        data=AgentStartedData(
            agent=AgentName.RESEARCHER, tier=ModelTier.FAST, model="claude-haiku-5-5", max_turns=6
        ),
    )
    r.emit(
        TraceEventType.LLM_CALL,
        turn=1,
        data=LLMCallData(
            model="claude-haiku-5-5",
            stop_reason=StopReason.TOOL_USE,
            usage=usage,
            latency_ms=10,
            tool_call_names=["web_search"],
            forced=False,
        ),
    )
    r.emit(
        TraceEventType.TOOL_CALL,
        turn=1,
        data=ToolCallData(tool="web_search", call_id="t1", args_preview={"query": QUERY_TEXT}),
    )
    r.emit(
        TraceEventType.TOOL_RESULT,
        turn=1,
        data=ToolResultData(tool="web_search", call_id="t1", ok=True, summary="5 results", latency_ms=5),
    )
    r.emit(
        TraceEventType.STAGE_STARTED,
        visibility="internal",
        data=StageData(stage=Stage.RESEARCH, detail="internal-only detail"),
    )
    r.emit(
        TraceEventType.AGENT_FINISHED,
        data=AgentFinishedData(status="completed", turns=2, tool_calls=1, usage=usage, duration_ms=50),
    )
    trace.emit(
        TraceEventType.CLAIM_VERDICT,
        stage=Stage.ASSEMBLY,
        claim_id="c1",
        data=ClaimVerdictData(
            claim_id="c1",
            verdict=Verdict.VERIFIED,
            verdict_basis=VerdictBasis.EVIDENCE_SUPPORTS,
            confidence=0.7,
            floor_applied=False,
            rule_agrees=True,
            error_flag=None,
        ),
    )
    trace.emit(
        TraceEventType.RUN_FINISHED,
        data=RunFinishedData(
            duration_ms=1234, llm_calls=1, tool_calls=1, usage=usage, estimated_cost_usd=0.05
        ),
    )


@dataclass
class FakeRunner:
    """Injectable runner with the `run_verification` signature (DESIGN §10.1, §14.8)."""

    outcome: Callable[[str], VerificationResult | RequestFailure] | None = None
    emit: bool = True
    delay_s: float = 0.0
    release: asyncio.Event | None = None
    raise_exc: BaseException | None = None
    calls: list[dict[str, Any]] = field(default_factory=list)
    cancelled: int = 0
    started: asyncio.Event = field(default_factory=asyncio.Event)

    async def __call__(
        self,
        highlighted_text: str,
        source_url: str,
        *,
        deps: Any,
        trace: TraceEmitter,
        options: Any = None,
        frozen_bundles: Any = None,
    ) -> VerificationResult | RequestFailure:
        self.calls.append({"text": highlighted_text, "url": source_url, "deps": deps, "options": options})
        self.started.set()
        try:
            if self.emit:
                emit_script(trace)
            if self.release is not None:
                await self.release.wait()
            if self.delay_s:
                await asyncio.sleep(self.delay_s)
        except asyncio.CancelledError:
            self.cancelled += 1
            raise
        if self.raise_exc is not None:
            raise self.raise_exc
        if self.outcome is not None:
            return self.outcome(trace.request_id)
        return make_result(trace.request_id)


def failure(code: RequestErrorCode, detail: str = "runner detail with user text " + SECRET_TEXT) -> Any:
    def make(_: str) -> RequestFailure:
        return RequestFailure(code=code, detail=detail[:300])

    return make


def parse_sse(raw: str) -> list[dict[str, Any]]:
    """Split an SSE body into frames: {"event", "id", "data", "comment"}."""
    frames: list[dict[str, Any]] = []
    for block in raw.split("\n\n"):
        if not block.strip():
            continue
        frame: dict[str, Any] = {"event": None, "id": None, "data": None, "comment": None}
        data_lines: list[str] = []
        for line in block.split("\n"):
            if line.startswith(":"):
                frame["comment"] = line[1:].strip()
            elif line.startswith("event: "):
                frame["event"] = line[len("event: ") :]
            elif line.startswith("id: "):
                frame["id"] = int(line[len("id: ") :])
            elif line.startswith("data: "):
                data_lines.append(line[len("data: ") :])
        if data_lines:
            frame["data"] = "\n".join(data_lines)
        frames.append(frame)
    return frames
