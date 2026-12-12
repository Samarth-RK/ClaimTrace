"""VerdictJudge agent (DESIGN §8.6, D-8): spec + `submit_verdict` / `request_more_research` + run_judge().

Ported from the v1 Primary Judge in `C:\\Claude\\ClaimTrace\\app\\agents\\verdict_synthesizer.py`
(Option 2: the LLM decides, L-08) with its prompt-level rules turned into tool validation:
hard rules H1-H4 always reject; consistency rules C1-C6 reject on normal turns and become
`consistency_warnings` on the forced final turn. v1 `_remove_hallucinated_urls` is kept as
post-processing.
"""

import re
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, Field

from claimtrace_agent.agents.env import AgentEnv, tier_for
from claimtrace_agent.models.common import AgentName, Checkability, Stance, Verdict, VerdictBasis
from claimtrace_agent.models.domain import (
    AdvisoryVerdict,
    Claim,
    ConflictPair,
    ContextAssessment,
    EvidenceMetrics,
    IntraConflictResult,
    JudgeDecision,
    ResearchRequest,
    ScoredSource,
)
from claimtrace_agent.prompts import judge as prompt
from claimtrace_agent.prompts.versions import PROMPT_VERSION
from claimtrace_agent.runtime.agent import AgentContext, AgentFailure, AgentResult, AgentSpec
from claimtrace_agent.runtime.loop import run_agent
from claimtrace_agent.runtime.tool import Tool, ToolContext, ToolOutput, ToolValidationError

URL_RE = re.compile(r"https?://[^\s\"'<>)\]]+")
SOURCE_REF_RE = re.compile(r"\[?\b(S[1-9][0-9]{0,2})\b\]?")
REMOVED = "[source removed]"

# DESIGN §8.6.4 H2 — basis → the only verdict it may accompany (SYSTEM_ERROR never allowed)
BASIS_VERDICT: dict[VerdictBasis, Verdict] = {
    VerdictBasis.NOT_CHECKABLE: Verdict.UNVERIFIABLE,
    VerdictBasis.INSUFFICIENT_EVIDENCE: Verdict.UNVERIFIABLE,
    VerdictBasis.EVIDENCE_SUPPORTS: Verdict.VERIFIED,
    VerdictBasis.EVIDENCE_REFUTES: Verdict.FALSE,
    VerdictBasis.EVIDENCE_SPLIT: Verdict.DISPUTED,
    VerdictBasis.TRUE_BUT_INCOMPLETE: Verdict.MISLEADING_CONTEXT,
}

# DESIGN §8.6 — a decision, a research request, or None when the agent defaulted (WP3 amendment)
JudgeOutput = JudgeDecision | ResearchRequest | None

C2_LITERAL_MESSAGE = (
    "The literal core is not contradicted by any key source. If the fact is accurate but the "
    "conclusion is not supported, the verdict is MISLEADING_CONTEXT with basis true_but_incomplete."
)


@dataclass
class JudgeInput:  # DESIGN §8.6 (+ `windows`, `research_note`: WP3 amendment)
    claim: Claim
    top: list[ScoredSource]
    metrics: EvidenceMetrics
    advisory: AdvisoryVerdict
    context: ContextAssessment
    intra: IntraConflictResult
    cross: list[ConflictPair]
    research_round: int
    coverage_notes: str
    prior_request: ResearchRequest | None
    windows: dict[str, str] = field(default_factory=dict)  # source_id → page_window (or snippet)
    research_note: str | None = None  # e.g. "additional research was not available" (§10.3)


class SubmitVerdictArgs(BaseModel):  # DESIGN §8.6 (descriptions: AUDIT-AGT-F-16)
    verdict: Verdict = Field(description="One of the five verdicts.")
    verdict_basis: VerdictBasis = Field(description="Must match the verdict; system_error is not allowed.")
    checkability: Checkability = Field(
        description="checkable unless the claim cannot be checked in principle."
    )
    confidence: float = Field(
        ge=0, le=1, description="Your probability 0-1 that the verdict is right; do not inflate."
    )
    reasoning: str = Field(
        min_length=20, max_length=900, description="2-4 sentences citing source IDs. No URLs."
    )
    missing_context: str | None = Field(max_length=300, description="Required for MISLEADING_CONTEXT.")
    key_source_ids: list[str] = Field(max_length=5, description="Top-source IDs the verdict rests on.")


