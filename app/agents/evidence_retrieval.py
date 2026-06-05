# §8.2 EvidenceRetrievalAgent
# FR-13, FR-14, FR-15
import asyncio
import json
import logging
from datetime import datetime, timezone

from app.models import Claim, LLMMessage, LLMProvider, LLMRole, RawSource
from app.utils.brave import (
    BraveRateLimitError,
    BraveServerError,
    parse_brave_results,
    search_brave,
)
from app.utils.llm import LLMParseError, call_llm_with_retry
from app.utils.serper import (
    SerperRateLimitError,
    SerperServerError,
    parse_serper_results,
    search_serper,
)

logger = logging.getLogger(__name__)

_SYSTEM_PROMPT = """You are a search query specialist. Generate exactly 3 search queries to find evidence for or against a factual claim.

Query 1: Direct factual search — the most straightforward query to find sources confirming or refuting the claim.
Query 2: Biased toward official or government sources — include terms like "site:gov" or official body names relevant to the claim.
Query 3: Biased toward academic or specialist press — include terms like "research", "study", "journal", or relevant academic institution names.

Rules:
- All queries must be in English
- Each query must be specific enough to return relevant results
- Do not include quotation marks unless essential
- Return a JSON array of exactly 3 strings: ["query1", "query2", "query3"]
- No markdown, no preamble, no explanation"""


def _build_query_messages(claim: Claim) -> list[LLMMessage]:
    return [
        LLMMessage(role=LLMRole.SYSTEM, content=_SYSTEM_PROMPT),
        LLMMessage(
            role=LLMRole.USER,
            content=(
                f"Claim: {claim.text}\n"
                f"Claim type: {claim.type.value}\n\n"
                "Generate 3 search queries. Return JSON array only."
            ),
        ),
    ]


def _fallback_queries(claim: Claim) -> list[str]:
    """§8.2 — deterministic fallback when LLM query generation fails."""
    return [
        claim.text[:120],
        f"{claim.text[:80]} official statistics",
        f"{claim.text[:80]} research study",
    ]


def _normalize_url_for_dedup(url: str) -> str:
    """Lowercase, strip tracking params, strip trailing slash — dedup key (FR-15)."""
    from app.utils.serper import strip_tracking_params  # noqa: PLC0415

    return strip_tracking_params(url).lower().rstrip("/")


async def _run_serper_query(query: str, api_key: str) -> list[dict]:
    """Run a single Serper query; return [] on any error (FR-14)."""
    try:
        return await search_serper(query, api_key)
    except (SerperRateLimitError, SerperServerError):
        raise
    except Exception as exc:
        logger.warning("evidence_retrieval: serper query failed: %s", exc)
        return []


async def _run_brave_query(query: str, api_key: str) -> list[dict]:
    """Run a single Brave query; return [] on any error."""
    try:
        return await search_brave(query, api_key)
    except (BraveRateLimitError, BraveServerError) as exc:
        logger.warning("evidence_retrieval: brave query failed: %s", exc)
        return []
    except Exception as exc:
        logger.warning("evidence_retrieval: brave query unexpected error: %s", exc)
        return []


async def retrieve_evidence(
    claim: Claim,
    provider: LLMProvider,
    serper_api_key: str,
    brave_api_key: str | None = None,
) -> list[RawSource]:
    """§8.2 — Retrieve 20–30 raw sources for a claim.

    Never raises. Returns empty list on total failure (claim → UNVERIFIABLE).
    Hard cap: asyncio.timeout(8.0) per NFR-3.
    """
    try:
        async with asyncio.timeout(8.0):
            return await _retrieve_evidence_inner(
                claim, provider, serper_api_key, brave_api_key
            )
    except TimeoutError:
        logger.warning(
            "evidence_retrieval: hard 8s timeout exceeded for claim %s", claim.id
        )
        return []
    except Exception as exc:
        logger.exception("evidence_retrieval: unexpected error: %s", exc)
        return []


async def _retrieve_evidence_inner(
    claim: Claim,
    provider: LLMProvider,
    serper_api_key: str,
    brave_api_key: str | None,
) -> list[RawSource]:
    # Step 1: LLM query generation (§8.2 LLM Task)
    queries = await _generate_queries(claim, provider)

    # Step 2: Execute 3 queries concurrently against Serper (FR-14)
    raw_serper: list[dict] = []
    serper_failed = False
    try:
        async with asyncio.timeout(2.0):
            per_query_results = await asyncio.gather(
                *[_serper_query_safe(q, serper_api_key) for q in queries],
                return_exceptions=False,
            )
        for qr in per_query_results:
            raw_serper.extend(qr)
    except TimeoutError:
        logger.warning("evidence_retrieval: Serper soft 2s timeout")
        serper_failed = True

    if not raw_serper:
        serper_failed = True

    # Step 3: Brave fallback when ALL Serper queries failed (FR-14, NFR-8)
    raw_brave: list[dict] = []
    used_brave = False
    if serper_failed and brave_api_key:
        await asyncio.sleep(0.5)  # 500ms delay per spec
        try:
            async with asyncio.timeout(2.0):
                brave_results = await asyncio.gather(
                    *[_run_brave_query(q, brave_api_key) for q in queries],
                    return_exceptions=False,
                )
            for qr in brave_results:
                raw_brave.extend(qr)
            used_brave = True
        except TimeoutError:
            logger.warning("evidence_retrieval: Brave soft 2s timeout")

    # Step 4: Parse results to RawSource objects
    retrieved_at = datetime.now(timezone.utc)
    if used_brave:
        sources = parse_brave_results(raw_brave, retrieved_at)
    else:
        sources = parse_serper_results(raw_serper, retrieved_at)

    # Step 5: Deduplication and cleaning (FR-15)
    sources = _dedup_and_clean(sources)

    return sources


async def _generate_queries(claim: Claim, provider: LLMProvider) -> list[str]:
    """Step 1 — LLM query generation with deterministic fallback."""
    try:
        messages = _build_query_messages(claim)
        response = await call_llm_with_retry(
            provider=provider,
            messages=messages,
            temperature=0.2,
            max_tokens=256,
            parse_json=True,
        )
        parsed = json.loads(response.content)
        if isinstance(parsed, list) and len(parsed) >= 3:
            return [str(q) for q in parsed[:3]]
    except (LLMParseError, json.JSONDecodeError, Exception) as exc:
        logger.warning(
            "evidence_retrieval: query generation failed, using fallback: %s", exc
        )

    return _fallback_queries(claim)


async def _serper_query_safe(query: str, api_key: str) -> list[dict]:
    """Run one Serper query; return [] on rate-limit or server error."""
    try:
        return await search_serper(query, api_key)
    except (SerperRateLimitError, SerperServerError) as exc:
        logger.warning("evidence_retrieval: serper query error: %s", exc)
        return []
    except Exception as exc:
        logger.warning("evidence_retrieval: serper unexpected error: %s", exc)
        return []


def _dedup_and_clean(sources: list[RawSource]) -> list[RawSource]:
    """FR-15 — deduplicate by normalised URL; drop short snippets; cap at 30."""
    seen: set[str] = set()
    deduped: list[RawSource] = []
    for s in sources:
        key = _normalize_url_for_dedup(str(s.url))
        if key in seen:
            continue
        seen.add(key)
        # Belt-and-suspenders snippet check
        if not s.snippet or len(s.snippet) < 20:
            continue
        deduped.append(s)
        if len(deduped) >= 30:
            break
    return deduped
