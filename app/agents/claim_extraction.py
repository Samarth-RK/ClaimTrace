# §8.1 ClaimExtractionAgent
# FR-9, FR-10, FR-11, FR-12
import json
import logging
import re
import uuid
from typing import Literal

from app.models import Claim, ClaimType, LLMMessage, LLMProvider, LLMRole
from app.utils.llm import LLMParseError, call_llm_with_retry
from app.utils.text import clean_for_llm, is_confidently_non_english

logger = logging.getLogger(__name__)

# §8.1 Deterministic: strong-opinion markers only (whole-word, case-insensitive).
# Deliberately narrow — "will/would/suggest/expect/argue" appear in legitimate
# factual sentences ("temperatures will reach…", "studies suggest…") and must
# NOT be used as filters here.  Only markers that reliably signal the sentence
# is non-factual are kept.
_OPINION_MARKERS = re.compile(
    r"\b(should|ought|believe|feel|think|hope|in my opinion)\b",
    re.IGNORECASE,
)

# §8.1 FR-12 — span normalisation helpers.
# Applied to BOTH llm_text and verbatim_span before str.find() so minor
# Unicode-punctuation differences (curly quotes, en/em-dashes, soft hyphens,
# zero-width joiners) don't silently drop valid claims.
_SPAN_REFS = re.compile(r"\[\d+(?:,\s*\d+)*\]|\[nb\s+\d+\]|\[note\s+\d+\]")
_SPAN_QUOTES = re.compile(r"[‘’“”`´]")  # curly/smart quotes
_SPAN_DASHES = re.compile(r"[–—―‒]")  # en/em/horizontal dashes
_SPAN_INVISIBLE = re.compile(r"[­​‌‍⁠﻿]")  # soft-hyphen, ZWJ etc.


def _normalise_for_span(s: str) -> str:
    """§8.1 FR-12 — normalise text for verbatim_span comparison.

    Strips reference brackets and unifies Unicode punctuation variants so
    the hallucination guard isn't defeated by formatting differences between
    the LLM's output and the source text.
    """
    s = _SPAN_REFS.sub("", s)
    s = _SPAN_QUOTES.sub("'", s)
    s = _SPAN_DASHES.sub("-", s)
    s = _SPAN_INVISIBLE.sub("", s)
    return re.sub(r"\s+", " ", s).strip()


_SYSTEM_PROMPT = """You are a fact-checking extraction engine. Your sole job is to extract factual assertions from text so they can be verified against evidence. You extract claims whether they are TRUE, FALSE, or DISPUTED — the verification pipeline decides truth, not you.

CRITICAL: Never return [] because a claim sounds false, is a known myth, or is misinformation. Those are exactly the claims that need fact-checking. Extract them.

A GOOD claim to extract:
✓ States something as a fact — true, false, or disputed are all valid
✓ Is specific enough to search for in news archives, databases, or official records
✓ Is a complete grammatical sentence (subject + verb + object/predicate)
✓ Includes medical myths, conspiracy theories, historical misconceptions — these MUST be extracted
✓ Claims about the EFFECT of an intervention (education, medicine, economics, policy) are empirical and MUST be extracted even when they read like an opinion — "X improves Y" / "X reduces Y" is a testable cause-effect assertion, not a value judgement

Do NOT extract:
✗ Pure opinions or evaluations ("X is the best", "it is important", "arguably")
✗ Vague generalities with no concrete content ("many people believe", "this is significant")
✗ Noun phrases or sentence fragments — only full sentences

DECONTEXTUALIZE — make each claim's "text" a STANDALONE, searchable sentence:
- Resolve pronouns and vague references ("it", "they", "this", "the company", "the country")
  to the actual named entity from the surrounding text.
- Pull the relevant subject, place, and time period INTO the claim text, even when those
  words are not all contiguous in the source, so the claim can be verified on its own.
- A claim like "It rose 8% last year" is useless to a fact-checker — rewrite it to
  "US inflation rose about 8% in 2022" using the article's context.

For verbatim_span: copy a SHORT PHRASE of 5–15 words EXACTLY as it appears in the input.
The "text" field may be rephrased/expanded for standalone clarity, but the "verbatim_span"
MUST be copied verbatim from the input — it is the anchor proving the claim is in the source.

Examples:
[
  {"text": "Drinking eight glasses of water a day is required for good health.", "type": "medical", "verbatim_span": "eight glasses of water a day is required"},
  {"text": "Mount Kilimanjaro is the tallest mountain in Africa.", "type": "other", "verbatim_span": "tallest mountain in Africa"},
  {"text": "Standardized testing improves student learning outcomes.", "type": "other", "verbatim_span": "Standardized testing improves student learning outcomes"},
  {"text": "Regular exercise reduces the risk of type 2 diabetes.", "type": "medical", "verbatim_span": "reduces the risk of type 2 diabetes"},
  {"text": "Germany's GDP grew about 3% in 2023.", "type": "economic", "verbatim_span": "rose 3% last year"},
  {"text": "Brazil hosted the FIFA World Cup in 2014.", "type": "historical", "verbatim_span": "hosted the FIFA World Cup in 2014"}
]

Claim types: "economic", "scientific", "historical", "political", "medical", "other"
Rules:
- Maximum 6 claims. Select the most specific and concrete ones.
- Return [] ONLY if the entire input is pure opinion with zero factual assertions.
- NEVER skip a claim because you think it is false or implausible."""


