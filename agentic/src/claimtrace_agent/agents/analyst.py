"""EvidenceAnalyst agent (DESIGN §8.3, §9): spec + `submit_assessment` tool + run_analyst().

Replaces v1 `C:\\Claude\\ClaimTrace\\app\\agents\\evidence_ranking.py` (LLM relevance/role) and
`C:\\Claude\\ClaimTrace\\app\\agents\\context_analysis.py` (context gap) with one call (L-28). The
v1 relevance clamp is kept (validation bounds); v1's silent "omitted → NEUTRAL" becomes a
correctable validation error, and the v1 A4 all-neutral fallback becomes ANALYSIS_DEFAULTED (L-17).
"""

from pydantic import BaseModel, Field

from claimtrace_agent.agents.env import AgentEnv, tier_for
from claimtrace_agent.deterministic.text import find_normalized, is_grounding_quote
from claimtrace_agent.models.common import AgentName, ContextArchetype, Stance
from claimtrace_agent.models.domain import (
    SOURCE_ID_PATTERN,
    Claim,
    ContextAssessment,
    EvidenceAssessment,
    SourceAssessment,
    SourceRecord,
)
from claimtrace_agent.prompts import analyst as prompt
from claimtrace_agent.prompts.versions import PROMPT_VERSION
from claimtrace_agent.runtime.agent import AgentContext, AgentFailure, AgentResult, AgentSpec
from claimtrace_agent.runtime.loop import run_agent
from claimtrace_agent.runtime.tool import Tool, ToolContext, ToolOutput, ToolValidationError

CONTEXT_PREFIX = "Context missing:"
DEFAULT_RATIONALE = "analysis unavailable"
COERCED_PREFIX = "coerced:"  # warnings that record a silent normalisation, not a relaxed rule


class SourceAssessmentArgs(BaseModel):  # DESIGN §8.3 (descriptions: AUDIT-AGT-F-16)
    source_id: str = Field(pattern=SOURCE_ID_PATTERN, description="The source ID, e.g. S3.")
    relevance_score: float = Field(ge=0, le=10, description="How directly the source addresses this claim.")
    stance: Stance = Field(description="Position on the whole claim, including any implied conclusion.")
    core_stance: Stance = Field(description="Position on the literal core only.")
    evidence_quote: str = Field(max_length=300, description="Verbatim from the source text; '' if NEUTRAL.")
    rationale: str = Field(max_length=240, description="Why this stance. No URLs.")


class ContextArgs(BaseModel):  # DESIGN §8.3
    present: bool = Field(description="True only if a material context gap would mislead a reader.")
    archetype: ContextArchetype | None = Field(description="The gap's archetype; null when present is false.")
    severity: float = Field(ge=0, le=1, description="0.3 minor, 0.6 changes the conclusion, 0.9 reverses it.")
    missing_context: str | None = Field(max_length=300, description='Starts with "Context missing:".')
    grounding_source_ids: list[str] = Field(
        max_length=5, description="IDs of sources that state the context."
    )


class SubmitAssessmentArgs(BaseModel):  # DESIGN §8.3
    assessments: list[SourceAssessmentArgs] = Field(
        description="One entry per input source, each exactly once."
    )
    context: ContextArgs = Field(description="One context-gap assessment for the claim.")


# DESIGN §8.3 — the text a quote must come from (what the analyst was shown)
def quote_haystack(record: SourceRecord) -> str:
    return f"{record.title}\n{prompt.source_text(record)}"


def _with_prefix(text: str) -> str:
    stripped = text.strip()
    return stripped if stripped.startswith(CONTEXT_PREFIX) else f"{CONTEXT_PREFIX} {stripped}"


