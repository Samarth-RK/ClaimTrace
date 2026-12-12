"""Domain models (DESIGN §7.4): Claim … VerificationResult."""

from typing import Literal

from pydantic import AwareDatetime, Field

from claimtrace_agent.models.common import (
    Checkability,
    ClaimType,
    ConflictKind,
    ConflictLeaning,
    ContextArchetype,
    Degradation,
    ErrorFlag,
    FetchStatus,
    RequestErrorCode,
    SearchBackendName,
    SearchPurpose,
    Stance,
    StrictModel,
    Verdict,
    VerdictBasis,
)
from claimtrace_agent.models.trace import TraceSummary

CLAIM_ID_PATTERN = r"^c[1-6]$"
SOURCE_ID_PATTERN = r"^S[1-9][0-9]{0,2}$"


class Claim(StrictModel):  # DESIGN §7.4
    id: str = Field(pattern=CLAIM_ID_PATTERN)
    text: str = Field(min_length=10, max_length=500)
    type: ClaimType
    verbatim_span: str = Field(min_length=3, max_length=300)
    literal_core: str = Field(min_length=5, max_length=500)
    implied_conclusion: str | None = Field(default=None, max_length=300)
    checkability_hint: Checkability = Checkability.CHECKABLE
    context_cues: list[str] = []


class SearchHit(StrictModel):  # DESIGN §7.4
    url: str
    title: str = Field(max_length=500)
    snippet: str = Field(max_length=1000)
    domain: str
    published_at: AwareDatetime | None = None
    position: int = Field(ge=1)
    backend: SearchBackendName


class QueryRecord(StrictModel):  # DESIGN §7.4
    query: str = Field(max_length=300)
    purpose: SearchPurpose
    backend: SearchBackendName | None
    result_count: int = Field(ge=0)
    new_source_ids: list[str] = []
    issued_by: Literal["seed", "researcher", "conflict_auditor"]
    round: int = Field(ge=1, le=2)
    error: str | None = Field(default=None, max_length=200)
    snapshot_hit: bool | None = None


class SourceRecord(StrictModel):  # DESIGN §7.4 — one ledger entry
    source_id: str = Field(pattern=SOURCE_ID_PATTERN)
    url: str
    canonical_url: str
    title: str = Field(max_length=500)
    domain: str
    snippet: str = Field(max_length=1000)
    published_at: AwareDatetime | None = None
    retrieved_at: AwareDatetime
    credibility_score: float = Field(ge=0.0, le=10.0)
    credibility_tier: str
    domain_unknown: bool
    found_by: list[str] = []
    first_purpose: SearchPurpose
    fetch_status: FetchStatus = FetchStatus.NOT_FETCHED
    page_window: str | None = Field(default=None, max_length=4000)


class EvidenceBundle(StrictModel):  # DESIGN §7.4
    claim_id: str
    sources: list[SourceRecord] = Field(max_length=12)
    queries: list[QueryRecord] = []
    counter_evidence_found: bool = False
    coverage_notes: str = Field(default="", max_length=500)
    research_rounds: int = Field(default=1, ge=1, le=2)
    degradations: list[Degradation] = []
    error_flag: ErrorFlag | None = None


class SourceAssessment(StrictModel):  # DESIGN §7.4
    source_id: str = Field(pattern=SOURCE_ID_PATTERN)
    relevance_score: float = Field(ge=0.0, le=10.0)
    stance: Stance
    core_stance: Stance
    evidence_quote: str = Field(default="", max_length=300)
    rationale: str = Field(max_length=240)


class ContextAssessment(StrictModel):  # DESIGN §7.4
    present: bool
    archetype: ContextArchetype | None = None
    severity: float = Field(default=0.0, ge=0.0, le=1.0)
    missing_context: str | None = Field(default=None, max_length=300)
    grounding_source_ids: list[str] = []
    grounded: bool = False


class EvidenceAssessment(StrictModel):  # DESIGN §7.4
    claim_id: str
    assessments: list[SourceAssessment]
    context: ContextAssessment


class ScoredSource(StrictModel):  # DESIGN §7.4 — v1 RankedSource-compatible + v2 fields
    source_id: str
    url: str
    title: str
    snippet: str
    domain: str
    published_at: AwareDatetime | None
    retrieved_at: AwareDatetime
    credibility_score: float = Field(ge=0.0, le=10.0)
    relevance_score: float = Field(ge=0.0, le=10.0)
    recency_score: float = Field(ge=0.0, le=10.0)
    composite_score: float = Field(ge=0.0, le=10.0)
    role: Stance
    core_stance: Stance
    recency_estimated: bool
    summary: str = Field(max_length=500)
    domain_unknown: bool
    credibility_tier: str
    evidence_quote: str = Field(default="", max_length=300)
    stance_rationale: str = Field(default="", max_length=240)


class SourcePair(StrictModel):  # DESIGN §7.4
    source_a_id: str
    source_b_id: str
    source_a_url: str
    source_b_url: str
    conflict_description: str = Field(max_length=500)


