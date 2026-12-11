"""UT-MDL-01..07 (DESIGN §18.1)."""

import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel, ValidationError

from claimtrace_agent import models as m
from claimtrace_agent.models.common import StrictModel

NOW = datetime(2026, 12, 11, 10, 0, tzinfo=UTC)
NAIVE = datetime(2026, 12, 11, 10, 0)  # deliberately naive
SCHEMA_SNAPSHOT = Path(__file__).parents[2] / "fixtures" / "schema" / "verification_result.schema.json"


def usage() -> m.Usage:
    return m.Usage(input_tokens=10, output_tokens=5, cache_read_tokens=3, cache_write_tokens=2)


def source_record() -> m.SourceRecord:
    return m.SourceRecord(
        source_id="S1",
        url="https://example.org/a?utm_source=x",
        canonical_url="https://example.org/a",
        title="A title",
        domain="example.org",
        snippet="snippet",
        published_at=NOW,
        retrieved_at=NOW,
        credibility_score=7.5,
        credibility_tier="tier2",
        domain_unknown=False,
        found_by=["q"],
        first_purpose=m.SearchPurpose.DIRECT,
        fetch_status=m.FetchStatus.OK,
        page_window="window",
    )


def scored_source() -> m.ScoredSource:
    return m.ScoredSource(
        source_id="S1",
        url="https://example.org/a",
        title="t",
        snippet="s",
        domain="example.org",
        published_at=None,
        retrieved_at=NOW,
        credibility_score=7.0,
        relevance_score=8.0,
        recency_score=6.0,
        composite_score=7.1,
        role=m.Stance.SUPPORTING,
        core_stance=m.Stance.SUPPORTING,
        recency_estimated=True,
        summary="summary",
        domain_unknown=False,
        credibility_tier="tier2",
    )


def query_record() -> m.QueryRecord:
    return m.QueryRecord(
        query="q",
        purpose=m.SearchPurpose.COUNTER,
        backend=m.SearchBackendName.SERPER,
        result_count=3,
        new_source_ids=["S1"],
        issued_by="seed",
        round=1,
    )


def metrics() -> m.EvidenceMetrics:
    return m.EvidenceMetrics(
        claim_id="c1",
        source_count=3,
        support_count=2,
        contradict_count=1,
        neutral_count=0,
        support_score=0.67,
        contradiction_score=0.33,
        core_support_score=0.67,
        core_contradiction_score=0.0,
        context_risk=0.0,
        intra_conflict_severity=0.0,
        max_cross_conflict_severity=0.0,
        avg_credibility=7.0,
        agreement_factor=0.6,
        confidence=0.42,
        any_domain_unknown=False,
        true_premise_signal=False,
    )


def claim_verdict() -> m.ClaimVerdict:
    return m.ClaimVerdict(
        claim_id="c1",
        claim_text="Country Z grew 3% in 2024.",
        verdict=m.Verdict.VERIFIED,
        confidence=0.7,
        verdict_rule="VERIFIED: support>=0.6",
        reasoning_chain=m.ReasoningChain(
            step_extraction="e",
            step_retrieval="r",
            step_ranking="k",
            step_context="c",
            step_conflict="f",
            step_metrics="m",
            step_verdict="v",
        ),
        sources=[scored_source()],
        claim_type=m.ClaimType.ECONOMIC,
        verdict_basis=m.VerdictBasis.EVIDENCE_SUPPORTS,
        checkability=m.Checkability.CHECKABLE,
        advisory_verdict=m.Verdict.VERIFIED,
        rule_agrees=True,
        confidence_source="calibrated_llm",
        metrics=metrics(),
        context=m.ContextAssessment(present=False),
        intra_conflict=m.IntraConflictResult(claim_id="c1", audited=False),
        queries=[query_record()],
    )


def trace_summary() -> m.TraceSummary:
    return m.TraceSummary(
        llm_calls=3,
        tool_calls=2,
        usage=usage(),
        estimated_cost_usd=0.01,
        agent_runs=[
            m.AgentRunSummary(
                agent=m.AgentName.VERDICT_JUDGE,
                claim_id="c1",
                status="completed",
                turns=1,
                tool_calls=0,
                usage=usage(),
                duration_ms=10,
                model="scripted-1",
            )
        ],
        event_count=12,
        models={"fast": "scripted:scripted-1", "smart": "scripted:scripted-1"},
    )


