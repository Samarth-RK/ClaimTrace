"""Researcher agent (DESIGN §8.2): spec + `submit_evidence` tool + run_researcher().

The seed queries it builds on are v1's `_fallback_queries` (C:\\Claude\\ClaimTrace\\app\\agents\\
evidence_retrieval.py), run by the orchestrator before the first turn (L-15). The counter- and
context-search requirements make L-11 and L-09 structural instead of hoped-for.
"""

from pydantic import BaseModel, Field

from claimtrace_agent.agents.env import AgentEnv, tier_for
from claimtrace_agent.config import Settings
from claimtrace_agent.evidence.ledger import EvidenceLedger, ResearchScratch
from claimtrace_agent.models.common import AgentName, Degradation, ErrorFlag, SearchPurpose
from claimtrace_agent.models.domain import Claim, EvidenceBundle, ResearchRequest
from claimtrace_agent.prompts import researcher as prompt
from claimtrace_agent.prompts.versions import PROMPT_VERSION
from claimtrace_agent.runtime.agent import AgentContext, AgentFailure, AgentResult, AgentSpec
from claimtrace_agent.runtime.loop import run_agent
from claimtrace_agent.runtime.tool import Tool, ToolContext, ToolOutput, ToolValidationError

RESEARCHER_MAX_TOOL_CALLS = 10
WEB_SEARCH = "web_search"  # DESIGN §8.2 shared tool names (injected via AgentEnv.tools)
FETCH_PAGE = "fetch_page"
CREDIBILITY = "lookup_source_credibility"
MAX_BUNDLE_SOURCES = 12  # EvidenceBundle.sources max_length


class SubmitEvidenceArgs(BaseModel):  # DESIGN §8.2
    selected_source_ids: list[str] = Field(
        max_length=12, description="Ledger IDs (e.g. S3) worth assessing; no duplicates."
    )
    counter_evidence_found: bool = Field(
        description="True only if a selected source contradicts or seriously qualifies the claim."
    )
    coverage_notes: str = Field(
        max_length=500, description="What was searched and what is still missing. No URLs."
    )


# DESIGN §8.2 — counter_evidence_found for partial bundles: any source first found by a counter query
def _counter_registered(ledger: EvidenceLedger) -> bool:
    return bool(ledger.ids_first_found_by(SearchPurpose.COUNTER))


# DESIGN §8.2 / §10.5 F7 — every query failed on every backend and nothing was registered
def is_source_error(ledger: EvidenceLedger) -> bool:
    queries = ledger.queries
    return not ledger.sources and bool(queries) and all(q.backend is None for q in queries)


# DESIGN §8.2 — submit_evidence validation (a)-(d); relaxed into warnings on the final turn
def _requirement_problems(args: SubmitEvidenceArgs, scratch: ResearchScratch) -> list[str]:
    ledger, claim, round_ = scratch.ledger, scratch.claim, scratch.round
    problems: list[str] = []
    if not ledger.has_effective_purpose(SearchPurpose.COUNTER, max_round=round_):  # AUDIT-AGT-F-15
        problems.append(
            "missing counter-evidence search: run web_search with purpose=counter looking for "
            "evidence that could prove the claim wrong or show expert disagreement."
        )
    if (claim.context_cues or claim.implied_conclusion) and not ledger.has_effective_purpose(
        SearchPurpose.CONTEXT, max_round=round_
    ):
        why = (
            f"context cues detected ({', '.join(claim.context_cues)})"
            if claim.context_cues
            else "the claim has an implied conclusion"
        )
        problems.append(
            f"missing context search: {why}; run web_search with purpose=context for the "
            "denominator, base rate, comparison group or longer time window."
        )
    needed = min(2, len(ledger.sources))
    if len(args.selected_source_ids) < needed:
        problems.append(f"select at least {needed} sources (selected {len(args.selected_source_ids)}).")
    if round_ >= 2:
        new_ids = ledger.ids_registered_in_round(round_)
        if new_ids and not new_ids.intersection(args.selected_source_ids):
            problems.append(
                "round 2: select at least one source found in this round that addresses the judge's "
                f"request (new this round: {', '.join(sorted(new_ids, key=_id_num))})."
            )
    return problems


def _id_num(source_id: str) -> int:
    return int(source_id[1:]) if source_id[1:].isdigit() else 0


