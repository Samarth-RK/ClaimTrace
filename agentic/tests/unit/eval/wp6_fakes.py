"""WP6 test fakes: canned VerificationResults and a fake `run_verification` (no WP2/WP3 needed)."""

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from claimtrace_agent.eval.freeze import bundle_key
from claimtrace_agent.eval.golden import GoldenClaim
from claimtrace_agent.eval.stats import ResultRow
from claimtrace_agent.models.common import (
    AgentName,
    ClaimType,
    Degradation,
    ErrorFlag,
    RequestErrorCode,
    SearchBackendName,
    SearchPurpose,
    Verdict,
    VerdictBasis,
)
from claimtrace_agent.models.domain import (
    Claim,
    ClaimVerdict,
    EvidenceBundle,
    QueryRecord,
    ReasoningChain,
    RequestFailure,
    SourceRecord,
    VerificationResult,
)
from claimtrace_agent.models.llm import StopReason, Usage
from claimtrace_agent.models.trace import (
    AgentRunSummary,
    DegradationData,
    LLMCallData,
    TraceEventType,
    TraceSummary,
)
from claimtrace_agent.tracing import TraceEmitter

NOW = datetime(2026, 12, 11, 10, 0, tzinfo=UTC)

BASIS_FOR = {
    Verdict.VERIFIED: VerdictBasis.EVIDENCE_SUPPORTS,
    Verdict.FALSE: VerdictBasis.EVIDENCE_REFUTES,
    Verdict.DISPUTED: VerdictBasis.EVIDENCE_SPLIT,
    Verdict.MISLEADING_CONTEXT: VerdictBasis.TRUE_BUT_INCOMPLETE,
    Verdict.UNVERIFIABLE: VerdictBasis.INSUFFICIENT_EVIDENCE,
}


def golden(gid: str, text: str, expected: Verdict, split: str = "dev") -> GoldenClaim:
    return GoldenClaim(
        id=gid,
        claim_text=text,
        type=ClaimType.OTHER,
        expected_verdict=expected,
        source_of_truth_url="https://example.org/truth",
        split=split,  # type: ignore[arg-type]
    )


GOLDEN = [
    golden("a-01", "The river Thames flows through central London.", Verdict.VERIFIED),
    golden("b-02", "The moon is made entirely of green cheese.", Verdict.FALSE),
    golden("c-03", "Rent caps improve affordability over the long run.", Verdict.DISPUTED),
    golden("d-04", "Electric scooters emit nothing at all over their life.", Verdict.MISLEADING_CONTEXT),
    golden("e-05", "A hidden society secretly rules every nation today.", Verdict.UNVERIFIABLE, "holdout"),
]


def claim_verdict(
    text: str,
    verdict: Verdict,
    *,
    claim_id: str = "c1",
    advisory: Verdict | None = None,
    error_flag: ErrorFlag | None = None,
    degradations: list[str] | None = None,
    queries: list[QueryRecord] | None = None,
) -> ClaimVerdict:
    return ClaimVerdict(
        claim_id=claim_id,
        claim_text=text,
        verdict=verdict,
        confidence=0.6,
        verdict_rule="advisory rule",
        reasoning_chain=ReasoningChain(
            step_extraction="e",
            step_retrieval="r",
            step_ranking="k",
            step_context="c",
            step_conflict="f",
            step_metrics="m",
            step_verdict="v",
        ),
        claim_type=ClaimType.OTHER,
        verdict_basis=BASIS_FOR[verdict],
        checkability="checkable",  # type: ignore[arg-type]
        advisory_verdict=advisory,
        confidence_source="calibrated_llm",
        error_flag=error_flag,
        degradations=degradations or [],
        queries=queries or [],
    )


def trace_summary(*, llm_calls: int = 4, input_tokens: int = 1000, output_tokens: int = 200) -> TraceSummary:
    usage = Usage(input_tokens=input_tokens, output_tokens=output_tokens)
    return TraceSummary(
        llm_calls=llm_calls,
        tool_calls=2,
        usage=usage,
        estimated_cost_usd=0.01,
        agent_runs=[
            AgentRunSummary(
                agent=AgentName.VERDICT_JUDGE,
                claim_id="c1",
                status="completed",
                turns=1,
                tool_calls=1,
                usage=usage,
                duration_ms=1500,
                model="claude-opus-5-5",
            )
        ],
        event_count=10,
        models={"smart": "claude-opus-5-5"},
    )


def verification(verdicts: list[ClaimVerdict]) -> VerificationResult:
    return VerificationResult(
        request_id="req",
        source_url="https://example.org/eval",
        claims_processed=len(verdicts),
        verdicts=verdicts,
        pipeline_duration_ms=10,
        timestamp=NOW,
        prompt_version="test-1",
        trace=trace_summary(),
    )


