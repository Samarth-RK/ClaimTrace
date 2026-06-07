# §8.7 VerdictSynthesizer — Hybrid judge: deterministic metrics → Primary LLM → conditional Arbiter
# Spec ref: §8.7, §9.3, §9.4, FR-25..FR-29
from __future__ import annotations

import asyncio
import json
import logging
import re

from app.models import (
    Claim,
    ClaimVerdict,
    ConflictPair,
    EvidenceMetrics,
    IntraConflictResult,
    LLMMessage,
    LLMProvider,
    LLMRole,
    RankedSource,
    ReasoningChain,
    SourceRole,
    Verdict,
)
from app.utils import timeouts
from app.utils.llm import LLMParseError, call_llm_with_retry

logger = logging.getLogger(__name__)

_URL_RE = re.compile(r"https?://[^\s\"'<>]+")


def _remove_hallucinated_urls(text: str, valid_urls: set[str]) -> str:
    """Remove URLs from text that are not in valid_urls. §8.7 Hallucination Guards."""

    def _replace(m: re.Match) -> str:
        url = m.group(0)
        if url not in valid_urls:
            logger.warning("Hallucinated URL removed from reasoning: %s", url)
            return "[source removed]"
        return url

    return _URL_RE.sub(_replace, text)


def _apply_verdict_rules(
    metrics: EvidenceMetrics,
    ranked_sources: list[RankedSource],
    cross_conflicts: list[ConflictPair],
) -> tuple[Verdict, str]:
    """Apply §9.3 verdict rules in priority order. Returns (verdict, rule_string)."""
    # DISPUTED — highest priority
    cross_triggered = any(cp.severity >= 0.6 for cp in cross_conflicts)
    if metrics.intra_conflict_severity >= 0.5 or cross_triggered:
        parts = []
        if metrics.intra_conflict_severity >= 0.5:
            parts.append(
                f"intra_conflict_severity={metrics.intra_conflict_severity:.2f} >= 0.5"
            )
        if cross_triggered:
            max_sev = max(cp.severity for cp in cross_conflicts)
            parts.append(f"cross_conflict_severity={max_sev:.2f} >= 0.6")
        return Verdict.DISPUTED, f"DISPUTED rule fired: {'; '.join(parts)}"

    # MISLEADING_CONTEXT
    if metrics.context_risk == 1.0 and metrics.contradiction_score < 0.6:
        return (
            Verdict.MISLEADING_CONTEXT,
            f"MISLEADING_CONTEXT rule fired: context_risk=1.0, "
            f"contradiction_score={metrics.contradiction_score:.2f} < 0.6",
        )

    # FALSE
    if (
        metrics.contradiction_score >= 0.6
        and metrics.support_score < 0.2
        and metrics.avg_credibility >= 5.0
    ):
        return (
            Verdict.FALSE,
            f"FALSE rule fired: contradiction_score={metrics.contradiction_score:.2f} >= 0.6, "
            f"support_score={metrics.support_score:.2f} < 0.2, "
            f"avg_credibility={metrics.avg_credibility:.2f} >= 5.0",
        )

    # VERIFIED
    if (
        metrics.support_score >= 0.6
        and metrics.contradiction_score < 0.2
        and metrics.intra_conflict_severity < 0.5
        and metrics.context_risk == 0.0
        and metrics.avg_credibility >= 6.0
    ):
        return (
            Verdict.VERIFIED,
            f"VERIFIED rule fired: support_score={metrics.support_score:.2f} >= 0.6, "
            f"avg_credibility={metrics.avg_credibility:.2f} >= 6.0",
        )

    # UNVERIFIABLE — default
    reasons: list[str] = []
    if metrics.source_count < 2:
        reasons.append(f"source_count={metrics.source_count} < 2")
    if metrics.avg_credibility < 4.0:
        reasons.append(f"avg_credibility={metrics.avg_credibility:.2f} < 4.0")
    if not reasons:
        reasons.append("no verdict rule threshold met")
    return Verdict.UNVERIFIABLE, f"UNVERIFIABLE: {'; '.join(reasons)}"


