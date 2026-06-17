# §7 — All Pydantic v2 data models. Written first; authoritative source of truth.
# Schema changes propagate as type errors, never runtime failures.
from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Protocol, runtime_checkable

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# §7.1 Claim
# ---------------------------------------------------------------------------


class ClaimType(str, Enum):
    ECONOMIC = "economic"
    SCIENTIFIC = "scientific"
    HISTORICAL = "historical"
    POLITICAL = "political"
    MEDICAL = "medical"
    OTHER = "other"


class Claim(BaseModel):
    id: str
    text: str = Field(min_length=1, max_length=2000)
    type: ClaimType
    verifiable: bool = True
    verbatim_span: str = Field(min_length=1, max_length=2000)


# ---------------------------------------------------------------------------
# §7.2 RawSource
# ---------------------------------------------------------------------------


class RawSource(BaseModel):
    url: str  # validated as HTTP(S) URL; using str for flexibility with Pydantic HttpUrl serialisation
    title: str = Field(max_length=500)
    # max_length must be >= timeouts.content_window_chars() (the augmented keyword
    # window stored here). 4000 gives headroom for paid-model CONTENT_WINDOW_CHARS bumps.
    snippet: str = Field(min_length=20, max_length=4000)
    domain: str
    published_at: datetime | None = None
    retrieved_at: datetime


# ---------------------------------------------------------------------------
# §7.3 RankedSource
# ---------------------------------------------------------------------------


class SourceRole(str, Enum):
    SUPPORTING = "SUPPORTING"
    CONTRADICTING = "CONTRADICTING"
    NEUTRAL = "NEUTRAL"


class RankedSource(RawSource):
    credibility_score: float = Field(ge=0.0, le=10.0)
    relevance_score: float = Field(ge=0.0, le=10.0)
    recency_score: float = Field(ge=0.0, le=10.0)
    composite_score: float = Field(ge=0.0, le=10.0)
    role: SourceRole
    recency_estimated: bool = False
    summary: str = Field(max_length=500)
    domain_unknown: bool = False


# ---------------------------------------------------------------------------
# §7.4 IntraConflictResult
# ---------------------------------------------------------------------------


class SourcePair(BaseModel):
    source_a_url: str
    source_b_url: str
    conflict_description: str = Field(max_length=500)


class IntraConflictResult(BaseModel):
    claim_id: str
    intra_conflict: bool
    severity: float = Field(ge=0.0, le=1.0)
    conflict_pairs: list[SourcePair] = []


# ---------------------------------------------------------------------------
# §7.5 ConflictPair (inter-claim)
# ---------------------------------------------------------------------------


class ConflictPair(BaseModel):
    claim_a_id: str
    claim_b_id: str
    source_a_url: str
    source_b_url: str
    conflict_description: str = Field(max_length=500)
    severity: float = Field(ge=0.0, le=1.0)


# ---------------------------------------------------------------------------
# §7.6 EvidenceMetrics
# ---------------------------------------------------------------------------


class EvidenceMetrics(BaseModel):
    claim_id: str
    support_score: float = Field(ge=0.0, le=1.0)
    contradiction_score: float = Field(ge=0.0, le=1.0)
    context_risk: float = Field(ge=0.0, le=1.0)
    intra_conflict_severity: float = Field(ge=0.0, le=1.0)
    avg_credibility: float = Field(ge=0.0, le=10.0)
    agreement_factor: float  # ∈ {1.0, 0.6, 0.3} — see §9.4
    confidence: float = Field(ge=0.0, le=1.0)
    source_count: int = Field(ge=0, le=5)


# ---------------------------------------------------------------------------
# §7.7 ClaimVerdict
# ---------------------------------------------------------------------------


class Verdict(str, Enum):
    VERIFIED = "VERIFIED"
    FALSE = "FALSE"
    DISPUTED = "DISPUTED"
    MISLEADING_CONTEXT = "MISLEADING_CONTEXT"
    UNVERIFIABLE = "UNVERIFIABLE"


class ReasoningChain(BaseModel):
    step_extraction: str
    step_retrieval: str
    step_ranking: str
    step_context: str
    step_conflict: str
    step_metrics: str
    step_verdict: str
    arbiter_note: str | None = None


class ClaimVerdict(BaseModel):
    claim_id: str
    claim_text: str
    verdict: Verdict
    confidence: float = Field(ge=0.0, le=1.0)
    verdict_rule: str
    reasoning_chain: ReasoningChain
    sources: list[RankedSource] = Field(default=[], max_length=5)
    context_gap: str | None = None
    error_flag: str | None = None


# ---------------------------------------------------------------------------
# §7.8 VerificationResult
# ---------------------------------------------------------------------------


class VerificationResult(BaseModel):
    request_id: str
    source_url: str
    claims_processed: int = Field(ge=1, le=6)
    verdicts: list[ClaimVerdict] = Field(min_length=1, max_length=6)
    inter_claim_conflicts: list[ConflictPair] = []
    pipeline_duration_ms: int = Field(ge=0)
    cache_hit: bool = False
    timestamp: datetime


# ---------------------------------------------------------------------------
# §7.10 LLM Abstraction (vendor-independent)
# Vendor SDKs imported ONLY in app/utils/providers/ — NFR-13a
# ---------------------------------------------------------------------------


class LLMRole(str, Enum):
    SYSTEM = "system"
    USER = "user"


class LLMMessage(BaseModel):
    role: LLMRole
    content: str = Field(min_length=1)


class LLMResponse(BaseModel):
    content: str  # markdown fences already stripped by call_llm_with_retry
    provider: str  # e.g. "gemini" / "anthropic"
    model: str  # e.g. "gemini-2.5-flash"
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)


@runtime_checkable
class LLMProvider(Protocol):
    """Vendor-agnostic seam. Implemented in app/utils/providers/*.
    Implementations must be safe for concurrent use across requests (NFR-18)."""

    name: str

    async def generate(
        self,
        messages: list[LLMMessage],
        *,
        temperature: float,
        max_tokens: int,
        json_mode: bool = False,
    ) -> LLMResponse: ...


# ---------------------------------------------------------------------------
# Request/response models for API layer
# ---------------------------------------------------------------------------


class VerifyRequest(BaseModel):
    highlighted_text: str = Field(min_length=20, max_length=2000)
    source_url: str
