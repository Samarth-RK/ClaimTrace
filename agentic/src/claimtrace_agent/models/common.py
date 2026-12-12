"""Shared enums (DESIGN §7.1). Pure: imports nothing else from the package."""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict


class StrictModel(BaseModel):
    """DESIGN §7 conventions: extra fields forbidden, mutable instances."""

    model_config = ConfigDict(extra="forbid", frozen=False)


class Verdict(StrEnum):  # DESIGN §7.1
    VERIFIED = "VERIFIED"
    FALSE = "FALSE"
    DISPUTED = "DISPUTED"
    MISLEADING_CONTEXT = "MISLEADING_CONTEXT"
    UNVERIFIABLE = "UNVERIFIABLE"


class VerdictBasis(StrEnum):  # DESIGN §7.1
    NOT_CHECKABLE = "not_checkable"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"
    EVIDENCE_SUPPORTS = "evidence_supports"
    EVIDENCE_REFUTES = "evidence_refutes"
    EVIDENCE_SPLIT = "evidence_split"
    TRUE_BUT_INCOMPLETE = "true_but_incomplete"
    SYSTEM_ERROR = "system_error"


class ClaimType(StrEnum):  # DESIGN §7.1
    ECONOMIC = "economic"
    SCIENTIFIC = "scientific"
    HISTORICAL = "historical"
    POLITICAL = "political"
    MEDICAL = "medical"
    OTHER = "other"


class Stance(StrEnum):  # DESIGN §7.1
    SUPPORTING = "SUPPORTING"
    CONTRADICTING = "CONTRADICTING"
    NEUTRAL = "NEUTRAL"


class Checkability(StrEnum):  # DESIGN §7.1
    CHECKABLE = "checkable"
    FUTURE_PREDICTION = "future_prediction"
    UNFALSIFIABLE = "unfalsifiable"
    PRIVATE_OR_UNKNOWABLE = "private_or_unknowable"


class ModelTier(StrEnum):  # DESIGN §7.1
    FAST = "fast"
    SMART = "smart"


class SearchPurpose(StrEnum):  # DESIGN §7.1
    DIRECT = "direct"
    OFFICIAL = "official"
    COUNTER = "counter"
    CONTEXT = "context"
    FOLLOWUP = "followup"
    ADJUDICATION = "adjudication"


class ContextArchetype(StrEnum):  # DESIGN §7.1
    MISSING_DENOMINATOR = "missing_denominator"
    BASE_RATE_FALLACY = "base_rate_fallacy"
    CORRELATION_AS_CAUSATION = "correlation_as_causation"
    CHERRY_PICKED_TIMEFRAME = "cherry_picked_timeframe"
    MISSING_COMPARISON_BASELINE = "missing_comparison_baseline"
    MISSING_METHODOLOGY = "missing_methodology"
    ABSOLUTE_OVERSTATEMENT = "absolute_overstatement"
    UNSUPPORTED_IMPLICATION = "unsupported_implication"


class ConflictKind(StrEnum):  # DESIGN §7.1
    FACTUAL = "factual"
    METHODOLOGICAL = "methodological"
    TEMPORAL = "temporal"
    SCOPE = "scope"


class ConflictLeaning(StrEnum):  # DESIGN §7.1
    SUPPORTS = "supports"
    REFUTES = "refutes"
    GENUINELY_SPLIT = "genuinely_split"
    UNCLEAR = "unclear"


class ErrorFlag(StrEnum):  # DESIGN §7.1 — per-claim fatal flag (one meaning each; L-16)
    TIMEOUT = "timeout"
    SOURCE_ERROR = "source_error"
    LLM_UNAVAILABLE = "llm_unavailable"
    LLM_PARSE_ERROR = "llm_parse_error"
    LLM_VALIDATION_ERROR = "llm_validation_error"
    LLM_REFUSAL = "llm_refusal"
    BUDGET_EXHAUSTED = "budget_exhausted"
    INTERNAL_ERROR = "internal_error"


class Degradation(StrEnum):  # DESIGN §7.1 — per-claim NON-fatal flags
    SEARCH_FALLBACK_USED = "search_fallback_used"
    SEARCH_PARTIAL = "search_partial"
    FETCH_PARTIAL = "fetch_partial"
    RESEARCH_DEFAULTED = "research_defaulted"
    ANALYSIS_DEFAULTED = "analysis_defaulted"
    CONFLICT_AUDIT_DEFAULTED = "conflict_audit_defaulted"
    CROSS_CLAIM_FAILED = "cross_claim_failed"
    RE_RESEARCH_SKIPPED = "re_research_skipped"
    SNAPSHOT_MISS = "snapshot_miss"
    JUDGE_FORCED = "judge_forced"
    CONSISTENCY_WARNING = "consistency_warning"


class RequestErrorCode(StrEnum):  # DESIGN §7.1
    VALIDATION_ERROR = "validation_error"
    LANGUAGE_NOT_SUPPORTED = "language_not_supported"
    NO_CLAIMS = "no_claims"
    FORBIDDEN_ORIGIN = "forbidden_origin"
    RATE_LIMIT_EXCEEDED = "rate_limit_exceeded"
    LLM_UNAVAILABLE = "llm_unavailable"
    SERVICE_BUSY = "service_busy"
    NOT_READY = "not_ready"
    INTERNAL_ERROR = "internal_error"
    NOT_FOUND = "not_found"  # DESIGN §0 wp7.1 — 404/405 routing errors
    UNAUTHORIZED = "unauthorized"  # DESIGN §0 wp7.1 — bad /metrics bearer token


class AgentName(StrEnum):  # DESIGN §7.1
    CLAIM_EXTRACTOR = "claim_extractor"
    RESEARCHER = "researcher"
    EVIDENCE_ANALYST = "evidence_analyst"
    CONFLICT_AUDITOR = "conflict_auditor"
    CROSS_CLAIM_AUDITOR = "cross_claim_auditor"
    VERDICT_JUDGE = "verdict_judge"


class Stage(StrEnum):  # DESIGN §7.1
    INTAKE = "intake"
    EXTRACTION = "extraction"
    RESEARCH = "research"
    FETCH = "fetch"
    ANALYSIS = "analysis"
    CONFLICT_AUDIT = "conflict_audit"
    CROSS_CLAIM_AUDIT = "cross_claim_audit"
    JUDGEMENT = "judgement"
    RE_RESEARCH = "re_research"
    ASSEMBLY = "assembly"


class SearchBackendName(StrEnum):  # DESIGN §7.1
    SERPER = "serper"
    TAVILY = "tavily"
    BRAVE = "brave"
    SNAPSHOT = "snapshot"


class FetchStatus(StrEnum):  # DESIGN §7.1
    NOT_FETCHED = "not_fetched"
    OK = "ok"
    FAILED = "failed"
    BLOCKED = "blocked"
    NOT_USEFUL = "not_useful"
    SNAPSHOT_MISS = "snapshot_miss"
