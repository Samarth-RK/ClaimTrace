"""ClaimExtractor agent (DESIGN §8.1): spec + `submit_claims` tool + run_extractor().

Verbatim-span guard ported from v1 `C:\\Claude\\ClaimTrace\\app\\agents\\claim_extraction.py`
(`_normalise_for_span` + `str.find`), now via `find_normalized` (§12.7) and returned to the model
as a correctable tool error instead of a silent drop (L-21).
"""

from dataclasses import dataclass, field

from pydantic import BaseModel, Field

from claimtrace_agent.agents.env import AgentEnv, run_summary, tier_for
from claimtrace_agent.deterministic.text import find_normalized, normalize_for_match
from claimtrace_agent.models.common import AgentName, Checkability, ClaimType
from claimtrace_agent.models.domain import Claim
from claimtrace_agent.models.trace import AgentRunSummary
from claimtrace_agent.prompts import extractor as prompt
from claimtrace_agent.prompts.versions import PROMPT_VERSION
from claimtrace_agent.runtime.agent import AgentContext, AgentFailure, AgentResult, AgentSpec
from claimtrace_agent.runtime.loop import run_agent
from claimtrace_agent.runtime.tool import Tool, ToolContext, ToolOutput, ToolValidationError

MIN_CLAIM_WORDS = 5
SPAN_ECHO_CHARS = 120


class ExtractedClaimArgs(BaseModel):  # DESIGN §8.1
    text: str = Field(min_length=10, max_length=500, description="Standalone, decontextualised claim.")
    type: ClaimType
    verbatim_span: str = Field(
        min_length=3, max_length=300, description="5-15 words copied exactly from the user text."
    )
    literal_core: str = Field(
        min_length=5, max_length=500, description="The checkable fact without any implied conclusion."
    )
    implied_conclusion: str | None = Field(
        max_length=300, description="The conclusion drawn beyond the literal fact, or null."
    )
    checkability_hint: Checkability


class SubmitClaimsArgs(BaseModel):  # DESIGN §8.1
    claims: list[ExtractedClaimArgs] = Field(max_length=6, description="[] only if nothing is checkable.")


@dataclass
class _ExtractionPayload:
    claims: list[ExtractedClaimArgs]
    dropped: int


@dataclass
class ExtractionOutcome:  # DESIGN §8.1
    claims: list[Claim]
    dropped: int
    failure: AgentFailure | None
    result_meta: AgentRunSummary
    consistency_warnings: list[str] = field(default_factory=list)


# DESIGN §8.1 — per-item validation; returns the reasons an item is invalid (empty = valid)
def _item_problems(index: int, item: ExtractedClaimArgs, cleaned_text: str, seen: set[str]) -> list[str]:
    problems: list[str] = []
    span = item.verbatim_span
    if not find_normalized(cleaned_text, span):
        echo = span[:SPAN_ECHO_CHARS]
        problems.append(
            f"claims[{index}].verbatim_span not found verbatim in the text: '{echo}'. "
            "Copy 5-15 consecutive words exactly as they appear in <user_text>."
        )
    if len(item.text.split()) < MIN_CLAIM_WORDS:
        problems.append(
            f"claims[{index}].text has fewer than {MIN_CLAIM_WORDS} words; write a full sentence."
        )
    key = normalize_for_match(item.text)
    if key in seen:
        problems.append(f"claims[{index}] duplicates an earlier claim; remove it or merge them.")
    seen.add(key)
    return problems