def _build_messages(filtered_text: str) -> list[LLMMessage]:
    return [
        LLMMessage(role=LLMRole.SYSTEM, content=_SYSTEM_PROMPT),
        LLMMessage(
            role=LLMRole.USER,
            content=(
                "Extract all independently verifiable facts from this text:\n\n"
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
            logger.info("claim_extraction: pre-filter removed all sentences → []")
            return []

        # Step 2: strip Wikipedia-style annotations (IPA, refs, icon chars)
        # BEFORE language detection — raw text may contain embedded foreign-
        # language phonetics (e.g. "French: Tour Eiffel [tuʁ ɛfɛl]") that
        # would push langdetect's English confidence below the threshold even
        # though the article is overwhelmingly English.
        llm_text = clean_for_llm(filtered)
        if not llm_text:
            logger.info("claim_extraction: clean_for_llm produced empty text → []")
            return []

        # Step 3: language detection gate (§8.1 Deterministic, FR-9)
        # Reject only text that is CONFIDENTLY a specific non-English language.
        # langdetect is unreliable on short strings — a valid short English
        # claim ("Electric vehicles produce zero emissions.") mis-detects as
        # French (0.57), so the old "reject unless English confidence ≥0.7"
        # gate dropped legitimate claims. "Innocent until proven foreign":
        # real foreign text (even short) scores ≥0.9; ambiguous short English
        # stays diffuse and passes through.  See is_confidently_non_english.
        if is_confidently_non_english(llm_text, threshold=0.9):
            logger.info(
                "claim_extraction: language gate rejected text → language_not_supported"
            )
            return "language_not_supported"

        # Step 3: LLM extraction call
        messages = _build_messages(llm_text)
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

        logger.info(
            "claim_extraction: LLM returned %d raw item(s) for text len=%d",
            len(raw_claims),
            len(highlighted_text),
        )

        norm_text = _normalise_for_span(llm_text)
        validated: list[Claim] = []
        for item in raw_claims:
            if not isinstance(item, dict):
                continue
            span = item.get("verbatim_span", "")
            # §8.1 FR-12 — hallucination guard: span must locate to the
            # cleaned text the LLM actually saw.  Normalise both sides first
            # so Unicode punctuation variants (curly quotes, em-dashes, soft
            # hyphens) don't silently discard valid claims.
            norm_span = _normalise_for_span(span)
            if not norm_span or norm_text.find(norm_span) == -1:
                logger.info(
                    "claim_extraction: DROP span-mismatch | claim=%r | span=%r",
                    item.get("text", ""),
                    span,
                )
                continue

            # Quality gate: require a complete sentence (≥ 5 words).
            # Noun phrases and short fragments reach no verdict quality.
            claim_text = item.get("text", "")
            if len(claim_text.split()) < 5:
                logger.info(
                    "claim_extraction: DROP too-short | claim=%r",
                    claim_text,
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
