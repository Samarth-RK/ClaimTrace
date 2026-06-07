# §8.1 ClaimExtractionAgent
# FR-9, FR-10, FR-11, FR-12
import json
import logging
import re
import uuid
from typing import Literal

from app.models import Claim, ClaimType, LLMMessage, LLMProvider, LLMRole
from app.utils.llm import LLMParseError, call_llm_with_retry
from app.utils.text import is_english

logger = logging.getLogger(__name__)

# §8.1 Deterministic: opinion/prediction markers (whole-word, case-insensitive)
_OPINION_MARKERS = re.compile(
    r"\b(should|ought|believe|feel|will|would|predict|think|hope|expect|opinion|suggest|argue|claim\s+that)\b",
    re.IGNORECASE,
)

_SYSTEM_PROMPT = """You are a claim extraction specialist. Your task is to identify falsifiable factual claims in the provided text.

A falsifiable factual claim is a statement that:
- Asserts a specific fact that can be verified against evidence
- Contains concrete entities, quantities, dates, or relationships
- Is NOT an opinion, prediction, normative statement, or expression of belief

You must return a JSON array only — no markdown, no preamble, no explanation.
Each element must have exactly these fields:
{
  "text": "the extracted claim as a complete sentence",
  "type": one of ["economic", "scientific", "historical", "political", "medical", "other"],
  "verbatim_span": "a substring that appears WORD-FOR-WORD in the original input text"
}

Rules:
- Maximum 6 claims. If more than 6 falsifiable claims exist, select the 6 most specific (most concrete entities, quantities, dates).
- Exclude opinions, predictions, normative statements, and expressions of belief.
- verbatim_span must be an exact substring of the input — not paraphrased, not reconstructed.
- If no falsifiable claims exist, return an empty array: []"""


def _build_messages(filtered_text: str) -> list[LLMMessage]:
    return [
        LLMMessage(role=LLMRole.SYSTEM, content=_SYSTEM_PROMPT),
        LLMMessage(
            role=LLMRole.USER,
            content=(
                "Extract all falsifiable factual claims from this text:\n\n"
                f"<text>\n{filtered_text}\n</text>\n\n"
                "Return JSON array only."
            ),
        ),
    ]


def _pre_filter_sentences(text: str) -> str:
    """§8.1 Deterministic: remove sentences containing opinion/prediction markers."""
    # Split on sentence-ending punctuation followed by a space
    raw_sentences = re.split(r"(?<=[.!?])\s+", text.strip())
    kept = [s for s in raw_sentences if not _OPINION_MARKERS.search(s)]
    return " ".join(kept)


async def extract_claims(
    highlighted_text: str,
    provider: LLMProvider,
) -> list[Claim] | Literal["language_not_supported", "llm_unavailable"]:
    """§8.1 — Extract ≤6 falsifiable claims from highlighted_text.

    Returns:
        list[Claim]               — 0–6 validated claims
        "language_not_supported"  — non-English input detected (FR-9)
        "llm_unavailable"         — the LLM provider was unreachable at the
                                    extraction stage (429/5xx/timeout, NFR-8a).
                                    Distinct from an empty list ("no claims
                                    found") so the API can tell the user the
                                    analysis engine is down rather than that the
                                    text contained nothing verifiable.
    Never raises.
    """
    try:
        # Step 1: regex pre-filter (§8.1 Deterministic)
        filtered = _pre_filter_sentences(highlighted_text)
        if not filtered.strip():
            return []

        # Step 2: language detection gate (§8.1 Deterministic, FR-9)
        # Skip langdetect for very short texts (< 40 chars) — spec §8.1
        if len(highlighted_text) >= 40 and not is_english(
            highlighted_text, threshold=0.9
        ):
            return "language_not_supported"

        # Step 3: LLM extraction call
        messages = _build_messages(filtered)
        try:
            response = await call_llm_with_retry(
                provider=provider,
                messages=messages,
                temperature=0.2,
                max_tokens=1024,
                parse_json=True,
            )
        except LLMParseError:
            # LLM was reachable but returned unparseable JSON twice — the
            # documented graceful degradation is an empty list (no claims).
            logger.warning(
                "claim_extraction: LLM parse failed after retry — returning []"
            )
            return []
        except Exception as exc:
            # §10 / NFR-8a — provider unavailable (429/5xx/timeout) at the
            # extraction stage. There is no per-claim verdict to flag, so surface
            # a request-level retriable signal instead of a misleading "no claims".
            logger.warning(
                "claim_extraction: LLM provider unavailable — %s", type(exc).__name__
            )
            return "llm_unavailable"

        # Step 4: verbatim_span hallucination guard (§8.1, FR-12)
        try:
            raw_claims = json.loads(response.content)
        except json.JSONDecodeError:
            logger.warning(
                "claim_extraction: unexpected JSON decode error on stripped content"
            )
            return []

        if not isinstance(raw_claims, list):
            logger.warning("claim_extraction: LLM returned non-list JSON")
            return []

        validated: list[Claim] = []
        for item in raw_claims:
            if not isinstance(item, dict):
                continue
            span = item.get("verbatim_span", "")
            if not span or highlighted_text.find(span) == -1:
                logger.warning(
                    "claim_extraction: dropping claim — verbatim_span not found in original text: %r",
                    item.get("text", ""),
                )
                continue

            # Step 5: Pydantic validation
            try:
                claim = Claim(
                    id=str(uuid.uuid4()),
                    text=item["text"],
                    type=ClaimType(item.get("type", "other")),
                    verifiable=True,
                    verbatim_span=span,
                )
                validated.append(claim)
            except Exception as exc:
                logger.warning("claim_extraction: claim validation error: %s", exc)
                continue

        # Max-6 hard cap (FR-10)
        return validated[:6]

    except Exception as exc:
        logger.exception("claim_extraction: unexpected error: %s", exc)
        return []