class RequestMoreResearchArgs(BaseModel):  # DESIGN §8.6
    target: Literal["counter", "context", "authoritative", "recency", "other"] = Field(
        description="The kind of evidence that is missing."
    )
    missing: str = Field(
        min_length=10, max_length=300, description="The specific gap that blocks the decision."
    )
    suggested_queries: list[str] = Field(
        min_length=1, max_length=3, description="1-3 concrete search queries, at most 12 words each."
    )


# DESIGN §8.6.4 — post-processing (never rejected): strip foreign URLs and [Sx] refs outside the top
def clean_reasoning(text: str, top: list[ScoredSource]) -> str:
    urls = {s.url for s in top}
    ids = {s.source_id for s in top}
    text = URL_RE.sub(lambda m: m.group(0) if m.group(0) in urls else REMOVED, text)
    text = SOURCE_REF_RE.sub(lambda m: m.group(0) if m.group(1) in ids else "", text)
    return re.sub(r"[ \t]{2,}", " ", text).strip()


# DESIGN §8.6.4 — returns (hard problems, consistency problems)
def check_verdict(args: SubmitVerdictArgs, inp: JudgeInput) -> tuple[list[str], list[str]]:
    hard: list[str] = []
    soft: list[str] = []
    by_id = {s.source_id: s for s in inp.top}
    # H1 — key ids ⊂ top ids
    unknown = [sid for sid in args.key_source_ids if sid not in by_id]
    if unknown:
        hard.append(
            f"H1 key_source_ids not among the top sources: {', '.join(unknown)} "
            f"(valid: {', '.join(by_id) or 'none'})."
        )
    # H2 — basis ↔ verdict
    if args.verdict_basis == VerdictBasis.SYSTEM_ERROR:
        hard.append("H2 verdict_basis system_error is reserved for the system; choose a real basis.")
    elif BASIS_VERDICT[args.verdict_basis] != args.verdict:
        hard.append(
            f"H2 verdict_basis {args.verdict_basis.value} requires verdict "
            f"{BASIS_VERDICT[args.verdict_basis].value}, not {args.verdict.value}."
        )
    # H3 — checkability ≠ checkable ⇔ basis == not_checkable
    not_checkable = args.checkability != Checkability.CHECKABLE
    if not_checkable != (args.verdict_basis == VerdictBasis.NOT_CHECKABLE):
        hard.append(
            "H3 checkability and basis disagree: a claim that is not checkable must use verdict "
            "UNVERIFIABLE with basis not_checkable, and basis not_checkable requires checkability "
            "future_prediction, unfalsifiable or private_or_unknowable. Sources estimating a forecast "
            "or debunking an unfalsifiable conspiracy do not make it checkable."
        )
    # H4 — MISLEADING ⇒ missing_context
    if args.verdict == Verdict.MISLEADING_CONTEXT and not (args.missing_context or "").strip():
        hard.append("H4 MISLEADING_CONTEXT requires missing_context naming the specific omitted context.")
    keys = [by_id[sid] for sid in args.key_source_ids if sid in by_id]
    roles = {s.role for s in keys}
    m = inp.metrics
    # C1 — VERIFIED ⇒ a SUPPORTING key source
    if args.verdict == Verdict.VERIFIED and Stance.SUPPORTING not in roles:
        soft.append("C1 VERIFIED needs at least one key source whose role is SUPPORTING.")
    # C2 — FALSE ⇒ CONTRADICTING key source; with an implied conclusion, a core-contradicting one
    if args.verdict == Verdict.FALSE:
        if Stance.CONTRADICTING not in roles:
            soft.append("C2 FALSE needs at least one key source whose role is CONTRADICTING.")
        elif inp.claim.implied_conclusion is not None and not any(
            s.core_stance == Stance.CONTRADICTING for s in keys
        ):
            soft.append("C2 " + C2_LITERAL_MESSAGE)
    # C3 — DISPUTED ⇒ both sides among key sources, or the pre-computed conflict severities.
    # §0 AUDIT-AGT-F-02: with true_premise_signal the sides must disagree on the LITERAL CORE.
    if args.verdict == Verdict.DISPUTED:
        severities = m.intra_conflict_severity >= 0.5 or m.max_cross_conflict_severity >= 0.6
        if m.true_premise_signal:
            cores = {s.core_stance for s in keys}
            both = Stance.SUPPORTING in cores and Stance.CONTRADICTING in cores
            if not (both or severities):
                soft.append(
                    "C3 DISPUTED needs key sources that disagree on the literal core (core_stance "
                    "SUPPORTING and core_stance CONTRADICTING). Here the sources confirm the fact and "
                    "reject only the conclusion (true_premise_signal=true): " + C2_LITERAL_MESSAGE
                )
        else:
            both = Stance.SUPPORTING in roles and Stance.CONTRADICTING in roles
            if not (both or severities):
                soft.append(
                    "C3 DISPUTED needs key sources on both sides (at least one SUPPORTING and one "
                    "CONTRADICTING) unless the conflict severity already shows the split. If only one "
                    "side exists, reconsider: literally true but missing context is MISLEADING_CONTEXT."
                )
    # C4 — MISLEADING ⇒ literal core not refuted
    if args.verdict == Verdict.MISLEADING_CONTEXT and m.core_contradiction_score >= 0.6:
        soft.append(
            f"C4 MISLEADING_CONTEXT requires the literal core not to be refuted, but "
            f"core_contradiction_score is {m.core_contradiction_score:.2f} (>= 0.6). If the literal "
            "core itself is contradicted, the verdict is FALSE."
        )
    # C5 — §0 AUDIT-AGT-F-12: a supported literal core with a refuted implication is the
    # MISLEADING_CONTEXT pattern, not DISPUTED or FALSE
    if (
        args.verdict in (Verdict.DISPUTED, Verdict.FALSE)
        and m.true_premise_signal
        and m.core_contradiction_score < 0.2
    ):
        soft.append(
            f"C5 true_premise_signal is true and core_contradiction_score is "
            f"{m.core_contradiction_score:.2f} (< 0.2): the literal fact is supported and only the "
            f"implied conclusion is contradicted. That is MISLEADING_CONTEXT with basis "
            f"true_but_incomplete, not {args.verdict.value}."
        )
    # C6 — §0 AUDIT-AGT-F-12: VERIFIED despite a grounded, material context gap
    if args.verdict == Verdict.VERIFIED and inp.context.grounded and m.context_risk >= 0.6:
        soft.append(
            f"C6 VERIFIED, but a context gap grounded in {', '.join(inp.context.grounding_source_ids)} "
            f"has context_risk {m.context_risk:.2f} (>= 0.6): it changes a reasonable reader's "
            "conclusion. Use MISLEADING_CONTEXT with that missing_context."
        )
    return hard, soft