def build_error_verdict(claim: Claim, error_flag: str) -> ClaimVerdict:
    """Build an UNVERIFIABLE ClaimVerdict for a claim that failed in the pipeline."""
    rule = f"UNVERIFIABLE: pipeline error — {error_flag}"
    chain = ReasoningChain(
        step_extraction="error",
        step_retrieval="error",
        step_ranking="error",
        step_context="error",
        step_conflict="error",
        step_metrics="error",
        step_verdict=rule,
        arbiter_note=None,
    )
    return ClaimVerdict(
        claim_id=claim.id,
        claim_text=claim.text,
        verdict=Verdict.UNVERIFIABLE,
        confidence=0.0,
        verdict_rule=rule,
        reasoning_chain=chain,
        sources=[],
        context_gap=None,
        error_flag=error_flag,
    )


async def synthesise_verdict(
    claim: Claim,
    ranked_sources: list[RankedSource],
    context_gap: str | None,
    intra_conflict_result: IntraConflictResult,
    cross_conflicts: list[ConflictPair],
    provider: LLMProvider,
) -> ClaimVerdict:
    """§8.7 — Three-step hybrid judge: deterministic metrics → Primary LLM → conditional Arbiter."""
    try:
        return await _run(
            claim,
            ranked_sources,
            context_gap,
            intra_conflict_result,
            cross_conflicts,
            provider,
        )
    except Exception as exc:
        logger.error("synthesise_verdict unhandled error claim=%s: %s", claim.id, exc)
        chain = ReasoningChain(
            step_extraction="error",
            step_retrieval="error",
            step_ranking="error",
            step_context="error",
            step_conflict="error",
            step_metrics="error",
            step_verdict="error",
            arbiter_note=None,
        )
        return ClaimVerdict(
            claim_id=claim.id,
            claim_text=claim.text,
            verdict=Verdict.UNVERIFIABLE,
            confidence=0.0,
            verdict_rule="UNVERIFIABLE: internal error",
            reasoning_chain=chain,
            sources=[],
            context_gap=None,
            error_flag=str(exc),
        )