def verification_result() -> m.VerificationResult:
    return m.VerificationResult(
        request_id="req-1",
        source_url="https://news.example.org/a",
        claims_processed=1,
        verdicts=[claim_verdict()],
        inter_claim_conflicts=[
            m.ConflictPair(
                claim_a_id="c1",
                claim_b_id="c2",
                source_a_id="S1",
                source_b_id="S2",
                source_a_url="https://a.example",
                source_b_url="https://b.example",
                conflict_description="d",
                severity=0.5,
            )
        ],
        pipeline_duration_ms=1000,
        timestamp=NOW,
        prompt_version="p2.0.0",
        trace=trace_summary(),
    )


def samples() -> list[BaseModel]:
    call = m.ToolCall(id="call_1", name="submit_x", arguments={"a": 1})
    return [
        m.Claim(
            id="c1",
            text="Country Z grew 3% in 2024.",
            type=m.ClaimType.ECONOMIC,
            verbatim_span="grew 3% in 2024",
            literal_core="Country Z grew 3%",
            implied_conclusion=None,
            context_cues=["percent"],
        ),
        m.SearchHit(
            url="https://e.org",
            title="t",
            snippet="s",
            domain="e.org",
            published_at=NOW,
            position=1,
            backend=m.SearchBackendName.TAVILY,
        ),
        query_record(),
        source_record(),
        m.EvidenceBundle(claim_id="c1", sources=[source_record()], queries=[query_record()]),
        m.SourceAssessment(
            source_id="S1",
            relevance_score=8,
            stance=m.Stance.SUPPORTING,
            core_stance=m.Stance.NEUTRAL,
            evidence_quote="q",
            rationale="r",
        ),
        m.EvidenceAssessment(
            claim_id="c1",
            assessments=[],
            context=m.ContextAssessment(
                present=True,
                archetype=m.ContextArchetype.MISSING_DENOMINATOR,
                severity=0.6,
                missing_context="Context missing: per-capita",
                grounding_source_ids=["S1"],
            ),
        ),
        scored_source(),
        m.SourcePair(
            source_a_id="S1",
            source_b_id="S2",
            source_a_url="https://a",
            source_b_url="https://b",
            conflict_description="d",
        ),
        m.IntraConflictResult(
            claim_id="c1",
            audited=True,
            intra_conflict=True,
            severity=0.7,
            kind=m.ConflictKind.TEMPORAL,
            leaning=m.ConflictLeaning.GENUINELY_SPLIT,
        ),
        metrics(),
        m.AdvisoryVerdict(verdict=m.Verdict.FALSE, rule="FALSE: x", conditions={"false.contra>=0.6": True}),
        m.JudgeDecision(
            verdict=m.Verdict.MISLEADING_CONTEXT,
            verdict_basis=m.VerdictBasis.TRUE_BUT_INCOMPLETE,
            checkability=m.Checkability.CHECKABLE,
            confidence=0.6,
            reasoning="The literal fact holds but the implication does not.",
            key_source_ids=["S1"],
        ),
        m.ResearchRequest(target="counter", missing="counter evidence", suggested_queries=["q"]),
        claim_verdict(),
        verification_result(),
        m.RequestFailure(code=m.RequestErrorCode.NO_CLAIMS, detail="none"),
        m.VerifyRequest(
            highlighted_text="x" * 25,
            source_url="https://e.org/a",
            options=m.VerifyOptions(max_claims=3),
        ),
        m.ErrorEnvelope(
            error=m.RequestErrorCode.SERVICE_BUSY, detail="busy", request_id="r", retry_after_seconds=5
        ),
        m.HealthResponse(version="2.0.0"),
        m.ReadyResponse(
            status="ready", version="2.0.0", checks=m.ReadyChecks(config=True, llm=True, search=True)
        ),
        call,
        m.ToolResult(tool_call_id="call_1", name="submit_x", content="ok", is_error=True),
        m.ProviderState(
            provider="anthropic", model="claude-haiku-5-5", blocks=[{"type": "text", "text": "x"}]
        ),
        m.UserMessage(content="hi"),
        m.AssistantMessage(text="t", tool_calls=[call]),
        m.ToolSpec(name="submit_x", description="d", input_schema={"type": "object"}),
        m.ToolChoice(mode="tool", tool_name="submit_x"),
        m.RequestMeta(request_id="r", agent=m.AgentName.RESEARCHER, claim_id="c1", turn=1),
        m.ChatRequest(
            tier=m.ModelTier.FAST,
            system="s",
            messages=[m.UserMessage(content="hi"), m.AssistantMessage(text="x")],
            metadata=m.RequestMeta(request_id="r", agent=m.AgentName.RESEARCHER, turn=1),
        ),
        usage(),
        m.ChatResponse(stop_reason=m.StopReason.TOOL_USE, tool_calls=[call], provider="p", model="x"),
        m.TraceEvent(seq=0, ts=NOW, request_id="r", type=m.TraceEventType.LLM_CALL, data={"a": 1}),
        m.RunStartedData(
            text_sha256="h",
            text_len=3,
            source_host="e.org",
            schema_version="agentic-1",
            prompt_version="p",
            models={},
        ),
        m.CacheHitData(age_s=3),
        m.StageData(stage=m.Stage.RESEARCH, status="ok", duration_ms=5),
        m.ClaimsExtractedData(
            claims=[
                m.ClaimBrief(
                    id="c1",
                    text="t",
                    type=m.ClaimType.OTHER,
                    checkability_hint=m.Checkability.CHECKABLE,
                    has_implied_conclusion=False,
                )
            ]
        ),
        m.AgentStartedData(agent=m.AgentName.RESEARCHER, tier=m.ModelTier.FAST, model="x", max_turns=6),
        m.LLMCallData(
            model="x",
            stop_reason=m.StopReason.END_TURN,
            usage=usage(),
            latency_ms=3,
            tool_call_names=[],
            forced=False,
        ),
        m.ToolCallData(tool="web_search", call_id="c", args_preview={"query": "q"}),
        m.ToolResultData(tool="web_search", call_id="c", ok=True, summary="3 hits", latency_ms=4),
        m.ValidationErrorData(tool="t", message="bad", final_turn=False),
        m.AgentFinishedData(status="completed", turns=1, tool_calls=0, usage=usage(), duration_ms=1),
        m.SourcesSelectedData(
            round=1,
            source_ids=["S1"],
            domains=["e.org"],
            counter_evidence_found=True,
            dropped_low_credibility=0,
        ),
        m.ResearchRequestedData(
            round=1, target="counter", missing="m", suggested_queries=["q"], granted=True
        ),
        m.ClaimVerdictData(
            claim_id="c1",
            verdict=m.Verdict.UNVERIFIABLE,
            verdict_basis=m.VerdictBasis.SYSTEM_ERROR,
            confidence=0.0,
            floor_applied=False,
            rule_agrees=None,
            error_flag=m.ErrorFlag.TIMEOUT,
        ),
        m.BudgetWarningData(dimension="tokens", used=1.0, limit=2.0),
        m.DegradationData(flag=m.Degradation.FETCH_PARTIAL),
        m.DegradationData(flag=m.ErrorFlag.SOURCE_ERROR),
        m.RunFinishedData(duration_ms=1, llm_calls=1, tool_calls=0, usage=usage(), estimated_cost_usd=0.0),
        m.RunErrorData(error=m.RequestErrorCode.INTERNAL_ERROR, detail="x"),
        trace_summary(),
    ]