class _Checker:
    # DESIGN §8.3 — validation rules 1-4 for one submission
    def __init__(self, claim: Claim, sources: list[SourceRecord], final: bool) -> None:
        self.claim = claim
        self.by_id = {s.source_id: s for s in sources}
        self.order = [s.source_id for s in sources]
        self.final = final
        self.problems: list[str] = []
        self.warnings: list[str] = []

    def assessments(self, items: list[SourceAssessmentArgs]) -> list[SourceAssessment]:
        # rule 1 — every input id exactly once, no unknown ids
        counts: dict[str, int] = {}
        for a in items:
            counts[a.source_id] = counts.get(a.source_id, 0) + 1
        missing = [sid for sid in self.order if sid not in counts]
        extra = sorted({a.source_id for a in items if a.source_id not in self.by_id})
        dupes = sorted(sid for sid, n in counts.items() if n > 1 and sid in self.by_id)
        if missing or extra or dupes:
            parts = []
            if missing:
                parts.append(f"missing assessments for: {', '.join(missing)}")
            if extra:
                parts.append(f"unknown source ids (not in the input): {', '.join(extra)}")
            if dupes:
                parts.append(f"assessed more than once: {', '.join(dupes)}")
            msg = "; ".join(parts) + f". Assess exactly these sources once each: {', '.join(self.order)}."
            if not self.final:
                self.problems.append(msg)
            else:
                self.warnings.append(f"final turn: {msg}")
        first: dict[str, SourceAssessmentArgs] = {}
        for a in items:
            if a.source_id in self.by_id and a.source_id not in first:
                first[a.source_id] = a
        out: list[SourceAssessment] = []
        for sid in self.order:
            chosen = first.get(sid)
            out.append(_neutral(sid, "not assessed") if chosen is None else self._one(chosen))
        return out

    def _one(self, a: SourceAssessmentArgs) -> SourceAssessment:
        stance, core = a.stance, a.core_stance
        quote = a.evidence_quote.strip()
        # rule 3 — no implied conclusion ⇒ core_stance == stance (coerced, never rejected)
        if self.claim.implied_conclusion is None and core != stance:
            self.warnings.append(
                f"{COERCED_PREFIX} core_stance set to stance for {a.source_id} (no implied conclusion)"
            )
            core = stance
        # rule 2 — a non-NEUTRAL stance needs a verbatim quote from the source text
        opinionated = stance != Stance.NEUTRAL or core != Stance.NEUTRAL
        haystack = quote_haystack(self.by_id[a.source_id])
        found = bool(quote) and find_normalized(haystack, quote)
        # §0 AUDIT-SEC-L-2 — a stance must rest on a substantive quote, not "the" / "and"
        grounding = found and is_grounding_quote(haystack, quote)
        if opinionated and not grounding:
            if not quote:
                reason = "evidence_quote is empty"
            elif not found:
                reason = "evidence_quote not found verbatim in the source"
            else:
                reason = "evidence_quote is too short to ground a stance (use at least 4 words)"
            if not self.final:
                self.problems.append(
                    f"{a.source_id}: {reason}. Copy the supporting text exactly from inside the "
                    f'<source id="{a.source_id}"> tag, or set stance and core_stance to NEUTRAL.'
                )
            else:
                self.warnings.append(f"quote not found → NEUTRAL for {a.source_id}")
            stance, core, quote = Stance.NEUTRAL, Stance.NEUTRAL, ""
        elif not opinionated and quote and not found:
            quote = ""  # a neutral source with an unverifiable quote: drop the quote silently
        return SourceAssessment(
            source_id=a.source_id,
            relevance_score=max(0.0, min(10.0, a.relevance_score)),
            stance=stance,
            core_stance=core,
            evidence_quote=quote[:300],
            rationale=a.rationale[:240],
        )

    def context(self, c: ContextArgs) -> ContextAssessment:
        # rule 4 — coherent, grounded context assessment
        if not c.present:
            if c.archetype is not None or c.severity > 0 or c.missing_context or c.grounding_source_ids:
                self.warnings.append(f"{COERCED_PREFIX} context present=false cleared")
            return ContextAssessment(present=False)
        unknown = [sid for sid in c.grounding_source_ids if sid not in self.by_id]
        incomplete = []
        if c.archetype is None:
            incomplete.append("archetype is required when present=true")
        if c.severity <= 0:
            incomplete.append("severity must be > 0 when present=true")
        if not (c.missing_context or "").strip():
            incomplete.append('missing_context ("Context missing: ...") is required when present=true')
        if unknown:
            incomplete.append(
                f"grounding_source_ids not in the input: {', '.join(unknown)} "
                f"(use only {', '.join(self.order)})"
            )
        if incomplete:
            if not self.final:
                self.problems.append("context: " + "; ".join(incomplete) + ".")
            elif c.archetype is None or c.severity <= 0 or not (c.missing_context or "").strip():
                self.warnings.append("final turn: incomplete context gap dropped")
                return ContextAssessment(present=False)
            else:
                self.warnings.append(f"final turn: unknown grounding ids dropped: {', '.join(unknown)}")
        grounding = [sid for sid in dict.fromkeys(c.grounding_source_ids) if sid in self.by_id]
        return ContextAssessment(
            present=True,
            archetype=c.archetype,
            severity=c.severity,
            missing_context=_with_prefix(c.missing_context or "")[:300],
            grounding_source_ids=grounding,
            grounded=False,  # set by the orchestrator (§9.4)
        )