def make_submit_verdict_tool(inp: JudgeInput) -> Tool[SubmitVerdictArgs]:  # DESIGN §8.6
    async def handler(args: SubmitVerdictArgs, ctx: ToolContext) -> ToolOutput:
        hard, soft = check_verdict(args, inp)
        problems = hard + ([] if ctx.final_turn else soft)
        if problems:
            raise ToolValidationError(
                "The verdict was rejected. Fix these problems and call submit_verdict again:\n"
                + "\n".join(f"- {p}" for p in problems)
            )
        warnings = [f"final turn: {p}" for p in soft]
        missing = (args.missing_context or "").strip() or None
        decision = JudgeDecision(
            verdict=args.verdict,
            verdict_basis=args.verdict_basis,
            checkability=args.checkability,
            confidence=args.confidence,
            reasoning=clean_reasoning(args.reasoning, inp.top)[:900].ljust(20, "."),
            missing_context=clean_reasoning(missing, inp.top)[:300] if missing else None,
            key_source_ids=list(dict.fromkeys(args.key_source_ids)),
        )
        return ToolOutput(
            content="accepted" + (" with warnings: " + "; ".join(warnings) if warnings else ""),
            payload=decision,
            summary=f"{args.verdict.value} ({args.verdict_basis.value}), confidence {args.confidence:.2f}",
            warnings=warnings,
        )

    return Tool(
        name="submit_verdict",
        description=(
            "Submit the final verdict with its basis, checkability, confidence, evidence-tied reasoning "
            "citing source IDs, missing_context (required for MISLEADING_CONTEXT) and key_source_ids."
        ),
        args_model=SubmitVerdictArgs,
        handler=handler,
        terminal=True,
    )


