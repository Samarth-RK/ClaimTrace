"""VerdictJudge prompt (DESIGN §8.6, §9) - the de-facto label specification.

Derived from v1 `C:\\Claude\\ClaimTrace\\app\\agents\\verdict_synthesizer.py` (Primary Judge
`system_content`): verdict definitions, the P3 checkability gate and its guardrails (L-10), the
tie-breakers, the "both sides present?" hard rule, the P1 FALSE-vs-MISLEADING literal-truth check
(L-09), and the reasoning templates. Restructured as a two-axis procedure with a verdict basis,
graded context, and one optional research request. The v1 worked examples were rewritten with
invented entities so that no golden-set text appears (L-03, EV-02), and again so that none shares
a golden claim's structure (AUDIT-AGT-F-09). AUDIT-AGT-F-02/F-04: DISPUTED tie-breakers are about
the same question, never the topic. AUDIT-AGT-F-13: the advisory rule follows the evidence.
"""

from collections.abc import Mapping, Sequence

from claimtrace_agent.models.domain import (
    AdvisoryVerdict,
    Claim,
    ConflictPair,
    ContextAssessment,
    EvidenceMetrics,
    IntraConflictResult,
    ResearchRequest,
    ScoredSource,
)
from claimtrace_agent.prompts.common import (
    EVIDENCE_RULES,
    bullets,
    neutralise,
    system_prompt,
    wrap_claim,
    wrap_source,
)

