# §5.1, §12, §13 — Pipeline coordinator. Wired incrementally across phases.
# Phase 4: extraction + retrieval + ranking + context (asyncio.gather per-claim)
# Phase 4.5: adds intra_claim_conflict to the gather batch
# Phase 5: adds cross_reference after per-claim block
# Phase 6: adds verdict_synthesizer; returns VerificationResult
import asyncio
import logging
import time
import uuid
from datetime import datetime, timezone

from app.models import (
    Claim,
    ClaimVerdict,
    ConflictPair,
    IntraConflictResult,
    LLMProvider,
    VerificationResult,
)
from app.agents.claim_extraction import extract_claims
from app.agents.evidence_retrieval import retrieve_evidence
from app.agents.evidence_ranking import rank_evidence
from app.agents.context_analysis import analyse_context
from app.agents.intra_claim_conflict import detect_intra_conflict
from app.agents.cross_reference import cross_reference
from app.agents.verdict_synthesizer import synthesise_verdict, build_error_verdict
from app.config import get_config
from app.utils import timeouts

logger = logging.getLogger(__name__)


async def _process_single_claim(
    claim: Claim,
    provider: LLMProvider,
    config: dict,
) -> dict:
    """Run the per-claim parallel pipeline for one claim.

    Returns a dict with keys: claim, ranked_sources, context_gap,
    intra_conflict_result, error.
    On timeout or any failure: returns UNVERIFIABLE signal dict with
    conservative intra_conflict_result (intra_conflict=False, severity=0.0).
    Spec ref: §13.2 soft-budget timeout ladder, NFR-3, NFR-6
    """
    _conflict_default = IntraConflictResult(
        claim_id=claim.id,
        intra_conflict=False,
        severity=0.0,
        conflict_pairs=[],
    )
    try:
        async with asyncio.timeout(
            timeouts.per_claim_hard()
        ):  # hard per-claim cap (NFR-3)
            # Phase 2: retrieval (soft 2.0s budget enforced inside agent)
            raw_sources = await retrieve_evidence(
                claim=claim,
                provider=provider,
                serper_api_key=config["SERPER_API_KEY"],
                brave_api_key=config.get("BRAVE_API_KEY"),
            )

            # Phase 3: ranking (soft 1.5s budget enforced inside agent)
            ranked_sources = await rank_evidence(
                claim=claim,
                sources=raw_sources,
                provider=provider,
            )

            # Phase 4 + 4.5: context analysis and intra-conflict run concurrently
            # (§13.2: both have 1.5s soft budgets enforced inside their agents)
            context_gap, intra_conflict_result = await asyncio.gather(
                analyse_context(
                    claim=claim,
                    ranked_sources=ranked_sources,
                    provider=provider,
                ),
                detect_intra_conflict(
                    claim=claim,
                    ranked_sources=ranked_sources,
                    provider=provider,
                ),
            )

            return {
                "claim": claim,
                "ranked_sources": ranked_sources,
                "context_gap": context_gap,
                "intra_conflict_result": intra_conflict_result,
                "error": None,
            }

    except asyncio.TimeoutError:
        logger.warning(
            "Claim %s timed out (per-claim hard cap) — returning UNVERIFIABLE", claim.id
        )
        return {
            "claim": claim,
            "ranked_sources": [],
            "context_gap": None,
            "intra_conflict_result": _conflict_default,
            "error": "timeout",
        }
    except Exception as e:
        logger.error("Claim %s failed with unexpected error: %s", claim.id, e)
        return {
            "claim": claim,
            "ranked_sources": [],
            "context_gap": None,
            "intra_conflict_result": _conflict_default,
            "error": str(e),
        }


async def _build_error_verdict_async(claim_result: dict) -> ClaimVerdict:
    """Async wrapper for build_error_verdict — allows use in asyncio.gather."""
    return build_error_verdict(
        claim=claim_result["claim"],
        error_flag=claim_result["error"],
    )


async def run_pipeline(
    highlighted_text: str,
    source_url: str,
    provider: LLMProvider,
) -> VerificationResult | dict:
    """Main pipeline entry point (Phase 6).

    Returns VerificationResult on success, or a sentinel dict on early exit:
      {"error": "language_not_supported"} — non-English input
      {"error": "llm_unavailable"}        — LLM provider down at extraction (NFR-8a)
      {"error": "no_claims"}             — no falsifiable claims found
    """
    start = time.monotonic()
    config = get_config()
    request_id = str(uuid.uuid4())

    logger.info("Pipeline start request_id=%s source_url=%s", request_id, source_url)

    # ── Step 1: Claim extraction (sequential) ─────────────────────────────────
    extraction_result = await extract_claims(
        highlighted_text=highlighted_text,
        provider=provider,
    )

    if extraction_result == "language_not_supported":
        return {"error": "language_not_supported"}

    # §10 / NFR-8a — extraction-stage LLM outage: distinct from no_claims so the
    # API can return a retriable 503 instead of a misleading 422 "no claims".
    if extraction_result == "llm_unavailable":
        return {"error": "llm_unavailable"}

    claims: list[Claim] = extraction_result

    if not claims:
        return {"error": "no_claims"}

    # ── Step 2: Per-claim parallel pipeline ───────────────────────────────────
    # One claim's failure does not affect others (NFR-6)
    claim_tasks = [_process_single_claim(claim, provider, config) for claim in claims]
    claim_results = await asyncio.gather(*claim_tasks)

    # ── Step 3: Cross-reference (FR-23 — only when claims_processed >= 2) ────
    cross_conflicts: list[ConflictPair] = []
    if len(claims) >= 2:
        claim_sources = {cr["claim"].id: cr["ranked_sources"] for cr in claim_results}
        cross_conflicts = await cross_reference(claim_sources, provider)

    # ── Step 4: Verdict synthesis (per-claim, parallel) ───────────────────────
    verdict_tasks = []
    for cr in claim_results:
        if cr["error"] is not None:
            verdict_tasks.append(_build_error_verdict_async(cr))
        else:
            verdict_tasks.append(
                synthesise_verdict(
                    claim=cr["claim"],
                    ranked_sources=cr["ranked_sources"],
                    context_gap=cr["context_gap"],
                    intra_conflict_result=cr["intra_conflict_result"],
                    cross_conflicts=cross_conflicts,
                    provider=provider,
                )
            )

    verdicts: list[ClaimVerdict] = list(await asyncio.gather(*verdict_tasks))

    pipeline_duration_ms = int((time.monotonic() - start) * 1000)
    logger.info(
        "Pipeline complete request_id=%s claims=%d cross_conflicts=%d verdicts=%d duration_ms=%d",
        request_id,
        len(claims),
        len(cross_conflicts),
        len(verdicts),
        pipeline_duration_ms,
    )

    return VerificationResult(
        request_id=request_id,
        source_url=source_url,
        claims_processed=len(claims),
        verdicts=verdicts,
        inter_claim_conflicts=cross_conflicts,
        pipeline_duration_ms=pipeline_duration_ms,
        timestamp=datetime.now(timezone.utc),
    )
