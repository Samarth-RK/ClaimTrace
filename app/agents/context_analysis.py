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
in factual claims — cases where a claim is literally/technically accurate but would
mislead a reasonable reader because of missing context.

Look specifically for these omission archetypes:
1. Absolute number without the relevant base rate or denominator — especially an
   absolute total presented when the meaningful measure is per-capita or per-population
   (e.g. "Country X has the most total deaths" when X also has the largest population)
2. Base-rate fallacy — a true count or share used to imply a conclusion the base rate
   actually contradicts (e.g. "most hospitalised patients were vaccinated, so vaccines
   fail" when most of the whole population is vaccinated)
3. Correlation presented as causation
   (e.g. "people who do X weigh more, therefore X causes weight gain")
4. Cherry-picked time window relative to what the sources show
   (e.g. citing only a flat or declining stretch when the longer trend differs)
5. Comparative claim with no stated comparison baseline
   ("higher than average" without saying what the average is)
6. Statistic without methodology or sample size
   ("polls show 60% support" without sample size or methodology)

Do NOT flag a context gap (return null) when:
- The claim is a genuine subject of expert/scientific disagreement (conflicting studies,
  mixed evidence, no settled consensus). That is a dispute about WHETHER the claim is
  true, not a missing-context problem.
- The claim is a prediction or forecast about the future, or is otherwise not yet
  checkable.
- The claim is simply true with no misleading framing, or simply false.
- The only thing "missing" is extra detail a reasonable reader would not need in order
  to avoid being misled.

If a material context gap matching the archetypes above exists AND would significantly
change a reasonable reader's interpretation, respond with exactly one sentence beginning
with the words "Context missing:" naming the specific omission. Be specific — name what
is missing, not just that something is missing.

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