# DESIGN §8.2 — terminal tool; ctx.scratch is the claim's ResearchScratch
def make_submit_evidence_tool() -> Tool[SubmitEvidenceArgs]:
    async def handler(args: SubmitEvidenceArgs, ctx: ToolContext) -> ToolOutput:
        scratch: ResearchScratch = ctx.scratch
        ledger = scratch.ledger
        unknown = [sid for sid in args.selected_source_ids if ledger.get(sid) is None]
        if unknown:
            raise ToolValidationError(
                f"unknown source id(s): {', '.join(unknown)}. Select only IDs listed in the ledger "
                "or returned by web_search."
            )
        dupes = sorted({sid for sid in args.selected_source_ids if args.selected_source_ids.count(sid) > 1})
        if dupes:
            raise ToolValidationError(f"duplicate source id(s): {', '.join(dupes)}. List each ID once.")
        problems = _requirement_problems(args, scratch)
        if problems and not ctx.final_turn:
            raise ToolValidationError(
                "Not ready to submit. Complete these steps first, then call submit_evidence again:\n"
                + "\n".join(f"- {p}" for p in problems)
            )
        bundle = ledger.to_bundle(
            args.selected_source_ids,
            counter_evidence_found=args.counter_evidence_found,
            coverage_notes=args.coverage_notes,
            research_rounds=scratch.round,
            degradations=list(scratch.degradations),  # amendment WP2-1
        )
        return ToolOutput(
            content=f"accepted {len(bundle.sources)} source(s)",
            payload=bundle,
            summary=f"{len(bundle.sources)} sources selected"
            + (" (counter-evidence found)" if args.counter_evidence_found else ""),
            warnings=[f"final turn: {p}" for p in problems],
        )

    return Tool(
        name="submit_evidence",
        description=(
            "Finish research: submit the ledger IDs of the sources worth assessing (4-8, both sides), "
            "whether credible counter-evidence was found, and short coverage notes."
        ),
        args_model=SubmitEvidenceArgs,
        handler=handler,
        terminal=True,
    )


# DESIGN §8.2 — tier fast, RESEARCHER_MAX_TURNS, RESEARCH_TIMEOUT_S, 10 tool calls
def build_researcher_spec(env: AgentEnv) -> AgentSpec[EvidenceBundle]:
    settings = env.settings
    return AgentSpec(
        name=AgentName.RESEARCHER,
        system_prompt=prompt.SYSTEM_PROMPT,
        tools=(
            env.tool(WEB_SEARCH),
            env.tool(FETCH_PAGE),
            env.tool(CREDIBILITY),
            make_submit_evidence_tool(),
        ),
        tier=tier_for(AgentName.RESEARCHER, settings),
        max_turns=settings.researcher_max_turns,
        timeout_s=settings.research_timeout_s,
        max_output_tokens=4096,
        max_tool_calls=RESEARCHER_MAX_TOOL_CALLS,
        final_tool="submit_evidence",
        temperature=0.2,
        prompt_version=PROMPT_VERSION,
    )


# DESIGN §8.2 — partial bundle from the ledger (L-18): all sources in ledger order, capped at
# MAX_SOURCES_ASSESSED keeping the most credible; SOURCE_ERROR when nothing could be searched.
def partial_bundle(scratch: ResearchScratch, settings: Settings) -> EvidenceBundle:
    ledger = scratch.ledger
    cap = max(0, min(settings.max_sources_assessed, MAX_BUNDLE_SOURCES))
    order = {s.source_id: i for i, s in enumerate(ledger.sources)}
    best = sorted(ledger.sources, key=lambda s: (-s.credibility_score, order[s.source_id]))[:cap]
    keep = {s.source_id for s in best}
    selected = [s.source_id for s in ledger.sources if s.source_id in keep]
    return ledger.to_bundle(
        selected,
        counter_evidence_found=_counter_registered(ledger),
        coverage_notes="Researcher did not finish; sources gathered so far are used.",
        research_rounds=scratch.round,
        degradations=[*scratch.degradations, Degradation.RESEARCH_DEFAULTED],
        error_flag=ErrorFlag.SOURCE_ERROR if is_source_error(ledger) else None,
    )


# DESIGN §8.2 — never raises (except CancelledError)
async def run_researcher(
    env: AgentEnv,
    claim: Claim,
    scratch: ResearchScratch,
    *,
    round: int = 1,
    request: ResearchRequest | None = None,
) -> AgentResult[EvidenceBundle]:
    scratch.round = round
    settings = env.settings
    spec = build_researcher_spec(env)
    ctx = env.context(agent=AgentName.RESEARCHER, claim_id=claim.id, scratch=scratch, round=round)
    task = prompt.render_task(
        claim,
        queries=scratch.ledger.queries,
        sources=scratch.ledger.sources,
        round=round,
        request=request,
        max_searches=scratch.max_searches,
        max_fetches=scratch.max_fetches,
    )

    def on_failure(failure: AgentFailure, fctx: AgentContext) -> EvidenceBundle:
        return partial_bundle(fctx.scratch, settings)

    return await run_agent(spec, task=task, ctx=ctx, on_failure=on_failure)