def _walk(value: Any) -> list[BaseModel]:
    found: list[BaseModel] = []
    if isinstance(value, BaseModel):
        found.append(value)
        for name in type(value).model_fields:
            found += _walk(getattr(value, name))
    elif isinstance(value, list | tuple):
        for item in value:
            found += _walk(item)
    elif isinstance(value, dict):
        for item in value.values():
            found += _walk(item)
    return found


def test_ut_mdl_01_every_model_round_trips() -> None:
    sampled = {type(s) for s in _walk(samples())}
    public_models = {
        obj
        for name in m.__all__
        if isinstance(obj := getattr(m, name), type) and issubclass(obj, BaseModel) and obj is not StrictModel
    }
    assert public_models <= sampled, f"models without a round-trip sample: {public_models - sampled}"
    for sample in samples():
        dumped = sample.model_dump(mode="json")
        again = type(sample).model_validate(dumped)
        assert again == sample, type(sample).__name__
        assert json.loads(json.dumps(dumped)) == dumped


@pytest.mark.parametrize(
    ("factory", "field"),
    [
        (lambda ts: m.SearchHit(url="u", title="t", snippet="s", domain="d", published_at=ts, position=1,
                                backend=m.SearchBackendName.SERPER), "published_at"),
        (lambda ts: source_record().model_copy(update={}).model_validate(
            {**source_record().model_dump(), "retrieved_at": ts}), "retrieved_at"),
        (lambda ts: m.TraceEvent(seq=0, ts=ts, request_id="r", type=m.TraceEventType.RUN_STARTED), "ts"),
    ],
)  # fmt: skip
def test_ut_mdl_02_naive_datetimes_rejected(factory: Any, field: str) -> None:
    factory(NOW)
    with pytest.raises(ValidationError) as info:
        factory(NAIVE)
    assert field in str(info.value)