# DESIGN §8.1 — build the terminal tool for one request (closes over the cleaned text)
def make_submit_claims_tool(cleaned_text: str, max_claims: int) -> Tool[SubmitClaimsArgs]:
    async def handler(args: SubmitClaimsArgs, ctx: ToolContext) -> ToolOutput:
        seen: set[str] = set()
        valid: list[ExtractedClaimArgs] = []
        all_problems: list[str] = []
        dropped_idx: list[int] = []
        for i, item in enumerate(args.claims):
            problems = _item_problems(i, item, cleaned_text, seen)
            if problems:
                all_problems.extend(problems)
                dropped_idx.append(i)
            else:
                valid.append(item)
        dropped = len(dropped_idx)
        if all_problems and not ctx.final_turn:
            raise ToolValidationError(
                "Some claims were rejected. Fix every problem below and call submit_claims again "
                "with the COMPLETE list:\n" + "\n".join(f"- {p}" for p in all_problems)
            )
        warnings = [f"final turn: dropped invalid claims[{i}]" for i in dropped_idx]
        kept = valid[:max_claims]
        return ToolOutput(
            content=f"accepted {len(kept)} claim(s)" + (f"; dropped {dropped}" if dropped else ""),
            payload=_ExtractionPayload(claims=kept, dropped=dropped),
            summary=f"{len(kept)} claims" + (f" ({dropped} dropped)" if dropped else ""),
            warnings=warnings,
        )

    return Tool(
        name="submit_claims",
        description=(
            "Submit the complete list of extracted claims (at most the requested number). "
            "Every verbatim_span must be copied exactly from the user text. An empty list means "
            "the text contains no checkable factual claim."
        ),
        args_model=SubmitClaimsArgs,
        handler=handler,
        terminal=True,
    )


# DESIGN §8.1 — tier smart, 3 turns, EXTRACTOR_TIMEOUT_S, 4096 tokens, no non-terminal tools
def build_extractor_spec(env: AgentEnv, cleaned_text: str, max_claims: int) -> AgentSpec[_ExtractionPayload]:
    return AgentSpec(
        name=AgentName.CLAIM_EXTRACTOR,
        system_prompt=prompt.SYSTEM_PROMPT,
        tools=(make_submit_claims_tool(cleaned_text, max_claims),),
        tier=tier_for(AgentName.CLAIM_EXTRACTOR, env.settings),
        max_turns=3,
        timeout_s=env.settings.extractor_timeout_s,
        max_output_tokens=4096,
        max_tool_calls=0,
        final_tool="submit_claims",
        temperature=0.2,
        prompt_version=PROMPT_VERSION,
    )


# DESIGN §8.1 — failure default: no claims (the orchestrator maps the failure flag, §8.1)
def _on_failure(failure: AgentFailure, ctx: AgentContext) -> _ExtractionPayload:
    return _ExtractionPayload(claims=[], dropped=0)


# DESIGN §8.1 — ids c1..cN in submission order; context_cues are filled by the orchestrator
def to_claims(items: list[ExtractedClaimArgs]) -> list[Claim]:
    claims: list[Claim] = []
    for i, item in enumerate(items[:6]):
        implied = (item.implied_conclusion or "").strip() or None
        claims.append(
            Claim(
                id=f"c{i + 1}",
                text=item.text.strip(),
                type=item.type,
                verbatim_span=item.verbatim_span,
                literal_core=item.literal_core.strip(),
                implied_conclusion=implied,
                checkability_hint=item.checkability_hint,
            )
        )
    return claims


# DESIGN §8.1 — never raises (except CancelledError)
async def run_extractor(env: AgentEnv, cleaned_text: str, *, max_claims: int) -> ExtractionOutcome:
    spec = build_extractor_spec(env, cleaned_text, max_claims)
    ctx = env.context(agent=AgentName.CLAIM_EXTRACTOR, claim_id=None)
    result: AgentResult[_ExtractionPayload] = await run_agent(
        spec, task=prompt.render_task(cleaned_text, max_claims), ctx=ctx, on_failure=_on_failure
    )
    meta = run_summary(AgentName.CLAIM_EXTRACTOR, None, result, model=ctx.provider.model)
    return ExtractionOutcome(
        claims=to_claims(result.output.claims),
        dropped=result.output.dropped,
        failure=result.failure,
        result_meta=meta,
        consistency_warnings=list(result.consistency_warnings),
    )