def make_request_research_tool() -> Tool[RequestMoreResearchArgs]:  # DESIGN §8.6 (H5)
    async def handler(args: RequestMoreResearchArgs, ctx: ToolContext) -> ToolOutput:
        queries = [q.strip() for q in args.suggested_queries]
        bad = [q for q in queries if not 3 <= len(q) <= 200]
        if bad:
            raise ToolValidationError("each suggested query must be 3-200 characters long.")
        req = ResearchRequest(target=args.target, missing=args.missing.strip(), suggested_queries=queries)
        return ToolOutput(
            content="research requested", payload=req, summary=f"research requested ({args.target})"
        )

    return Tool(
        name="request_more_research",
        description=(
            "Ask once for targeted extra research when a specific evidence gap blocks the decision "
            "(no credible counter-evidence on a contested claim, an ungrounded context gap, or fewer "
            "than 2 credible sources). Not for double-checking a clear case."
        ),
        args_model=RequestMoreResearchArgs,
        handler=handler,
        terminal=True,
    )


# DESIGN §8.6 — tier smart, 3 turns, JUDGE_TIMEOUT_S, 6000 tokens, terminal tools only
def build_judge_spec(env: AgentEnv, inp: JudgeInput, *, allow_research: bool) -> AgentSpec[JudgeOutput]:
    tools: tuple[Tool[Any], ...] = (make_submit_verdict_tool(inp),)
    if allow_research:
        tools = (*tools, make_request_research_tool())
    return AgentSpec(
        name=AgentName.VERDICT_JUDGE,
        system_prompt=prompt.SYSTEM_PROMPT,
        tools=tools,
        tier=tier_for(AgentName.VERDICT_JUDGE, env.settings),
        max_turns=3,
        timeout_s=env.settings.judge_timeout_s,
        max_output_tokens=6000,
        max_tool_calls=0,
        final_tool="submit_verdict",
        temperature=0.0,
        prompt_version=PROMPT_VERSION,
    )


# DESIGN §8.6 — the judge's user message for an input
def render_judge_task(env: AgentEnv, inp: JudgeInput, *, allow_research: bool) -> str:
    return prompt.render_task(
        claim=inp.claim,
        top=inp.top,
        metrics=inp.metrics,
        advisory=inp.advisory,
        context=inp.context,
        intra=inp.intra,
        cross=inp.cross,
        research_round=inp.research_round,
        coverage_notes=inp.coverage_notes,
        prior_request=inp.prior_request,
        allow_research=allow_research,
        windows=inp.windows,
        window_chars=env.settings.judge_window_chars,
        research_note=inp.research_note,
    )


# DESIGN §8.6 — never raises; on failure the output is None (the orchestrator builds UNVERIFIABLE
# + system_error + the failure's error flag + deterministic confidence, L-08)
async def run_judge(env: AgentEnv, inp: JudgeInput, *, allow_research: bool) -> AgentResult[JudgeOutput]:
    spec = build_judge_spec(env, inp, allow_research=allow_research)
    ctx = env.context(agent=AgentName.VERDICT_JUDGE, claim_id=inp.claim.id, round=inp.research_round)

    def on_failure(failure: AgentFailure, fctx: AgentContext) -> JudgeOutput:
        return None

    task = render_judge_task(env, inp, allow_research=allow_research)
    return await run_agent(spec, task=task, ctx=ctx, on_failure=on_failure)
