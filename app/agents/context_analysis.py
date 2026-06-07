# §8.4 ContextAnalysisAgent — detects material context gaps for a single claim.
# FR-25: context gap enables MISLEADING_CONTEXT path in VerdictSynthesizer (Phase 6).
from __future__ import annotations

import asyncio
import logging

from app.models import Claim, LLMMessage, LLMProvider, LLMRole, RankedSource
from app.utils import timeouts
from app.utils.llm import call_llm_with_retry

logger = logging.getLogger(__name__)

_SYSTEM_PROMPT = """\
You are a context analysis specialist. Your task is to identify material omissions
in factual claims — cases where a claim is technically accurate but would mislead
a reasonable reader due to missing context.

Look specifically for these omission types:
1. Absolute numbers without base rates
   (e.g. "1,000 new cases" without population context or comparison baseline)
2. Time windows that appear cherry-picked relative to what the sources show
   (e.g. citing only a period of growth when a longer view shows decline)
3. Comparative claims with no stated comparison baseline
   (e.g. "higher than average" without specifying what the average is)
4. Statistics without stated methodology or sample size
   (e.g. "polls show 60% support" without sample size or methodology)

If a material context gap exists that would significantly change a reasonable
reader's interpretation of the claim, respond with exactly one sentence beginning
with the words "Context missing:" describing the omission. Be specific — name
what is missing, not just that something is missing.

If no material context gap exists, respond with exactly: null

Rules:
- Do NOT comment on whether the claim is true or false
- Do NOT evaluate source quality
- Return ONLY the single "Context missing: ..." sentence OR the word null
- No markdown, no preamble, no explanation
- Maximum 300 characters if returning a context gap string\
"""


async def analyse_context(
    claim: Claim,
    ranked_sources: list[RankedSource],
    provider: LLMProvider,
) -> str | None:
    """§8.4 — Detect material context gap for a single claim.

    Returns "Context missing: ..." string or None.
    Never raises — returns None on any failure.
    """
    try:
        # Step 1 — Deterministic snippet truncation (§8.4 Deterministic)
        formatted_sources = "\n".join(
            f"[{s.credibility_score:.1f}] {s.title} — {s.summary[:500]}"
            for s in ranked_sources
        )

        user_content = (
            f"Claim: {claim.text}\n\n"
            f"Evidence sources:\n{formatted_sources}\n\n"
            'Is there a material context gap in this claim? Return "Context missing: ..." or null.'
        )
        messages = [
            LLMMessage(role=LLMRole.SYSTEM, content=_SYSTEM_PROMPT),
            LLMMessage(role=LLMRole.USER, content=user_content),
        ]

        # Step 2 — LLM context gap detection (§8.4 LLM Task, §13.2 soft budget)
        async with asyncio.timeout(timeouts.context_soft()):
            response = await call_llm_with_retry(
                provider=provider,
                messages=messages,
                temperature=0.2,
                max_tokens=512,
                parse_json=False,
            )

        # Step 3 — Hallucination guard: output validation (§8.4 Hallucination Guard)
        raw = response.content.strip()

        if not raw or raw.lower() == "null":
            return None

        if raw.lower().startswith("context missing:"):
            # §8.4 Hallucination Guard: a valid gap string starts with the prefix AND
            # is within the 300-char budget. If the LLM ignored the budget, distrust the
            # whole output and coerce to None rather than emit a truncated fragment.
            if len(raw) > 300:
                logger.warning(
                    "analyse_context: gap string exceeds 300 chars for claim %s — coercing to None",
                    claim.id,
                )
                return None
            return raw

        logger.warning(
            "analyse_context: unexpected LLM response for claim %s — treating as no gap: %r",
            claim.id,
            raw[:100],
        )
        return None

    except Exception as exc:
        logger.error(
            "analyse_context: exception for claim %s: %s — returning None",
            claim.id,
            type(exc).__name__,
        )
        return None
