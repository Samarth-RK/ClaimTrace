"""`lookup_source_credibility` tool (DESIGN §8.2, D-4): read-only, deterministic credibility.
The model can query credibility but never override it (L-32)."""

import json

from pydantic import BaseModel, Field

from claimtrace_agent.deterministic.domains import (
    CREDIBILITY_EXCLUDE_BELOW,
    get_domain_credibility,
    normalize_host,
)
from claimtrace_agent.runtime.tool import Tool, ToolContext, ToolOutput

CREDIBILITY_TOOL_NAME = "lookup_source_credibility"


class CredibilityArgs(BaseModel):  # DESIGN §8.2
    domains: list[str] = Field(
        min_length=1,
        max_length=10,
        description="Domains or URLs to look up, e.g. ['cdc.gov', 'example-blog.net'].",
    )


# DESIGN §8.2 — [{"domain","score","tier","unknown","excluded_below_3"}]; summary "3 domains".
async def _lookup(args: CredibilityArgs, ctx: ToolContext) -> ToolOutput:
    rows = []
    for raw in args.domains:
        host = normalize_host(raw)
        cred = get_domain_credibility(host)
        rows.append(
            {
                "domain": host,
                "score": cred.score,
                "tier": cred.tier,
                "unknown": cred.domain_unknown,
                "excluded_below_3": cred.score < CREDIBILITY_EXCLUDE_BELOW,
            }
        )
    n = len(rows)
    return ToolOutput(
        content=json.dumps(rows, ensure_ascii=False),
        summary=f"{n} domain{'s' if n != 1 else ''}",
    )


# DESIGN §8.2 — deterministic=True
def make_credibility_tool() -> Tool[CredibilityArgs]:
    return Tool(
        name=CREDIBILITY_TOOL_NAME,
        description=(
            "Look up the pre-computed credibility score (0-10), tier label and unknown flag for up to "
            "10 domains. Scores are deterministic and cannot be changed; domains scoring below 3 are "
            "excluded from assessment automatically."
        ),
        args_model=CredibilityArgs,
        handler=_lookup,
        deterministic=True,
        timeout_s=5.0,
    )