def _neutral(source_id: str, rationale: str = DEFAULT_RATIONALE) -> SourceAssessment:
    return SourceAssessment(
        source_id=source_id,
        relevance_score=0.0,
        stance=Stance.NEUTRAL,
        core_stance=Stance.NEUTRAL,
        evidence_quote="",
        rationale=rationale,
    )


# DESIGN §8.3 — terminal tool for one claim's candidate set
def make_submit_assessment_tool(claim: Claim, sources: list[SourceRecord]) -> Tool[SubmitAssessmentArgs]:
    async def handler(args: SubmitAssessmentArgs, ctx: ToolContext) -> ToolOutput:
        checker = _Checker(claim, sources, ctx.final_turn)
        assessments = checker.assessments(args.assessments)
        context = checker.context(args.context)
        if checker.problems:
            raise ToolValidationError(
                "The assessment was rejected. Fix every problem below and call submit_assessment "
                "again with ALL sources:\n" + "\n".join(f"- {p}" for p in checker.problems)
            )
        stances = [a.stance for a in assessments]
        summary = (
            f"{stances.count(Stance.SUPPORTING)} supporting, {stances.count(Stance.CONTRADICTING)} "
            f"contradicting, {stances.count(Stance.NEUTRAL)} neutral"
            + (f"; context gap {context.severity:.1f}" if context.present else "")
        )
        return ToolOutput(
            content="accepted"
            + (" with warnings: " + "; ".join(checker.warnings) if checker.warnings else ""),
            payload=EvidenceAssessment(claim_id=claim.id, assessments=assessments, context=context),
            summary=summary[:160],
            warnings=checker.warnings,
        )

    return Tool(
        name="submit_assessment",
        description=(
            "Submit one assessment per input source (relevance, stance, core_stance, verbatim quote, "
            "rationale) and one context-gap assessment for the claim."
        ),
        args_model=SubmitAssessmentArgs,
        handler=handler,
        terminal=True,
    )


# DESIGN §8.3 — tier smart, 3 turns, ANALYST_TIMEOUT_S, 6000 tokens, no non-terminal tools
def build_analyst_spec(
    env: AgentEnv, claim: Claim, sources: list[SourceRecord]
) -> AgentSpec[EvidenceAssessment]:
    return AgentSpec(
        name=AgentName.EVIDENCE_ANALYST,
        system_prompt=prompt.SYSTEM_PROMPT,
        tools=(make_submit_assessment_tool(claim, sources),),
        tier=tier_for(AgentName.EVIDENCE_ANALYST, env.settings),
        max_turns=3,
        timeout_s=env.settings.analyst_timeout_s,
        max_output_tokens=6000,
        max_tool_calls=0,
        final_tool="submit_assessment",
        temperature=0.2,
        prompt_version=PROMPT_VERSION,
    )


# DESIGN §8.3 — failure default: every source NEUTRAL with relevance 0, no context gap
def default_assessment(claim: Claim, sources: list[SourceRecord]) -> EvidenceAssessment:
    return EvidenceAssessment(
        claim_id=claim.id,
        assessments=[_neutral(s.source_id) for s in sources],
        context=ContextAssessment(present=False),
    )


# DESIGN §8.3 — never raises (except CancelledError)
async def run_analyst(
    env: AgentEnv, claim: Claim, sources: list[SourceRecord], *, round: int = 1
) -> AgentResult[EvidenceAssessment]:
    spec = build_analyst_spec(env, claim, sources)
    ctx = env.context(agent=AgentName.EVIDENCE_ANALYST, claim_id=claim.id, round=round)

    def on_failure(failure: AgentFailure, fctx: AgentContext) -> EvidenceAssessment:
        return default_assessment(claim, sources)

    return await run_agent(spec, task=prompt.render_task(claim, sources), ctx=ctx, on_failure=on_failure)
