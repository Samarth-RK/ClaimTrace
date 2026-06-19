# §8.3 EvidenceRankingAgent — ranks raw evidence sources for a single claim.
# FR-16, FR-17, FR-18, FR-19: composite scoring, credibility filter, hallucination guard.
from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from app.models import (
    Claim,
    LLMMessage,
    LLMProvider,
    LLMRole,
    RankedSource,
    RawSource,
    SourceRole,
)
from app.utils import timeouts
from app.utils.domain_tiers import get_domain_credibility
from app.utils.llm import call_llm_with_retry
from app.utils.recency import compute_composite_score, get_recency_score

logger = logging.getLogger(__name__)

_SYSTEM_PROMPT = """\
You are an evidence relevance analyst. You will be given a factual claim and a list
of source snippets. Each source has pre-computed credibility_score and recency_score
that you must NOT modify.

Your task: for each source, return:
1. relevance_score (0–10): how directly this source confirms or refutes the specific claim
   10 = directly confirms or refutes with specific data matching the claim
   7–9 = strongly implies the claim's truth value
   4–6 = covers the topic but not this specific claim
   1–3 = tangentially related
   0 = not relevant

2. role: classify the source's stance toward the claim's LITERAL FACTUAL CORE — the
   specific, checkable fact being asserted — NOT toward any conclusion or implication
   the claim draws from that fact.
   Many claims combine a factual premise with an inferred conclusion (e.g. "X happened,
   which proves Y", or a true statistic used to imply causation). Judge the source
   against the FACTUAL PREMISE (X), never the conclusion (Y).
   SUPPORTING = the source affirms the literal factual core is true
   CONTRADICTING = the source shows the literal factual core ITSELF is wrong
   NEUTRAL = the source neither confirms nor refutes the literal factual core. This
     INCLUDES a source that ACCEPTS the stated fact as true but disputes, reframes, or
     adds context to the claim's implied conclusion — such a source provides context,
     it does NOT refute the stated fact, so it is NEUTRAL, never CONTRADICTING.
   Use CONTRADICTING ONLY when the source contradicts the stated fact itself.

Return a JSON array only — no markdown, no preamble:
[{"url": "...", "relevance_score": 0-10, "role": "SUPPORTING|CONTRADICTING|NEUTRAL"}, ...]

Include every input URL in your response. Do not add URLs that were not in the input.
Do not modify credibility_score or recency_score — they are pre-computed and read-only.\
"""


async def rank_evidence(
    claim: Claim,
    sources: list[RawSource],
    provider: LLMProvider,
) -> list[RankedSource]:
    """§8.3 — Rank RawSource list for a single claim; return top-5 RankedSource.

    Never raises — returns [] on unhandled failure.
    """
    try:
        async with asyncio.timeout(timeouts.ranking_hard()):
            return await _rank_evidence_inner(claim, sources, provider)
    except TimeoutError:
        logger.warning(
            "rank_evidence hard timeout (%.1fs) for claim %s",
            timeouts.ranking_hard(),
            claim.id,
        )
        return []
    except Exception as exc:
        logger.error(
            "rank_evidence unhandled exception for claim %s: %s",
            claim.id,
            type(exc).__name__,
        )
        return []


