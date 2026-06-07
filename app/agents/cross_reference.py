# §8.6 CrossReferenceAgent — detects inter-claim conflicts between evidence sources.
# FR-23, FR-24: runs only when claims_processed >= 2; emits signals only; no verdict logic.
from __future__ import annotations

import asyncio
import json
import logging

from app.models import (
    ConflictPair,
    LLMMessage,
    LLMProvider,
    LLMRole,
    RankedSource,
)
from app.utils import timeouts
from app.utils.llm import call_llm_with_retry

logger = logging.getLogger(__name__)

_SYSTEM_PROMPT = """\
You are an inter-claim conflict analyst. You will be given multiple claims and their
respective evidence sources. Your task is to find pairs of sources — one from one
claim's evidence and one from a DIFFERENT claim's evidence — that make directly
contradictory factual assertions about the same specific fact, figure, or event.

A cross-claim conflict exists when:
- Source from Claim A and Source from Claim B directly contradict each other on
  the same specific fact or figure

Do NOT flag:
- Sources that merely cover different topics or aspects
- Sources from different time periods (unless contradictory for the same period)
- Sources that differ only in level of detail
- A source that appears in multiple claims' evidence sets (it cannot conflict with itself)

For each contradictory pair return:
{
  "claim_a_id": "...",
  "claim_b_id": "...",
  "source_a_url": "...",
  "source_b_url": "...",
  "conflict_description": "one sentence describing the specific contradiction",
  "severity": <float 0.0-1.0>
}

Severity guide:
  0.5 = minor factual difference that could be reconciled
  0.7 = meaningful contradiction between sources supporting different claims
  0.9+ = direct, irreconcilable factual opposition between authoritative sources

Return a JSON object:
{
  "conflict_pairs": [ ... ]
}

If no cross-claim conflicts exist:
{
  "conflict_pairs": []
}

Return JSON only — no markdown, no preamble.\
"""


async def cross_reference(
    claim_sources: dict[str, list[RankedSource]],
    provider: LLMProvider,
) -> list[ConflictPair]:
    """§8.6 — Detect inter-claim conflicts across all claims' ranked sources.

    Returns list[ConflictPair]. Never raises — returns empty list on any failure
    (conservative default) so that detection errors never block verdict synthesis.
    Spec refs: FR-23, §8.6, asyncio.timeout(2.5s).
    """
    try:
        # Step 1 — Guard: need at least 2 claims with non-empty source sets
        # (deterministic, no LLM; avoids unnecessary API calls on sparse pipelines)
        claims_with_sources = {cid: srcs for cid, srcs in claim_sources.items() if srcs}
        if len(claims_with_sources) < 2:
            return []

        # Step 2 — Build URL lookup tables and per-claim payload for the LLM.
        # Dedup: URLs appearing in multiple claim sets are tracked to all their
        # claim IDs so that same-source pairs can be rejected in the guard step.
        url_to_source: dict[str, RankedSource] = {}
        url_to_claim_ids: dict[str, set[str]] = {}

        claims_payload = []
        for claim_id, sources in claims_with_sources.items():
            for source in sources:
                url = str(source.url)
                url_to_source[url] = source
                url_to_claim_ids.setdefault(url, set()).add(claim_id)
            claims_payload.append(
                {
                    "claim_id": claim_id,
                    "sources": [
                        {
                            "url": str(s.url),
                            "title": s.title,
                            "summary": s.summary,
                            "credibility_score": s.credibility_score,
                            "role": s.role.value,
                        }
                        for s in sources
                    ],
                }
            )

        valid_urls = set(url_to_source.keys())

        user_content = (
            f"Below are {len(claims_with_sources)} claims and their evidence sets.\n\n"
            f"{json.dumps(claims_payload, indent=2)}\n\n"
            "Find all cross-claim contradictions: source pairs from DIFFERENT claims "
            "that make directly contradictory factual assertions about the same subject."
        )
        messages = [
            LLMMessage(role=LLMRole.SYSTEM, content=_SYSTEM_PROMPT),
            LLMMessage(role=LLMRole.USER, content=user_content),
        ]

        # Step 3 — LLM cross-reference detection (§8.6 timeout: 2.5s)
        async with asyncio.timeout(timeouts.crossref()):
            response = await call_llm_with_retry(
                provider=provider,
                messages=messages,
                temperature=0.2,
                max_tokens=1024,
                parse_json=True,
            )

        # Step 4 — Hallucination guard: validate LLM output (§8.6 Hallucination Guard)
        data = json.loads(response.content)
        raw_pairs = data.get("conflict_pairs", [])

        validated_pairs: list[ConflictPair] = []
        for pair in raw_pairs:
            claim_a_id = pair.get("claim_a_id", "")
            claim_b_id = pair.get("claim_b_id", "")
            url_a = pair.get("source_a_url", "")
            url_b = pair.get("source_b_url", "")

            # 4a: URLs must exist in the input set
            if url_a not in valid_urls:
                logger.warning(
                    "cross_reference: hallucinated source_a_url rejected: %s", url_a
                )
                continue
            if url_b not in valid_urls:
                logger.warning(
                    "cross_reference: hallucinated source_b_url rejected: %s", url_b
                )
                continue
            # 4b: No self-conflict — same URL cannot contradict itself
            if url_a == url_b:
                logger.warning(
                    "cross_reference: self-conflict pair rejected (url_a == url_b): %s",
                    url_a,
                )
                continue
            # 4c: Claim IDs must reference known claims
            if claim_a_id not in claim_sources or claim_b_id not in claim_sources:
                logger.warning(
                    "cross_reference: invalid claim IDs rejected: %s / %s",
                    claim_a_id,
                    claim_b_id,
                )
                continue
            # 4d: Dedup-before-comparison guard (§8.6 Deterministic: "Sources
            # appearing in multiple claims' sets are deduplicated before comparison").
            # Two URLs with IDENTICAL claim-membership carry no cross-claim signal:
            # either both live only in the same single claim (an intra-claim pair the
            # LLM mislabeled — that belongs to §8.5, not here) or both are shared
            # across the exact same set of claims (the same logical evidence position
            # on both sides). Distinct sources from different claims always have
            # different membership sets, so legitimate cross-claim pairs are unaffected.
            if url_to_claim_ids.get(url_a) == url_to_claim_ids.get(url_b):
                logger.warning(
                    "cross_reference: both sources from identical claim set — rejected: "
                    "%s / %s",
                    url_a,
                    url_b,
                )
                continue

            # Step 5 — Deterministic severity weighting (§8.6)
            # severity_final = severity_llm × (mean_credibility_of_pair / 10.0)
            severity_llm = max(0.0, min(1.0, float(pair.get("severity", 0.0))))
            source_a = url_to_source[url_a]
            source_b = url_to_source[url_b]
            mean_cred = (source_a.credibility_score + source_b.credibility_score) / 2.0
            severity_final = round(severity_llm * (mean_cred / 10.0), 4)
            severity_final = max(0.0, min(1.0, severity_final))

            validated_pairs.append(
                ConflictPair(
                    claim_a_id=claim_a_id,
                    claim_b_id=claim_b_id,
                    source_a_url=url_a,
                    source_b_url=url_b,
                    conflict_description=str(pair.get("conflict_description", ""))[
                        :500
                    ],
                    severity=severity_final,
                )
            )

        return validated_pairs

    except Exception as exc:
        logger.error(
            "cross_reference: exception — returning empty list: %s",
            type(exc).__name__,
        )
        return []