def test_ut_mdl_03_id_patterns_and_extra_forbidden() -> None:
    base = {
        "text": "Country Z grew 3% in 2024.",
        "type": "economic",
        "verbatim_span": "grew 3%",
        "literal_core": "Country Z grew",
    }
    m.Claim(id="c6", **base)
    for bad in ("c0", "c7", "C1", "claim1"):
        with pytest.raises(ValidationError):
            m.Claim(id=bad, **base)
    dump = source_record().model_dump()
    for good in ("S1", "S12", "S999"):
        m.SourceRecord.model_validate({**dump, "source_id": good})
    for bad in ("S0", "S1000", "s1", "S01"):
        with pytest.raises(ValidationError):
            m.SourceRecord.model_validate({**dump, "source_id": bad})
    with pytest.raises(ValidationError):
        m.Claim(id="c1", unexpected=True, **base)
    with pytest.raises(ValidationError):
        m.Usage(input_tokens=1, bogus=2)  # type: ignore[call-arg]


def test_ut_mdl_04_user_message_and_tool_choice_rules() -> None:
    with pytest.raises(ValidationError):
        m.UserMessage()
    m.UserMessage(tool_results=[m.ToolResult(tool_call_id="1", name="x", content="c")])
    with pytest.raises(ValidationError):
        m.ToolChoice(mode="tool")
    assert m.ToolChoice(mode="tool", tool_name="submit").tool_name == "submit"
    assert m.ToolChoice().mode == "auto"


def test_ut_mdl_05_usage_add_and_total() -> None:
    a = m.Usage(input_tokens=1, output_tokens=2, cache_read_tokens=3, cache_write_tokens=4)
    b = m.Usage(input_tokens=10, output_tokens=20, cache_read_tokens=30, cache_write_tokens=40)
    total = a + b
    assert total == m.Usage(input_tokens=11, output_tokens=22, cache_read_tokens=33, cache_write_tokens=44)
    assert total.total_tokens == 110
    assert a.total_tokens == 10


def test_ut_mdl_06_verification_result_schema_snapshot() -> None:
    current = json.dumps(m.VerificationResult.model_json_schema(), indent=2, sort_keys=True) + "\n"
    if os.environ.get("UPDATE_SCHEMA_SNAPSHOT") == "1":
        SCHEMA_SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
        SCHEMA_SNAPSHOT.write_text(current, encoding="utf-8")
    stored = SCHEMA_SNAPSHOT.read_text(encoding="utf-8")
    assert current == stored, (
        "VerificationResult JSON schema changed. If deliberate, regenerate with "
        "UPDATE_SCHEMA_SNAPSHOT=1 pytest tests/unit/core -k ut_mdl_06 and record a DESIGN §0 amendment."
    )


def _max_length(model: type[BaseModel], field: str) -> int:
    for meta in model.model_fields[field].metadata:
        value = getattr(meta, "max_length", None)
        if value is not None:
            return int(value)
    raise AssertionError(f"{model.__name__}.{field} has no max_length")


def test_ut_mdl_07_size_constraints_agree(settings_factory: Any) -> None:
    s = settings_factory()
    assert s.content_window_chars <= _max_length(m.SourceRecord, "page_window")
    assert s.judge_window_chars <= s.content_window_chars
    assert _max_length(m.ScoredSource, "summary") >= 500