async def _rank_evidence_inner(
    claim: Claim,
    sources: list[RawSource],
    provider: LLMProvider,
) -> list[RankedSource]:
    if not sources:
        return []

    # §8.3 Hallucination Guard — valid URL set built from ALL input sources before filtering
    valid_urls: set[str] = {str(s.url) for s in sources}

    # Step 1 — Deterministic scores for all sources (§8.3, §9.1, §9.2)
    # score_map: url → (cred, domain_unknown, rec, rec_estimated, summary)
    score_map: dict[str, tuple[float, bool, float, bool, str]] = {}
    pre_scored: list[dict[str, Any]] = []

    for source in sources:
        url_str = str(source.url)
        cred, domain_unknown = get_domain_credibility(source.domain)
        rec, rec_est = get_recency_score(
            source.published_at, source.retrieved_at, claim.type
        )
        # Step 3 — the LLM relevance/role scorer (the #1 verdict input) gets the
        # full claim-relevant window (RANKING_CONTENT_CHARS, ~1800 ≈ ~450 tokens),
        # not a 600-char meta-description. Display summary stays at 500 for the UI.
        display_summary = source.snippet[:500]
        llm_content = source.snippet[: timeouts.ranking_content_chars()]
        score_map[url_str] = (cred, domain_unknown, rec, rec_est, display_summary)
        pre_scored.append(
            {
                "url": url_str,
                "title": source.title,
                "summary": llm_content,
                "credibility_score": cred,
                "recency_score": rec,
            }
        )

    # Step 2 — Exclude low-credibility sources before LLM call (FR-19, credibility < 3.0)
    pre_scored_filtered = [p for p in pre_scored if p["credibility_score"] >= 3.0]
    excluded = len(pre_scored) - len(pre_scored_filtered)
    if excluded:
        logger.info(
            "rank_evidence: excluded %d low-credibility sources for claim %s",
            excluded,
            claim.id,
        )

    # Step 2b — Cap sources sent to LLM (MAX_SOURCES_RANKED, default 15 for Flash Lite).
    # Keep the highest-credibility sources; the LLM then sorts by relevance within that set.
    cap = timeouts.max_sources_ranked()
    if len(pre_scored_filtered) > cap:
        pre_scored_filtered = sorted(
            pre_scored_filtered, key=lambda p: p["credibility_score"], reverse=True
        )[:cap]
        logger.info(
            "rank_evidence: capped to %d sources (MAX_SOURCES_RANKED) for claim %s",
            cap,
            claim.id,
        )

    if not pre_scored_filtered:
        return []

    if len(pre_scored_filtered) < 2:
        logger.warning(
            "rank_evidence: only 1 source passes credibility filter for claim %s — "
            "claim will be UNVERIFIABLE downstream",
            claim.id,
        )
        return _assemble_ranked(pre_scored_filtered, score_map, {}, sources, claim)

    # Step 3 — LLM relevance scoring and role assignment (§8.3 LLM Task)
    user_content = (
        f"Claim: {claim.text}\n"
        f"Claim type: {claim.type.value}\n\n"
        "Sources (credibility_score and recency_score are read-only):\n"
        f"{json.dumps(pre_scored_filtered, indent=2)}\n\n"
        "Return JSON array with relevance_score and role for each source."
    )
    messages = [
        LLMMessage(role=LLMRole.SYSTEM, content=_SYSTEM_PROMPT),
        LLMMessage(role=LLMRole.USER, content=user_content),
    ]

    llm_items: list[dict] = []
    try:
        async with asyncio.timeout(timeouts.ranking_soft()):
            response = await call_llm_with_retry(
                provider=provider,
                messages=messages,
                temperature=0.2,
                max_tokens=2048,
                parse_json=True,
            )
        llm_items = json.loads(response.content)
    except TimeoutError:
        logger.warning(
            "rank_evidence LLM soft timeout (%.1fs) for claim %s — defaulting to NEUTRAL",
            timeouts.ranking_soft(),
            claim.id,
        )
    except Exception as exc:
        logger.warning(
            "rank_evidence LLM call failed for claim %s: %s — defaulting to NEUTRAL",
            claim.id,
            type(exc).__name__,
        )

    # A non-list payload (e.g. LLM returned a JSON object) degrades to all-NEUTRAL
    # rather than losing the whole claim (§8.3: omitted sources → NEUTRAL, relevance 0).
    if not isinstance(llm_items, list):
        logger.warning(
            "rank_evidence: LLM returned non-list payload for claim %s — defaulting to NEUTRAL",
            claim.id,
        )
        llm_items = []

    # Step 4 — Hallucination guard + clamp + role validation (§8.3, AC-5)
    llm_by_url: dict[str, dict] = {}
    for item in llm_items:
        if not isinstance(item, dict):
            logger.warning("rank_evidence: skipping non-dict LLM item: %r", item)
            continue
        url_str = item.get("url", "")
        if url_str not in valid_urls:
            logger.warning("rank_evidence: hallucinated URL rejected: %s", url_str)
            continue
        try:
            raw_rel = float(item.get("relevance_score", 0.0))
        except (TypeError, ValueError):
            logger.warning(
                "rank_evidence: non-numeric relevance_score for %s — defaulting to 0.0",
                url_str,
            )
            raw_rel = 0.0
        if not (0.0 <= raw_rel <= 10.0):
            logger.warning(
                "rank_evidence: relevance_score %.1f out of range for %s — clamping",
                raw_rel,
                url_str,
            )
        item["relevance_score"] = max(0.0, min(10.0, raw_rel))
        raw_role = item.get("role", "NEUTRAL")
        if raw_role not in ("SUPPORTING", "CONTRADICTING", "NEUTRAL"):
            logger.warning(
                "rank_evidence: invalid role '%s' for %s — defaulting to NEUTRAL",
                raw_role,
                url_str,
            )
            item["role"] = "NEUTRAL"
        llm_by_url[url_str] = item

    # Step 5 — Composite scores + top-5 selection (§8.3, §9.2)
    return _assemble_ranked(pre_scored_filtered, score_map, llm_by_url, sources, claim)