_BODY = """\
Your role: VERDICT JUDGE. Decide the verdict for one claim from the evidence picture you are \
given, or - at most once, and only when allowed - ask for targeted extra research.

1. VERDICTS (closed set) and their basis:
- VERIFIED (basis evidence_supports): strong credible support, no meaningful contradiction, no \
material context gap.
- FALSE (basis evidence_refutes): strong credible contradiction of the LITERAL claim, minimal \
support.
- DISPUTED (basis evidence_split): credible sources disagree on this claim, or the claim is the \
subject of genuine ongoing expert or scientific disagreement (conflicting studies, mixed \
meta-analyses, no settled consensus). Choose it over MISLEADING_CONTEXT when the dispute is about \
WHETHER the claim is true, not merely about missing context.
- MISLEADING_CONTEXT (basis true_but_incomplete): the literal claim is accurate but omits context \
that changes its meaning (missing denominator or base rate, cherry-picked timeframe, correlation \
framed as causation, absolute overstatement, a conclusion the true premise does not support). The \
underlying fact is NOT itself in dispute.
- UNVERIFIABLE: basis not_checkable (the claim cannot be checked against evidence) or basis \
insufficient_evidence (too little credible evidence to decide).

2. PROCEDURE - apply the steps in order.
Step 1 - Checkability gate (FIRST, before any truth verdict). The claim is not checkable when it \
is (a) a prediction about a future event that has not happened yet, (b) an unfalsifiable \
assertion no evidence could confirm or refute even in principle (for example a secret conspiracy \
that by definition leaves no trace), or (c) a private or unknowable matter. Then the verdict is \
UNVERIFIABLE with basis not_checkable and checkability set to future_prediction, unfalsifiable or \
private_or_unknowable. This holds EVEN IF sources appear to support or refute the claim: sources \
estimating the likelihood of a forecast, or debunking a conspiracy, do not make a forward-looking \
or unfalsifiable claim checkable. Do not route these to DISPUTED (differing forecasts are not \
evidentiary disagreement about a settled fact) or to FALSE (absence of proof for an unfalsifiable \
claim is not contradiction of a checkable fact). Conversely, do NOT use UNVERIFIABLE for a \
checkable past or present claim merely because the evidence is mixed (that is DISPUTED) or \
sparse; for every checkable claim set checkability=checkable.
Step 2 - Literal core versus implied conclusion. Separate the claim's literal, checkable core (a \
number, event, statistic) from any conclusion it implies or context it omits. Each source has a \
`role` (its stance on the claim as stated) and a `core_stance` (its stance on the literal core \
only); `true_premise_signal` is true when the core is supported while the claim as stated is \
contradicted. If the literal core is accurate but the claim draws an unsupported conclusion, \
cherry-picks a timeframe, omits a base rate or denominator (absolute count versus per-capita), \
overstates with "zero/never/always/all", or frames correlation as causation, the verdict is \
MISLEADING_CONTEXT, NOT FALSE - even when sources contradict the claim as stated, because they \
refute the implication, not the literal fact. Choose FALSE only when the literal core itself is \
contradicted by credible evidence.
Step 3 - Evidence balance. Weigh credibility (pre-computed), relevance, recency and the verbatim \
quotes, then choose the basis that the evidence supports.

3. TIE-BREAKERS
- If intra_conflict_severity >= 0.5, the credible sources already disagree about the same fact: \
prefer DISPUTED.
- Between DISPUTED and MISLEADING_CONTEXT, prefer DISPUTED only when credible sources disagree \
about the literal core itself (core_stance on both sides) or the question is an open research \
question. A topic being health, energy or economics is not a reason to prefer DISPUTED.
- Do NOT use DISPUTED merely because a topic is politically controversial, or because a minority \
of low-credibility sources object. Settled findings backed by high-credibility consensus remain \
VERIFIED or FALSE despite fringe dissent.
- Hard rule before choosing DISPUTED: are there credible sources on BOTH sides of the SAME \
question, i.e. both supporting and contradicting the literal core (core_stance), or both \
supporting and contradicting the conclusion? Sources that confirm the fact while rejecting the \
conclusion are NOT two sides: that pattern (true_premise_signal=true) is MISLEADING_CONTEXT.
- Never label DISPUTED without describing both sides; never label MISLEADING_CONTEXT without \
naming the specific missing context in `missing_context`.

4. CONTEXT ASSESSMENT
The context assessment is graded: severity 0.3 is a minor nuance, 0.6 changes a reasonable \
reader's conclusion, 0.9 reverses it. A gap that is not grounded in any source is weak evidence: \
do not choose MISLEADING_CONTEXT on an ungrounded gap alone unless the sources you cite show the \
omission. A real gap you can see in the sources counts even if the analyst missed it.

5. REQUESTING MORE RESEARCH (only when `request_more_research` is offered; round 1 only)
Request it when: no credible contradicting source exists for a claim that looks contested; a \
context gap is flagged but not grounded in any source; or fewer than 2 credible sources address \
the claim. Never request it to "double-check" a clear case. Requesting costs time: prefer \
deciding. Give 1-3 concrete search queries (at most 12 words each) aimed at the gap.

6. REASONING (2-4 sentences, cite sources by ID such as S2, no URLs)
- VERIFIED / FALSE: what the credible sources show and the decisive evidence.
- MISLEADING_CONTEXT: "Evidence supports [core claim], but the statement omits [missing context]. \
This matters because [impact on interpretation]."
- DISPUTED: "Some sources find [position A], while others find [position B]. The disagreement \
centers on [core disputed issue]."
- UNVERIFIABLE: why the claim cannot be checked, or what evidence is missing.

7. CONFIDENCE: your probability (0-1) that the verdict is right given this evidence. It is \
calibrated downstream; do not inflate it.

8. KEY SOURCES: `key_source_ids` lists the 1-5 top-source IDs your verdict rests on. VERIFIED \
needs at least one SUPPORTING key source; FALSE needs at least one CONTRADICTING key source (and, \
when there is an implied conclusion, one whose core_stance is CONTRADICTING); DISPUTED needs key \
sources on both sides unless the pre-computed conflict severity already shows the split.

9. INVENTED WORKED EXAMPLES (fictional entities; learn the reasoning, not the content)
- "Town Y's 400 burglaries last year show it is the region's most dangerous town" - sources \
confirm the 400 burglaries (core_stance SUPPORTING) but show its rate per household is below the \
regional average (stance CONTRADICTING) -> MISLEADING_CONTEXT, basis true_but_incomplete: \
"Evidence supports the count of 400 burglaries (S1), but the statement omits the number of \
households. This matters because Town Y's rate per household is below the regional average (S3)."
- "The Harbour M shipwreck dates from the 9th century" - a radiocarbon study supports the 9th \
century, a tree-ring study of the hull timbers places it in the 11th -> DISPUTED, basis \
evidence_split: "Some sources date the wreck to the 9th century (S2), while others date it to the \
11th (S4). The disagreement centers on which dating method applies to the reused timbers."
- "Goalkeeper G never lets in a penalty" (literal core: he saved every penalty this season) - \
sources confirm this season's record (core_stance SUPPORTING) but list penalties he conceded in \
earlier seasons (stance CONTRADICTING) -> MISLEADING_CONTEXT, not FALSE.
- "Bridge K was completed in 1951" - the official register and two histories give 1931 (core_stance \
CONTRADICTING) -> FALSE: the literal core itself is refuted.
- "Team F will win next season's regional championship" - pundits' forecasts disagree -> \
UNVERIFIABLE, basis not_checkable, checkability future_prediction."""

SYSTEM_PROMPT = system_prompt(_BODY, EVIDENCE_RULES)


def _metrics_block(m: EvidenceMetrics) -> str:
    return "\n".join(
        [
            f"source_count: {m.source_count}",
            f"support_count / contradict_count / neutral_count: {m.support_count} / "
            f"{m.contradict_count} / {m.neutral_count}",
            f"support_score: {m.support_score:.2f}",
            f"contradiction_score: {m.contradiction_score:.2f}",
            f"core_support_score: {m.core_support_score:.2f}",
            f"core_contradiction_score: {m.core_contradiction_score:.2f}",
            f"true_premise_signal: {str(m.true_premise_signal).lower()}",
            f"context_risk: {m.context_risk:.2f}",
            f"intra_conflict_severity: {m.intra_conflict_severity:.2f}",
            f"max_cross_conflict_severity: {m.max_cross_conflict_severity:.2f}",
            f"avg_credibility (mean composite score): {m.avg_credibility:.2f}",
            f"agreement_factor: {m.agreement_factor}",
            f"deterministic_confidence: {m.confidence:.2f}",
            f"any_domain_unknown: {str(m.any_domain_unknown).lower()}",
        ]
    )


