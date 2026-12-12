"""ConflictAuditor agent (DESIGN §8.4, D-2, D-3): spec + `submit_conflict_audit` + run_conflict_auditor().

Absorbs v1 `C:\\Claude\\ClaimTrace\\app\\agents\\intra_claim_conflict.py` and the v1 Conflict
Arbiter (`verdict_synthesizer.py` Step 6). v1 guards kept: pair sources must come from the
eligible (credibility > 6.0) set, and URLs the model writes that are not ledger URLs are replaced
with "[source removed]".
"""

import re

from pydantic import BaseModel, Field

from claimtrace_agent.agents.env import AgentEnv, tier_for
from claimtrace_agent.evidence.ledger import ResearchScratch
from claimtrace_agent.models.common import AgentName, ConflictKind, ConflictLeaning
from claimtrace_agent.models.domain import Claim, IntraConflictResult, ScoredSource, SourcePair
from claimtrace_agent.prompts import conflict_auditor as prompt
from claimtrace_agent.prompts.versions import PROMPT_VERSION
from claimtrace_agent.runtime.agent import AgentContext, AgentFailure, AgentResult, AgentSpec
from claimtrace_agent.runtime.loop import run_agent
from claimtrace_agent.runtime.tool import Tool, ToolContext, ToolOutput, ToolValidationError

ELIGIBLE_CREDIBILITY = 6.0  # v1 _CREDIBILITY_THRESHOLD (strict >)
CONFLICT_MAX_TOOL_CALLS = 4
URL_RE = re.compile(r"https?://[^\s\"'<>)\]]+")
REMOVED = "[source removed]"


class ConflictPairArgs(BaseModel):  # DESIGN §8.4 (descriptions: AUDIT-AGT-F-16)
    source_a_id: str = Field(description="An eligible source ID.")
    source_b_id: str = Field(description="A different eligible source ID.")
    conflict_description: str = Field(max_length=500, description="What the two sources disagree on.")


class SubmitConflictAuditArgs(BaseModel):  # DESIGN §8.4
    intra_conflict: bool = Field(
        description="False when the sources do not disagree about the same fact or conclusion."
    )
    severity: float = Field(
        ge=0, le=1, description="0.5 minor, 0.7 meaningful, 0.8+ authoritative; 0 if no conflict."
    )
    kind: ConflictKind | None = Field(
        description="factual, methodological, temporal or scope; null if no conflict."
    )
    conflict_pairs: list[ConflictPairArgs] = Field(
        max_length=5, description="The conflicting pairs; empty if none."
    )
    leaning: ConflictLeaning = Field(
        description="Which side the strongest evidence favours after adjudication."
    )
    adjudication_note: str = Field(max_length=600, description="Reasoning, naming sources by ID. No URLs.")
    adjudication_source_ids: list[str] = Field(max_length=4, description="IDs the adjudication relied on.")


# DESIGN §8.4 / §16.1 — URLs in model text that are not known source URLs → "[source removed]"
def strip_foreign_urls(text: str, allowed_urls: set[str]) -> str:
    return URL_RE.sub(lambda m: m.group(0) if m.group(0) in allowed_urls else REMOVED, text)


# DESIGN §8.4 — the eligible set for conflict pairs (strict > 6.0, as in v1)
def eligible_sources(top: list[ScoredSource]) -> list[ScoredSource]:
    return [s for s in top if s.credibility_score > ELIGIBLE_CREDIBILITY]