def _assemble_ranked(
    filtered: list[dict[str, Any]],
    score_map: dict[str, tuple[float, bool, float, bool, str]],
    llm_by_url: dict[str, dict],
    sources: list[RawSource],
    claim: Claim,
) -> list[RankedSource]:
    """Build RankedSource list sorted by composite_score descending, capped at 5."""
    raw_by_url = {str(s.url): s for s in sources}
    ranked: list[RankedSource] = []

    for item in filtered:
        url_str = item["url"]
        cred, domain_unknown, rec, rec_est, summary = score_map[url_str]
        llm = llm_by_url.get(url_str, {})
        rel = float(llm.get("relevance_score", 0.0))
        raw_role = llm.get("role", "NEUTRAL")
        try:
            role = SourceRole(raw_role)
        except ValueError:
            role = SourceRole.NEUTRAL

        composite = compute_composite_score(cred, rel, rec, claim.type)
        raw = raw_by_url[url_str]
        ranked.append(
            RankedSource(
                url=raw.url,
                title=raw.title,
                snippet=raw.snippet,
                domain=raw.domain,
                published_at=raw.published_at,
                retrieved_at=raw.retrieved_at,
                credibility_score=cred,
                relevance_score=rel,
                recency_score=rec,
                composite_score=min(composite, 10.0),
                role=role,
                recency_estimated=rec_est,
                summary=summary,
                domain_unknown=domain_unknown,
            )
        )

    ranked.sort(key=lambda s: s.composite_score, reverse=True)
    return _reserve_opposing_slot(ranked)


def _reserve_opposing_slot(ranked: list[RankedSource]) -> list[RankedSource]:
    """Step 2 (handoff Option 1) — guarantee the top-5 includes a CONTRADICTING source
    when one exists anywhere in the ranked pool, so the verdict judge can see both sides
    of a genuinely-disputed claim.

    Rationale (confirmed DISPUTED root cause): for contested claims the dissenting
    sources tend to score lower on credibility/composite and get out-ranked out of the
    top-5, leaving the judge an all-supporting view → DISPUTED can never be detected.
    When the natural top-5 has no CONTRADICTING source but one exists below the cut,
    swap the weakest top-5 source for the highest-composite opposing source. No-op when
    the top-5 already contains dissent, or when no dissent exists anywhere.
    """
    top5 = ranked[:5]
    if len(ranked) <= 5:
        return top5
    if any(s.role == SourceRole.CONTRADICTING for s in top5):
        return top5
    overflow_contra = [s for s in ranked[5:] if s.role == SourceRole.CONTRADICTING]
    if not overflow_contra:
        return top5
    best_contra = max(overflow_contra, key=lambda s: s.composite_score)
    reserved = top5[:4] + [best_contra]
    reserved.sort(key=lambda s: s.composite_score, reverse=True)
    return reserved
