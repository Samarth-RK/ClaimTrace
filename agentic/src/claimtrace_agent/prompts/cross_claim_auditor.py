"""CrossClaimAuditor prompt (DESIGN §8.5).

Derived from v1 `C:\\Claude\\ClaimTrace\\app\\agents\\cross_reference.py` (`_SYSTEM_PROMPT`: what
is and is not a cross-claim conflict, "a source in several claims cannot conflict with itself",
the 0.5/0.7/0.9+ severity guide). New in v2: qualified source IDs ("c1:S3") instead of URLs.
"""

from collections.abc import Sequence

from claimtrace_agent.models.domain import Claim, ScoredSource
from claimtrace_agent.prompts.common import EVIDENCE_RULES, neutralise, system_prompt, wrap_source

_BODY = """\
Your role: CROSS-CLAIM AUDITOR. You receive several claims from the same text, each with its own \
evidence sources. Find pairs of sources, one from one claim's evidence and one from a DIFFERENT \
claim's evidence, that make directly contradictory factual assertions about the same specific \
fact, figure or event.

Sources are identified by qualified IDs "<claim id>:<source id>", e.g. "c1:S3". Use them exactly \
as listed; an ID that is not listed does not exist.

Do NOT flag:
- sources that cover different topics or aspects;
- sources from different time periods (unless they contradict each other for the same period);
- sources that differ only in level of detail;
- a source that appears in several claims' evidence (the same page cannot conflict with itself);
- two sources from the same claim (that is a different stage's job).

Severity guide:
- 0.5 = minor factual difference that could be reconciled;
- 0.7 = meaningful contradiction between sources supporting different claims;
- 0.9 or more = direct, irreconcilable factual opposition between authoritative sources.

Call `submit_cross_conflicts` with the pairs you found. An empty list is a normal, common answer: \
do not invent conflicts."""

SYSTEM_PROMPT = system_prompt(_BODY, EVIDENCE_RULES)


# DESIGN §8.5 — per-request user message
def render_task(items: Sequence[tuple[Claim, Sequence[ScoredSource]]], *, summary_chars: int = 400) -> str:
    parts = ["Find cross-claim source conflicts."]
    for claim, sources in items:
        lines = [f'<claim id="{claim.id}">\n{neutralise(claim.text)}\n</claim>']
        for s in sources:
            qualified = f"{claim.id}:{s.source_id}"
            lines.append(
                wrap_source(s, f"title: {s.title}\n{s.summary[:summary_chars]}", extra=f'qid="{qualified}"')
            )
        parts.append("\n".join(lines))
    parts.append("Finish by calling `submit_cross_conflicts`.")
    return "\n\n".join(parts)