class IntraConflictResult(StrictModel):  # DESIGN §7.4
    claim_id: str
    audited: bool
    intra_conflict: bool = False
    severity: float = Field(default=0.0, ge=0.0, le=1.0)
    kind: ConflictKind | None = None
    conflict_pairs: list[SourcePair] = []
    leaning: ConflictLeaning | None = None
    adjudication_note: str | None = Field(default=None, max_length=600)
    adjudication_source_ids: list[str] = []


class ConflictPair(StrictModel):  # DESIGN §7.4 — inter-claim
    claim_a_id: str
    claim_b_id: str
    source_a_id: str
    source_b_id: str
    source_a_url: str
    source_b_url: str
    conflict_description: str = Field(max_length=500)
    severity: float = Field(ge=0.0, le=1.0)


class EvidenceMetrics(StrictModel):  # DESIGN §7.4
    claim_id: str
    source_count: int = Field(ge=0, le=5)
    support_count: int
    contradict_count: int
    neutral_count: int
    support_score: float = Field(ge=0.0, le=1.0)
    contradiction_score: float = Field(ge=0.0, le=1.0)
    core_support_score: float = Field(ge=0.0, le=1.0)
    core_contradiction_score: float = Field(ge=0.0, le=1.0)
    context_risk: float = Field(ge=0.0, le=1.0)
    intra_conflict_severity: float = Field(ge=0.0, le=1.0)
    max_cross_conflict_severity: float = Field(ge=0.0, le=1.0)
    avg_credibility: float = Field(ge=0.0, le=10.0)
    agreement_factor: float
    confidence: float = Field(ge=0.0, le=1.0)
    any_domain_unknown: bool
    true_premise_signal: bool


class AdvisoryVerdict(StrictModel):  # DESIGN §7.4
    verdict: Verdict
    rule: str = Field(max_length=400)
    conditions: dict[str, bool]


class JudgeDecision(StrictModel):  # DESIGN §7.4
    verdict: Verdict
    verdict_basis: VerdictBasis
    checkability: Checkability
    confidence: float = Field(ge=0.0, le=1.0)
    reasoning: str = Field(min_length=20, max_length=900)
    missing_context: str | None = Field(default=None, max_length=300)
    key_source_ids: list[str] = Field(default=[], max_length=5)


class ResearchRequest(StrictModel):  # DESIGN §7.4
    target: Literal["counter", "context", "authoritative", "recency", "other"]
    missing: str = Field(min_length=10, max_length=300)
    suggested_queries: list[str] = Field(min_length=1, max_length=3)


class ReasoningChain(StrictModel):  # DESIGN §7.4 — v1-compatible
    step_extraction: str
    step_retrieval: str
    step_ranking: str
    step_context: str
    step_conflict: str
    step_metrics: str
    step_verdict: str
    arbiter_note: str | None = None


class ClaimVerdict(StrictModel):  # DESIGN §7.4
    # v1 fields
    claim_id: str
    claim_text: str
    verdict: Verdict
    confidence: float = Field(ge=0.0, le=1.0)
    verdict_rule: str
    reasoning_chain: ReasoningChain
    sources: list[ScoredSource] = Field(default=[], max_length=5)
    context_gap: str | None = None
    error_flag: ErrorFlag | None = None
    # v2 fields
    claim_type: ClaimType
    verdict_basis: VerdictBasis
    checkability: Checkability
    advisory_verdict: Verdict | None = None
    rule_agrees: bool | None = None
    floor_applied: bool = False
    confidence_source: Literal["calibrated_llm", "deterministic", "none"]
    judge_reasoning: str | None = None
    missing_context: str | None = None
    # DESIGN §9, §0 wp7.5 (WP5 Q3) — copied from the Claim so the UI can quote "literally stated"
    # vs "what it implies" for MISLEADING_CONTEXT without re-deriving them
    literal_core: str | None = Field(default=None, max_length=500)
    implied_conclusion: str | None = Field(default=None, max_length=300)
    metrics: EvidenceMetrics | None = None
    context: ContextAssessment | None = None
    intra_conflict: IntraConflictResult | None = None
    queries: list[QueryRecord] = []
    research_rounds: int = 1
    degradations: list[str] = []
    consistency_warnings: list[str] = []


class VerificationResult(StrictModel):  # DESIGN §7.4
    request_id: str
    source_url: str
    claims_processed: int = Field(ge=1, le=6)
    verdicts: list[ClaimVerdict] = Field(min_length=1, max_length=6)
    inter_claim_conflicts: list[ConflictPair] = []
    pipeline_duration_ms: int = Field(ge=0)
    cache_hit: bool = False
    timestamp: AwareDatetime
    schema_version: Literal["agentic-1"] = "agentic-1"
    prompt_version: str
    trace: TraceSummary


class RequestFailure(StrictModel):  # DESIGN §7.4 — typed replacement for v1 sentinel dicts (L-36)
    code: RequestErrorCode
    detail: str = Field(max_length=300)