# DESIGN §8.4 — terminal tool
def make_submit_conflict_audit_tool(claim: Claim, top: list[ScoredSource]) -> Tool[SubmitConflictAuditArgs]:
    eligible = {s.source_id: s for s in eligible_sources(top)}
    top_ids = {s.source_id for s in top}

    async def handler(args: SubmitConflictAuditArgs, ctx: ToolContext) -> ToolOutput:
        scratch: ResearchScratch | None = ctx.scratch
        ledger_ids = {s.source_id for s in scratch.ledger.sources} if scratch is not None else set()
        known_ids = ledger_ids | top_ids
        allowed_urls = {s.url for s in top}
        if scratch is not None:
            allowed_urls |= {s.url for s in scratch.ledger.sources}
        problems: list[str] = []
        warnings: list[str] = []
        pairs: list[SourcePair] = []
        # pairs only matter when a conflict is claimed (intra_conflict=False clears them)
        for i, p in enumerate(args.conflict_pairs if args.intra_conflict else []):
            bad = [sid for sid in (p.source_a_id, p.source_b_id) if sid not in eligible]
            if bad or p.source_a_id == p.source_b_id:
                why = (
                    f"ids not in the eligible set ({', '.join(eligible)}): {', '.join(bad)}"
                    if bad
                    else "source_a_id and source_b_id must differ"
                )
                problems.append(f"conflict_pairs[{i}]: {why}")
                continue
            a, b = eligible[p.source_a_id], eligible[p.source_b_id]
            pairs.append(
                SourcePair(
                    source_a_id=a.source_id,
                    source_b_id=b.source_id,
                    source_a_url=a.url,
                    source_b_url=b.url,
                    conflict_description=strip_foreign_urls(p.conflict_description, allowed_urls)[:500],
                )
            )
        unknown_adj = [sid for sid in args.adjudication_source_ids if sid not in known_ids]
        if unknown_adj:
            problems.append(f"adjudication_source_ids not in the ledger: {', '.join(unknown_adj)}")
        intra = args.intra_conflict
        if intra and not args.conflict_pairs:
            problems.append("intra_conflict=true requires at least one conflict pair")
        if problems and not ctx.final_turn:
            raise ToolValidationError(
                "The audit was rejected. Fix these problems and call submit_conflict_audit again:\n"
                + "\n".join(f"- {p}" for p in problems)
            )
        warnings.extend(f"final turn: {p}" for p in problems)
        if intra and not pairs:
            warnings.append("final turn: intra_conflict without a valid pair → no conflict")
            intra = False
        severity = args.severity if intra else 0.0
        if not args.intra_conflict and (args.severity > 0 or args.conflict_pairs):
            warnings.append("coerced: severity 0 and pairs cleared (intra_conflict=false)")
        note = strip_foreign_urls(args.adjudication_note, allowed_urls).strip()
        result = IntraConflictResult(
            claim_id=claim.id,
            audited=True,
            intra_conflict=intra,
            severity=severity,
            kind=args.kind if intra else None,
            conflict_pairs=pairs if intra else [],
            leaning=args.leaning,
            adjudication_note=note[:600] or None,
            adjudication_source_ids=[
                sid for sid in dict.fromkeys(args.adjudication_source_ids) if sid in known_ids
            ],
        )
        return ToolOutput(
            content="accepted" + (" with warnings: " + "; ".join(warnings) if warnings else ""),
            payload=result,
            summary=(
                f"conflict severity {severity:.2f}, leaning {args.leaning.value}" if intra else "no conflict"
            ),
            warnings=warnings,
        )

    return Tool(
        name="submit_conflict_audit",
        description=(
            "Submit the conflict audit: whether credible sources really conflict, severity, kind, "
            "conflicting pairs (eligible IDs only), the leaning after adjudication, and a short note."
        ),
        args_model=SubmitConflictAuditArgs,
        handler=handler,
        terminal=True,
    )


# DESIGN §8.4 — tier smart, 4 turns, CONFLICT_TIMEOUT_S, 4096 tokens, 4 tool calls
def build_conflict_spec(
    env: AgentEnv, claim: Claim, top: list[ScoredSource]
) -> AgentSpec[IntraConflictResult]:
    settings = env.settings
    return AgentSpec(
        name=AgentName.CONFLICT_AUDITOR,
        system_prompt=prompt.SYSTEM_PROMPT,
        tools=(
            env.tool("web_search"),
            env.tool("fetch_page"),
            make_submit_conflict_audit_tool(claim, top),
        ),
        tier=tier_for(AgentName.CONFLICT_AUDITOR, settings),
        max_turns=4,
        timeout_s=settings.conflict_timeout_s,
        max_output_tokens=4096,
        max_tool_calls=CONFLICT_MAX_TOOL_CALLS,
        final_tool="submit_conflict_audit",
        temperature=0.2,
        prompt_version=PROMPT_VERSION,
    )


# DESIGN §8.4 — failure default (v1 conservative default): audited, no conflict, severity 0
def default_conflict(claim: Claim) -> IntraConflictResult:
    return IntraConflictResult(claim_id=claim.id, audited=True, intra_conflict=False, severity=0.0)


# DESIGN §8.4 — never raises (except CancelledError). `scratch` must have issued_by="conflict_auditor".
async def run_conflict_auditor(
    env: AgentEnv, claim: Claim, top: list[ScoredSource], scratch: ResearchScratch, *, round: int = 1
) -> AgentResult[IntraConflictResult]:
    spec = build_conflict_spec(env, claim, top)
    ctx = env.context(agent=AgentName.CONFLICT_AUDITOR, claim_id=claim.id, scratch=scratch, round=round)
    eligible = eligible_sources(top)
    others = [s for s in top if s not in eligible]
    task = prompt.render_task(claim, eligible, others, window_chars=env.settings.judge_window_chars)

    def on_failure(failure: AgentFailure, fctx: AgentContext) -> IntraConflictResult:
        return default_conflict(claim)

    return await run_agent(spec, task=task, ctx=ctx, on_failure=on_failure)
