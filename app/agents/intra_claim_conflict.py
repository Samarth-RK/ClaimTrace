# §8.5 IntraClaimConflictAgent — detects conflicts between credible sources for a single claim.
# FR-22, FR-24: emits conflict signals only; does NOT decide verdicts.
from __future__ import annotations

import asyncio
import json
import logging

from app.models import (
    Claim,
    IntraConflictResult,
    LLMMessage,
    LLMProvider,
    LLMRole,
    RankedSource,
    SourcePair,
)
from app.utils import timeouts
from app.utils.llm import call_llm_with_retry

logger = logging.getLogger(__name__)

# §8.5 Deterministic: hardcoded constant — never configurable, never LLM-determined
_CREDIBILITY_THRESHOLD = 6.0

_SYSTEM_PROMPT = """\
You are a source conflict analyst. You will be given a factual claim and a list
of evidence sources, all with credibility_score > 6.0 (credible sources only).

Your task: determine whether any two sources reach conflicting conclusions about
this specific claim.

A conflict exists when:
- Source A supports the claim AND Source B contradicts it, OR
- Source A and Source B assert directly contradictory factual data about the
  same subject relevant to this claim

Do NOT flag:
- Sources that simply cover different aspects of the topic
- Sources from different time periods reporting different data
  (unless the difference is directly contradictory for the same time period)
- Sources where one has more detail than the other

If a conflict is detected, return:
{
  "intra_conflict": true,
  "severity": <float 0.0-1.0>,
  "conflict_pairs": [
    {
      "source_a_url": "...",
      "source_b_url": "...",
      "conflict_description": "one sentence describing the specific contradiction"
    }
  ]
}

Severity guide:
  0.5 = minor inconsistency between sources (different figures for same metric)
  0.7 = meaningful contradiction (one supports, one contradicts the claim)
  0.8+ = direct contradiction between two authoritative sources (both cred > 8.0)
  1.0 = complete factual opposition from two maximally credible sources

If no conflict is detected, return:
{
  "intra_conflict": false,
  "severity": 0.0,
  "conflict_pairs": []
}

Return JSON only — no markdown, no preamble.\
"""


async def detect_intra_conflict(
    claim: Claim,
    ranked_sources: list[RankedSource],
    provider: LLMProvider,
) -> IntraConflictResult:
    """§8.5 — Detect intra-source conflicts for a single claim.

    Returns IntraConflictResult. Never raises — returns the conservative default
    (intra_conflict=False, severity=0.0, conflict_pairs=[]) on any failure so that
    a detection error never suppresses a verdict that would otherwise fire.
    """
    _default = IntraConflictResult(
        claim_id=claim.id,
        intra_conflict=False,
        severity=0.0,
        conflict_pairs=[],
    )
    try:
        # Step 1 — Credibility threshold pre-filter (§8.5 Deterministic)
        # Only sources with credibility_score > 6.0 are eligible for conflict detection.
        # Threshold is a hardcoded constant — not configurable, never LLM-determined.
        eligible = [
            s for s in ranked_sources if s.credibility_score > _CREDIBILITY_THRESHOLD
        ]
        if len(eligible) < 2:
            return _default

        # Step 2 — Build eligible source payload for LLM
        eligible_sources = [
            {
                "url": str(s.url),
                "title": s.title,
                "summary": s.summary,
                "credibility_score": s.credibility_score,
                "role": s.role.value,
            }
            for s in eligible
        ]
        valid_urls = {item["url"] for item in eligible_sources}

        user_content = (
            f"Claim: {claim.text}\n\n"
            f"Eligible sources (credibility_score > 6.0):\n"
            f"{json.dumps(eligible_sources, indent=2)}\n\n"
            "Are there any conflicting conclusions between these sources about this specific claim?"
        )
        messages = [
            LLMMessage(role=LLMRole.SYSTEM, content=_SYSTEM_PROMPT),
            LLMMessage(role=LLMRole.USER, content=user_content),
        ]

        # Step 3 — LLM conflict detection (§8.5 LLM Task, §13.2 1.5s soft budget)
        async with asyncio.timeout(timeouts.intra_soft()):
            response = await call_llm_with_retry(
                provider=provider,
                messages=messages,
                temperature=0.2,
                max_tokens=1024,
                parse_json=True,
            )

        # Step 4 — Hallucination guard: validate LLM output (§8.5 Hallucination Guard)
        data = json.loads(response.content)

        # 4a: clamp severity into [0.0, 1.0]
        raw_severity = float(data.get("severity", 0.0))
        if not (0.0 <= raw_severity <= 1.0):
            logger.warning(
                "detect_intra_conflict: severity %.2f out of range for claim %s — clamping",
                raw_severity,
                claim.id,
            )
        severity = max(0.0, min(1.0, raw_severity))

        # 4b/c: validate each SourcePair URL against the input set
        raw_pairs = data.get("conflict_pairs", [])
        validated_pairs: list[SourcePair] = []
        for pair in raw_pairs:
            url_a = pair.get("source_a_url", "")
            url_b = pair.get("source_b_url", "")
            if url_a not in valid_urls:
                logger.warning(
                    "detect_intra_conflict: hallucinated source_a_url rejected for claim %s: %s",
                    claim.id,
                    url_a,
                )
                continue
            if url_b not in valid_urls:
                logger.warning(
                    "detect_intra_conflict: hallucinated source_b_url rejected for claim %s: %s",
                    claim.id,
                    url_b,
                )
                continue
            validated_pairs.append(
                SourcePair(
                    source_a_url=url_a,
                    source_b_url=url_b,
                    conflict_description=str(pair.get("conflict_description", ""))[
                        :500
                    ],
                )
            )

        if raw_pairs and not validated_pairs:
            logger.warning(
                "detect_intra_conflict: all %d pair(s) rejected (hallucinated URLs) for claim %s",
                len(raw_pairs),
                claim.id,
            )
            return _default

        intra_conflict = bool(data.get("intra_conflict", False)) and bool(
            validated_pairs
        )

        return IntraConflictResult(
            claim_id=claim.id,
            intra_conflict=intra_conflict,
            severity=severity if intra_conflict else 0.0,
            conflict_pairs=validated_pairs,
        )

    except Exception as exc:
        logger.error(
            "detect_intra_conflict: exception for claim %s: %s — returning conservative default",
            claim.id,
            type(exc).__name__,
        )
        return _default