async def _run(
    claim: Claim,
    ranked_sources: list[RankedSource],
    context_gap: str | None,
    intra_conflict_result: IntraConflictResult,
    cross_conflicts: list[ConflictPair],
    provider: LLMProvider,
) -> ClaimVerdict:
    # ── Step 1: Deterministic metric computation (§8.7 Step 1, §9.4) ──────────
    top5 = ranked_sources
    n = len(top5)
    support_count = sum(1 for s in top5 if s.role == SourceRole.SUPPORTING)
    contradict_count = sum(1 for s in top5 if s.role == SourceRole.CONTRADICTING)

    support_score = support_count / n if n else 0.0
    contradiction_score = contradict_count / n if n else 0.0
    context_risk = 1.0 if context_gap else 0.0
    avg_credibility = sum(s.composite_score for s in top5) / n if n else 0.0

    agreement_factor = (
        1.0 if contradict_count == 0 else 0.3 if contradiction_score > 0.5 else 0.6
    )
    confidence = round((avg_credibility / 10.0) * agreement_factor, 2)

    metrics = EvidenceMetrics(
        claim_id=claim.id,
        support_score=round(support_score, 3),
        contradiction_score=round(contradiction_score, 3),
        context_risk=context_risk,
        intra_conflict_severity=intra_conflict_result.severity,
        avg_credibility=round(avg_credibility, 3),
        agreement_factor=agreement_factor,
        confidence=confidence,
        source_count=n,
    )

    # ── Step 2: Deterministic verdict rule evaluation (§9.3) ──────────────────
    deterministic_verdict, rule_string = _apply_verdict_rules(
        metrics, top5, cross_conflicts
    )

    # ── UNVERIFIABLE fast-path (skip LLM when evidence is insufficient) ────────
    if n < 2 or avg_credibility < 4.0:
        chain = ReasoningChain(
            step_extraction=f"Claim type: {claim.type.value}. Verbatim span: '{claim.verbatim_span}'",
            step_retrieval=f"{len(ranked_sources)} sources retrieved and ranked",
            step_ranking=f"Top {n} sources. Avg credibility: {avg_credibility:.2f}",
            step_context=context_gap if context_gap else "No context gap detected",
            step_conflict=(
                f"Intra-conflict: {intra_conflict_result.intra_conflict}, "
                f"severity={intra_conflict_result.severity:.2f}. "
                f"Cross-conflicts: {len(cross_conflicts)}"
            ),
            step_metrics=(
                f"support={metrics.support_score:.2f}, "
                f"contradiction={metrics.contradiction_score:.2f}, "
                f"context_risk={metrics.context_risk}, "
                f"avg_credibility={metrics.avg_credibility:.2f}, "
                f"confidence={metrics.confidence:.2f}"
            ),
            step_verdict=f"Rule: {rule_string}. Fast-path UNVERIFIABLE (insufficient evidence).",
            arbiter_note=None,
        )
        return ClaimVerdict(
            claim_id=claim.id,
            claim_text=claim.text,
            verdict=Verdict.UNVERIFIABLE,
            confidence=confidence,
            verdict_rule=rule_string,
            reasoning_chain=chain,
            sources=top5,
            context_gap=context_gap,
            error_flag=None,
        )

    # ── Step 3: Primary LLM Judge (§8.7 Step 2, temperature=0, 2s hard cap) ───
    formatted_sources = "\n".join(
        f"{i + 1}. [{s.credibility_score:.1f}] {s.title} — {s.summary}"
        for i, s in enumerate(top5)
    )
    system_content = (
        "You are a verification analyst. You have no internet access.\n"
        "You receive pre-computed evidence metrics and 500-character source summaries only.\n"
        "You must select exactly ONE verdict from this closed set:\n"
        "VERIFIED | FALSE | DISPUTED | MISLEADING_CONTEXT | UNVERIFIABLE\n\n"
        "Verdict definitions:\n"
        "- VERIFIED: strong credible support, no meaningful contradiction, no context gap\n"
        "- FALSE: strong credible contradiction, minimal support\n"
        "- DISPUTED: credible sources contradict each other on this specific claim\n"
        "- MISLEADING_CONTEXT: claim is technically accurate but materially incomplete\n"
        "- UNVERIFIABLE: insufficient credible evidence to reach a verdict\n\n"
        "Return JSON only — no markdown, no preamble:\n"
        '{"verdict": "...", "confidence": 0.0-1.0, "reasoning": "one paragraph max"}'
    )
    base_user_content = (
        f"Claim: {claim.text}\n\n"
        f"Pre-computed evidence metrics:\n"
        f"  support_score: {metrics.support_score}\n"
        f"  contradiction_score: {metrics.contradiction_score}\n"
        f"  context_risk: {metrics.context_risk}\n"
        f"  intra_conflict_severity: {metrics.intra_conflict_severity}\n"
        f"  avg_credibility: {metrics.avg_credibility}\n"
        f"  agreement_factor: {metrics.agreement_factor}\n"
        f"  confidence: {metrics.confidence}\n\n"
        f"Source summaries (top {len(top5)}, 500 chars each):\n"
        f"{formatted_sources}\n\n"
        "Select the single most accurate verdict. Return JSON only."
    )

    llm_verdict = Verdict.UNVERIFIABLE
    llm_reasoning = "LLM validation failed after retry"
    error_flag: str | None = None

    for attempt in range(2):
        suffix = (
            "\n\nYou must return one of exactly: VERIFIED, FALSE, DISPUTED, "
            "MISLEADING_CONTEXT, UNVERIFIABLE. No other values are permitted."
            if attempt > 0
            else ""
        )
        msgs = [
            LLMMessage(role=LLMRole.SYSTEM, content=system_content),
            LLMMessage(role=LLMRole.USER, content=base_user_content + suffix),
        ]
        try:
            async with asyncio.timeout(timeouts.verdict_judge()):
                response = await call_llm_with_retry(
                    provider=provider,
                    messages=msgs,
                    temperature=0.0,
                    max_tokens=512,
                    parse_json=True,
                )
        except LLMParseError as exc:
            # §10 / AC-9 — invalid JSON after the in-call retry degrades to
            # UNVERIFIABLE(llm_parse_error), distinct from validation/unavailable.
            logger.warning(
                "Primary Judge attempt %d JSON parse failed: %s", attempt + 1, exc
            )
            if attempt == 1:
                error_flag = "llm_parse_error"
            continue
        except Exception as exc:
            # §10 / NFR-8a — provider 429/5xx/timeout degrades to
            # UNVERIFIABLE(llm_unavailable). (asyncio.timeout raises TimeoutError.)
            logger.warning("Primary Judge attempt %d failed: %s", attempt + 1, exc)
            if attempt == 1:
                error_flag = "llm_unavailable"
            continue

        try:
            data = json.loads(response.content)
            llm_verdict = Verdict(data.get("verdict", ""))
            raw_conf = float(data.get("confidence", 0.5))
            if raw_conf != max(0.0, min(1.0, raw_conf)):
                logger.warning(
                    "LLM confidence %s out of [0,1] for claim %s — clamped",
                    raw_conf,
                    claim.id,
                )
            llm_reasoning = str(data.get("reasoning", ""))
            break
        except (ValueError, KeyError, TypeError) as exc:
            logger.warning(
                "LLM verdict validation failed attempt %d: %s", attempt + 1, exc
            )
            if attempt == 1:
                error_flag = "llm_validation_error"

    # ── Step 4: Deterministic override (§8.7 Hallucination Guards, FR-28) ──────
    # LLM failure → UNVERIFIABLE; valid LLM output → deterministic rule wins if conflict
    if error_flag:
        final_verdict = Verdict.UNVERIFIABLE
    else:
        final_verdict = deterministic_verdict
        if llm_verdict != deterministic_verdict:
            logger.warning(
                "LLM verdict %s overridden by deterministic rule %s — rule: %s",
                llm_verdict.value,
                deterministic_verdict.value,
                rule_string,
            )

    # ── Step 5: Remove hallucinated URLs from reasoning ────────────────────────
    valid_urls = {str(s.url) for s in top5}
    llm_reasoning = _remove_hallucinated_urls(llm_reasoning, valid_urls)

    # ── Step 6: Conflict Arbiter (§8.7 Step 3, FR-27, conditional) ────────────
    arbiter_note: str | None = None
    arbiter_triggered = intra_conflict_result.severity >= 0.5 or any(
        cp.severity >= 0.6 for cp in cross_conflicts
    )

    if arbiter_triggered and not error_flag:
        url_map = {str(s.url): s for s in top5}
        source_a: RankedSource | None = None
        source_b: RankedSource | None = None

        if intra_conflict_result.conflict_pairs:
            pair = intra_conflict_result.conflict_pairs[0]
            source_a = url_map.get(pair.source_a_url)
            source_b = url_map.get(pair.source_b_url)

        if (source_a is None or source_b is None) and cross_conflicts:
            best = max(cross_conflicts, key=lambda cp: cp.severity)
            source_a = source_a or url_map.get(best.source_a_url)
            source_b = source_b or url_map.get(best.source_b_url)

        if source_a and source_b:
            arb_system = LLMMessage(
                role=LLMRole.SYSTEM,
                content=(
                    "You are a conflict arbiter. Your sole task is to adjudicate a disagreement\n"
                    "between two credible sources about a specific claim. You must address the\n"
                    "conflict explicitly — you cannot ignore it or simply confirm the primary\n"
                    "verdict without justification.\n\n"
                    "Consider:\n"
                    "- Which source is more recent?\n"
                    "- Which has higher institutional authority?\n"
                    "- Is the conflict methodological (different measurement approaches) or\n"
                    "  factual (directly contradictory assertions)?\n"
                    "- Does resolving the conflict change the verdict?\n\n"
                    "Return JSON only — no markdown, no preamble:\n"
                    '{"final_verdict": "...", "confidence": 0.0-1.0, "arbitration_note": "..."}'
                ),
            )
            arb_user = LLMMessage(
                role=LLMRole.USER,
                content=(
                    f"Claim: {claim.text}\n\n"
                    f"Primary verdict: {final_verdict.value} (confidence {metrics.confidence})\n"
                    f'Primary reasoning: "{llm_reasoning}"\n\n'
                    "Conflicting sources:\n"
                    f'Source A (credibility {source_a.credibility_score:.1f}): "{source_a.summary}"\n'
                    f'Source B (credibility {source_b.credibility_score:.1f}): "{source_b.summary}"\n\n'
                    "Adjudicate this conflict and return your final verdict."
                ),
            )
            try:
                async with asyncio.timeout(timeouts.verdict_arbiter()):
                    arb_resp = await call_llm_with_retry(
                        provider=provider,
                        messages=[arb_system, arb_user],
                        temperature=0.0,
                        max_tokens=512,
                        parse_json=True,
                    )
                arb_data = json.loads(arb_resp.content)
                arb_verdict = Verdict(arb_data.get("final_verdict", ""))
                arb_note_raw = str(arb_data.get("arbitration_note", ""))
                arbiter_note = _remove_hallucinated_urls(arb_note_raw, valid_urls)
                # Deterministic rule always wins over arbiter too
                if arb_verdict != deterministic_verdict:
                    logger.warning(
                        "Arbiter verdict %s overridden by deterministic rule %s",
                        arb_verdict.value,
                        deterministic_verdict.value,
                    )
            except Exception as exc:
                logger.warning(
                    "Conflict Arbiter failed: %s — primary verdict retained", exc
                )
                arbiter_note = "Arbiter validation failed; primary verdict retained"
        else:
            arbiter_note = (
                "Arbiter triggered but conflicting sources not found in top-5"
            )

    # ── Step 7: Build ReasoningChain and ClaimVerdict (§7.6) ──────────────────
    override_suffix = (
        f" [OVERRIDE: LLM was {llm_verdict.value}]"
        if not error_flag and llm_verdict != final_verdict
        else ""
    )
    step_verdict_str = (
        f"Rule: {rule_string}. "
        f"LLM judge: {llm_verdict.value}. "
        f"Final: {final_verdict.value}" + override_suffix
    )

    reasoning_chain = ReasoningChain(
        step_extraction=(
            f"Claim type: {claim.type.value}. Verbatim span: '{claim.verbatim_span}'"
        ),
        step_retrieval=f"{len(ranked_sources)} sources retrieved and ranked",
        step_ranking=(
            f"Top {n} sources by composite score. "
            f"Avg credibility: {metrics.avg_credibility:.2f}"
        ),
        step_context=context_gap if context_gap else "No context gap detected",
        step_conflict=(
            f"Intra-conflict: {intra_conflict_result.intra_conflict}, "
            f"severity={intra_conflict_result.severity:.2f}. "
            f"Cross-conflicts: {len(cross_conflicts)}"
        ),
        step_metrics=(
            f"support={metrics.support_score:.2f}, "
            f"contradiction={metrics.contradiction_score:.2f}, "
            f"context_risk={metrics.context_risk}, "
            f"avg_credibility={metrics.avg_credibility:.2f}, "
            f"confidence={metrics.confidence:.2f}"
        ),
        step_verdict=step_verdict_str,
        arbiter_note=arbiter_note,
    )

    return ClaimVerdict(
        claim_id=claim.id,
        claim_text=claim.text,
        verdict=final_verdict,
        confidence=confidence,
        verdict_rule=rule_string,
        reasoning_chain=reasoning_chain,
        sources=top5,
        context_gap=context_gap,
        error_flag=error_flag,
    )