def make_bundle(claim_id: str, title: str) -> EvidenceBundle:
    source = SourceRecord(
        source_id="S1",
        url="https://example.org/a",
        canonical_url="https://example.org/a",
        title=title,
        domain="example.org",
        snippet="a snippet that is long enough",
        retrieved_at=NOW,
        credibility_score=7.0,
        credibility_tier="tier2",
        domain_unknown=False,
        first_purpose=SearchPurpose.DIRECT,
    )
    query = QueryRecord(
        query="q",
        purpose=SearchPurpose.DIRECT,
        backend=SearchBackendName.SERPER,
        result_count=1,
        issued_by="seed",
        round=1,
    )
    return EvidenceBundle(claim_id=claim_id, sources=[source], queries=[query])


def row(run: int, gid: str, expected: Verdict, verdict: Verdict, **kw: Any) -> ResultRow:
    det = kw.pop("advisory", verdict)
    return ResultRow(
        run=run,
        golden_id=gid,
        expected=expected,
        verdict=verdict,
        advisory_verdict=det,
        verdict_basis=BASIS_FOR[verdict],
        correct=verdict == expected,
        det_correct=det == expected,
        **kw,
    )


class FakePipeline:
    """Stands in for `run_verification`. Its verdict is a pure function of the evidence bundle
    title, so freezing bundles and replaying them must reproduce the recorded verdicts even when
    the "live research" changes between runs."""

    def __init__(
        self,
        answers: Mapping[str, Verdict],
        *,
        flip: Mapping[tuple[int, str], Verdict] | None = None,
        failures: Mapping[str, RequestErrorCode] | None = None,
        snapshot_misses: int = 0,
        extra_claims: bool = False,
    ) -> None:
        self.answers = dict(answers)  # claim text -> verdict when research is "good"
        self.flip = dict(flip or {})  # (call index, claim text) -> verdict override
        self.failures = dict(failures or {})
        self.snapshot_misses = snapshot_misses
        self.extra_claims = extra_claims
        self.calls: list[dict[str, Any]] = []
        self.live_research = 0

    async def __call__(
        self,
        highlighted_text: str,
        source_url: str,
        *,
        deps: Any,
        trace: TraceEmitter,
        options: Any = None,
        frozen_bundles: Mapping[str, EvidenceBundle] | None = None,
        bundle_sink: Any = None,
    ) -> VerificationResult | RequestFailure:
        self.calls.append({"text": highlighted_text, "deps": deps, "frozen": frozen_bundles is not None})
        trace.emit(
            TraceEventType.LLM_CALL,
            data=LLMCallData(
                model="claude-haiku-5-5",
                stop_reason=StopReason.TOOL_USE,
                usage=Usage(input_tokens=100, output_tokens=10),
                latency_ms=5,
                tool_call_names=[],
                forced=False,
            ),
        )
        for _ in range(self.snapshot_misses):
            trace.emit(TraceEventType.DEGRADATION, data=DegradationData(flag=Degradation.SNAPSHOT_MISS))
        if highlighted_text in self.failures:
            return RequestFailure(code=self.failures[highlighted_text], detail="fake failure")

        claim = Claim(
            id="c1",
            text=highlighted_text,
            type=ClaimType.OTHER,
            verbatim_span=highlighted_text[:50],
            literal_core=highlighted_text,
        )
        key = bundle_key(claim.text)
        if frozen_bundles is not None and key in frozen_bundles:
            bundle = frozen_bundles[key]
        else:
            self.live_research += 1
            override = self.flip.get((self.live_research, highlighted_text))
            title = (override or self.answers[highlighted_text]).value
            bundle = make_bundle("c1", title)
        if bundle_sink is not None:
            bundle_sink(claim, bundle)
        verdict = Verdict(bundle.sources[0].title)
        query = QueryRecord(
            query="q",
            purpose=SearchPurpose.DIRECT,
            backend=SearchBackendName.SNAPSHOT,
            result_count=1,
            issued_by="seed",
            round=1,
            snapshot_hit=self.snapshot_misses == 0,
        )
        verdicts = [claim_verdict(highlighted_text, verdict, advisory=verdict, queries=[query])]
        if self.extra_claims:
            verdicts.append(
                claim_verdict("Some unrelated other statement here.", Verdict.UNVERIFIABLE, claim_id="c2")
            )
        return verification(verdicts)


async def fake_deps_factory(settings: Any) -> dict[str, Any]:
    return {"settings": settings, "closed": False}


async def fake_deps_closer(deps: Any) -> None:
    deps["closed"] = True
