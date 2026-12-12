"""CrossClaimAuditor agent (DESIGN §8.5): spec + `submit_cross_conflicts` + run_cross_claim_auditor().

v1 hallucination guards 4a-4d from `C:\\Claude\\ClaimTrace\\app\\agents\\cross_reference.py` are
ported over qualified IDs ("c1:S3"): ids exist, claims differ, canonical URLs differ, and the two
URLs' claim-membership sets differ. Invalid pairs are dropped with a warning, never rejected.
Final severity = v1 credibility weighting (§12.4 `cross_conflict_severity`).
"""

from collections.abc import Sequence

from pydantic import BaseModel, Field

from claimtrace_agent.agents.env import AgentEnv, tier_for
from claimtrace_agent.deterministic.metrics import cross_conflict_severity
from claimtrace_agent.deterministic.urls import canonicalize_url
from claimtrace_agent.models.common import AgentName
from claimtrace_agent.models.domain import Claim, ConflictPair, ScoredSource
from claimtrace_agent.prompts import cross_claim_auditor as prompt
from claimtrace_agent.prompts.versions import PROMPT_VERSION
from claimtrace_agent.runtime.agent import AgentContext, AgentFailure, AgentResult, AgentSpec
from claimtrace_agent.runtime.loop import run_agent
from claimtrace_agent.runtime.tool import Tool, ToolContext, ToolOutput

QUALIFIED_ID_PATTERN = r"^c[1-6]:S[1-9][0-9]{0,2}$"


class CrossPairArgs(BaseModel):  # DESIGN §8.5 (descriptions: AUDIT-AGT-F-16)
    source_a: str = Field(pattern=QUALIFIED_ID_PATTERN, description="Qualified ID claim:source, e.g. c1:S2.")
    source_b: str = Field(
        pattern=QUALIFIED_ID_PATTERN, description="A source of a different claim, e.g. c2:S4."
    )
    conflict_description: str = Field(max_length=500, description="The contradictory facts or figures.")
    severity: float = Field(ge=0, le=1, description="How directly the two sources contradict each other.")


class SubmitCrossConflictsArgs(BaseModel):  # DESIGN §8.5
    pairs: list[CrossPairArgs] = Field(
        max_length=10, description="Conflicting cross-claim pairs; empty if none."
    )


def _canonical(url: str) -> str:
    try:
        return canonicalize_url(url)
    except Exception:  # defensive: a malformed URL still compares by its raw form
        return url


# DESIGN §8.5 — validate + weight pairs (guards 4a-4d); returns (pairs, warnings)
def validate_pairs(
    args: SubmitCrossConflictsArgs, items: Sequence[tuple[Claim, Sequence[ScoredSource]]]
) -> tuple[list[ConflictPair], list[str]]:
    by_qid: dict[str, tuple[str, ScoredSource]] = {}
    membership: dict[str, set[str]] = {}
    for claim, sources in items:
        for s in sources:
            by_qid[f"{claim.id}:{s.source_id}"] = (claim.id, s)
            membership.setdefault(_canonical(s.url), set()).add(claim.id)
    pairs: list[ConflictPair] = []
    warnings: list[str] = []
    seen: set[frozenset[str]] = set()
    for i, p in enumerate(args.pairs):
        a, b = by_qid.get(p.source_a), by_qid.get(p.source_b)
        if a is None or b is None:  # 4a — ids must exist
            warnings.append(f"pairs[{i}] dropped: unknown id")
            continue
        (claim_a, src_a), (claim_b, src_b) = a, b
        if claim_a == claim_b:  # different claims only
            warnings.append(f"pairs[{i}] dropped: both sources belong to {claim_a}")
            continue
        url_a, url_b = _canonical(src_a.url), _canonical(src_b.url)
        if url_a == url_b:  # 4b — a page cannot conflict with itself
            warnings.append(f"pairs[{i}] dropped: same page")
            continue
        if membership.get(url_a) == membership.get(url_b):  # 4d — identical claim membership
            warnings.append(f"pairs[{i}] dropped: identical claim membership")
            continue
        key = frozenset({p.source_a, p.source_b})
        if key in seen:
            warnings.append(f"pairs[{i}] dropped: duplicate pair")
            continue
        seen.add(key)
        pairs.append(
            ConflictPair(
                claim_a_id=claim_a,
                claim_b_id=claim_b,
                source_a_id=src_a.source_id,
                source_b_id=src_b.source_id,
                source_a_url=src_a.url,
                source_b_url=src_b.url,
                conflict_description=p.conflict_description[:500],
                severity=cross_conflict_severity(
                    p.severity, src_a.credibility_score, src_b.credibility_score
                ),
            )
        )
    return pairs, warnings


# DESIGN §8.5 — terminal tool (never rejects; drops invalid pairs with warnings)
def make_submit_cross_conflicts_tool(
    items: Sequence[tuple[Claim, Sequence[ScoredSource]]],
) -> Tool[SubmitCrossConflictsArgs]:
    async def handler(args: SubmitCrossConflictsArgs, ctx: ToolContext) -> ToolOutput:
        pairs, warnings = validate_pairs(args, items)
        return ToolOutput(
            content=f"accepted {len(pairs)} pair(s)" + (f"; dropped {len(warnings)}" if warnings else ""),
            payload=pairs,
            summary=f"{len(pairs)} cross-claim conflicts"
            + (f" ({len(warnings)} dropped)" if warnings else ""),
            warnings=warnings,
        )

    return Tool(
        name="submit_cross_conflicts",
        description=(
            "Submit source pairs from DIFFERENT claims that directly contradict each other, using the "
            "qualified IDs shown (e.g. c1:S3). An empty list is a valid answer."
        ),
        args_model=SubmitCrossConflictsArgs,
        handler=handler,
        terminal=True,
    )


# DESIGN §8.5 — tier fast, 3 turns, CROSS_CLAIM_TIMEOUT_S, 4096 tokens
def build_cross_spec(
    env: AgentEnv, items: Sequence[tuple[Claim, Sequence[ScoredSource]]]
) -> AgentSpec[list[ConflictPair]]:
    return AgentSpec(
        name=AgentName.CROSS_CLAIM_AUDITOR,
        system_prompt=prompt.SYSTEM_PROMPT,
        tools=(make_submit_cross_conflicts_tool(items),),
        tier=tier_for(AgentName.CROSS_CLAIM_AUDITOR, env.settings),
        max_turns=3,
        timeout_s=env.settings.cross_claim_timeout_s,
        max_output_tokens=4096,
        max_tool_calls=0,
        final_tool="submit_cross_conflicts",
        temperature=0.2,
        prompt_version=PROMPT_VERSION,
    )


# DESIGN §8.5 — never raises; failure default [] (orchestrator adds CROSS_CLAIM_FAILED)
async def run_cross_claim_auditor(
    env: AgentEnv, items: list[tuple[Claim, list[ScoredSource]]]
) -> AgentResult[list[ConflictPair]]:
    spec = build_cross_spec(env, items)
    ctx = env.context(agent=AgentName.CROSS_CLAIM_AUDITOR, claim_id=None)

    def on_failure(failure: AgentFailure, fctx: AgentContext) -> list[ConflictPair]:
        return []

    return await run_agent(spec, task=prompt.render_task(items), ctx=ctx, on_failure=on_failure)