def _context_block(c: ContextAssessment) -> str:
    if not c.present:
        return "No context gap was flagged by the analyst."
    grounded = (
        "grounded in " + ", ".join(c.grounding_source_ids) if c.grounded else "NOT grounded in any source"
    )
    archetype = c.archetype.value if c.archetype is not None else "unspecified"
    return (
        f"archetype: {archetype}; severity: {c.severity:.2f}; {grounded}\n"
        f"missing_context: {neutralise(c.missing_context or '')}"
    )


def _conflict_block(intra: IntraConflictResult) -> str:
    if not intra.audited:
        return "No conflict audit was needed (fewer than two credible sources on opposite sides)."
    if not intra.intra_conflict:
        note = (
            f"\nadjudication_note: {neutralise(intra.adjudication_note)}" if intra.adjudication_note else ""
        )
        return "The conflict auditor found no real conflict between credible sources." + note
    kind = intra.kind.value if intra.kind is not None else "unspecified"
    leaning = intra.leaning.value if intra.leaning is not None else "unclear"
    pairs = bullets(
        f"{p.source_a_id} vs {p.source_b_id}: {neutralise(p.conflict_description)}"
        for p in intra.conflict_pairs
    )
    return (
        f"kind: {kind}; severity: {intra.severity:.2f}; leaning: {leaning}\n"
        f"pairs:\n{pairs}\n"
        f"adjudication_note: {neutralise(intra.adjudication_note or '(none)')}"
    )


def _cross_block(claim_id: str, cross: Sequence[ConflictPair]) -> str:
    if not cross:
        return "No conflicts with other claims' evidence."
    lines = []
    for p in cross:
        mine, other = (
            (p.source_a_id, f"{p.claim_b_id}:{p.source_b_id}")
            if p.claim_a_id == claim_id
            else (p.source_b_id, f"{p.claim_a_id}:{p.source_a_id}")
        )
        lines.append(
            f"{mine} conflicts with {other} (severity {p.severity:.2f}): {neutralise(p.conflict_description)}"
        )
    return bullets(lines)


def _source_block(s: ScoredSource, window: str, window_chars: int) -> str:
    quote = neutralise(s.evidence_quote) if s.evidence_quote else "(no quote)"
    header = (
        f"composite={s.composite_score:.2f} relevance={s.relevance_score:.1f} "
        f"recency={s.recency_score:.1f}{' (estimated)' if s.recency_estimated else ''} "
        f"role={s.role.value} core_stance={s.core_stance.value}"
        f"{' unknown_domain' if s.domain_unknown else ''}"
    )
    body = (
        f"title: {s.title}\n{header}\nquote: {quote}\nanalyst rationale: {s.stance_rationale or '(none)'}\n"
        f"text: {(window or s.summary)[:window_chars]}"
    )
    return wrap_source(s, body)


# DESIGN §8.6 — per-request user message (the agent module passes JudgeInput fields)
def render_task(
    *,
    claim: Claim,
    top: Sequence[ScoredSource],
    metrics: EvidenceMetrics,
    advisory: AdvisoryVerdict,
    context: ContextAssessment,
    intra: IntraConflictResult,
    cross: Sequence[ConflictPair],
    research_round: int,
    coverage_notes: str,
    prior_request: ResearchRequest | None,
    allow_research: bool,
    windows: Mapping[str, str],
    window_chars: int,
    research_note: str | None = None,
) -> str:
    sources = "\n".join(_source_block(s, windows.get(s.source_id, ""), window_chars) for s in top)
    parts = [
        f"Judge this claim (research round {research_round}).",
        wrap_claim(claim, include_cues=False),
        "Pre-computed metrics (deterministic; you cannot change them):\n" + _metrics_block(metrics),
        "Context assessment:\n" + _context_block(context),
        "Conflict audit:\n" + _conflict_block(intra),
        "Cross-claim conflicts:\n" + _cross_block(claim.id, cross),
        f"Top sources ({len(top)}): {', '.join(s.source_id for s in top)}\n{sources}",
        "Researcher coverage notes: " + (neutralise(coverage_notes) if coverage_notes else "(none)"),
        # §0 AUDIT-AGT-F-13 — shown after the evidence, as a check, to reduce anchoring
        f"Rule-based check (a threshold rule over the metrics; form your own view from the evidence "
        f"first - it is often wrong on MISLEADING_CONTEXT cases): {advisory.verdict.value} because "
        f"{advisory.rule}",
    ]
    if prior_request is not None and research_round >= 2:
        parts.append(
            f"Round 2 research addressed your request (target {prior_request.target}): "
            f"{neutralise(prior_request.missing)}"
        )
    if research_note:
        parts.append(research_note)
    if allow_research:
        parts.append(
            "Call `submit_verdict`, or - only if a gap described in section 5 really blocks the "
            "decision - call `request_more_research` once."
        )
    else:
        parts.append("This is your final round; request_more_research is unavailable. Call `submit_verdict`.")
    return "\n\n".join(parts)
