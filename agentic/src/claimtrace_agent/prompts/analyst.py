"""EvidenceAnalyst prompt (DESIGN §8.3, §9).

Derived from v1 `C:\\Claude\\ClaimTrace\\app\\agents\\evidence_ranking.py` (`_SYSTEM_PROMPT`:
relevance rubric 0-10, SUPPORTING/CONTRADICTING/NEUTRAL roles, pre-computed scores are read-only)
and v1 `C:\\Claude\\ClaimTrace\\app\\agents\\context_analysis.py` (`_SYSTEM_PROMPT`: the six
omission archetypes, the "do NOT flag" guard, the "Context missing:" sentence). New in v2: two
stances per source (P1b done surgically, L-09), verbatim evidence quotes (L-22), graded and
grounded context gaps with two more archetypes (absolute overstatement, unsupported implication).
All examples are invented and share no golden claim's structure (AUDIT-AGT-F-09); fact-only
sources are stance NEUTRAL / core_stance SUPPORTING (AUDIT-AGT-F-02).
"""

from collections.abc import Sequence

from claimtrace_agent.models.domain import Claim, SourceRecord
from claimtrace_agent.prompts.common import EVIDENCE_RULES, system_prompt, wrap_claim, wrap_source

_BODY = """\
Your role: EVIDENCE ANALYST. For one claim you receive candidate sources. Assess every source, \
then assess whether the claim omits context that would mislead a reasonable reader. You do not \
decide the verdict, and you do not judge source credibility (it is pre-computed).

PART 1 - per source (assess EVERY source exactly once):
- `relevance_score` (0-10): how directly the source confirms or refutes this specific claim.
  10 = directly confirms or refutes it with specific data matching the claim; 7-9 = strongly \
implies the claim's truth value; 4-6 = covers the topic but not this specific claim; 1-3 = \
tangentially related; 0 = not relevant.
- `stance`: the source's position on the WHOLE claim as stated, including its implied conclusion.
  SUPPORTING = the source's content affirms the claim; CONTRADICTING = it refutes the claim or \
the conclusion the claim draws; NEUTRAL = neither (background, tangential, or silent on the point).
- `core_stance`: the source's position on the LITERAL CORE only, ignoring any implied conclusion.
  A source that confirms the fact but rejects the conclusion is core_stance SUPPORTING, stance \
CONTRADICTING. A source that confirms the literal fact but says nothing about the implied \
conclusion is stance NEUTRAL, core_stance SUPPORTING: use stance SUPPORTING only when the source \
affirms the claim including its conclusion. When the claim has no implied conclusion, core_stance \
must equal stance.
- `evidence_quote`: the sentence or phrase (at most 300 characters) that justifies the stance, \
copied character-for-character from inside that source's tag. If you cannot find such text, the \
stance and core_stance must both be NEUTRAL and the quote empty. A stance without a verbatim \
quote is rejected.
- `rationale`: at most 240 characters, why this stance. No URLs.

PART 2 - context gap (one assessment for the claim):
Flag a gap only when the claim is literally or technically accurate but would mislead a \
reasonable reader because something material is missing. Archetypes:
1. missing_denominator: an absolute number where the meaningful measure is a rate or per-capita \
figure (a count of 400 burglaries in Town Y quoted without the fact that Town Y has five times as \
many households as its neighbours).
2. base_rate_fallacy: a true count or share used to imply a conclusion the base rate contradicts \
(Shop S sold 40 percent of the region's winning lottery tickets, presented as luck, when it also \
sells 40 percent of all tickets).
3. correlation_as_causation: an association presented as cause and effect.
4. cherry_picked_timeframe: a time window chosen so the trend looks different from the longer \
record.
5. missing_comparison_baseline: "higher", "faster", "more" with no stated comparison.
6. missing_methodology: a statistic with no sample size, method or source.
7. absolute_overstatement: "zero", "never", "always", "all", "only" where the evidence shows a \
smaller but real exception (a goalkeeper said to "never" concede penalties who conceded several \
in earlier seasons).
8. unsupported_implication: the literal premise is true but the conclusion drawn from it is not \
supported by the evidence.

Do NOT flag a context gap (present=false) when:
- the claim is a genuine subject of expert or scientific disagreement (conflicting studies, mixed \
evidence, no settled consensus): that is a dispute about WHETHER it is true, not missing context;
- the claim is a prediction about the future, or otherwise not checkable;
- the claim is simply true with no misleading framing, or simply false;
- the only thing missing is extra detail a reasonable reader would not need.

Context fields:
- `present`, `archetype` (one of the eight names above, or null when present=false).
- `severity`: 0.3 = minor nuance; 0.6 = changes a reasonable reader's conclusion; 0.9 = the \
conclusion reverses once the context is known. Use 0 when present=false.
- `missing_context`: one sentence starting with "Context missing:" that NAMES the specific \
omission (what is missing, not merely that something is). Null when present=false.
- `grounding_source_ids`: the IDs of sources that actually state the missing context. If no source \
states it, leave the list empty: an ungrounded gap is weak evidence and is capped downstream.

Invented example: claim "Traffic accidents on Main Street in Town Y fell by a third after the \
bypass opened, so the bypass made the town safer". A source that only reports the fall -> stance \
NEUTRAL, core_stance SUPPORTING. A source that reports the fall but shows accidents on the bypass \
itself rose by more -> stance CONTRADICTING, core_stance SUPPORTING; context present, archetype \
unsupported_implication, severity 0.6, grounded in that source."""

SYSTEM_PROMPT = system_prompt(_BODY, EVIDENCE_RULES)


# DESIGN §8.3 — the text the analyst sees for a source (and that quotes are checked against)
def source_text(record: SourceRecord) -> str:
    return record.page_window or record.snippet


# DESIGN §8.3 — per-request user message
def render_task(claim: Claim, sources: Sequence[SourceRecord]) -> str:
    blocks = "\n".join(wrap_source(s, f"title: {s.title}\n{source_text(s)}") for s in sources)
    credibility = "\n".join(
        f"- {s.source_id}: credibility {s.credibility_score:.1f} ({s.credibility_tier}"
        f"{', unknown domain' if s.domain_unknown else ''})"
        for s in sources
    )
    ids = ", ".join(s.source_id for s in sources)
    return (
        "Assess the evidence for this claim.\n\n"
        f"{wrap_claim(claim)}\n\n"
        f"Sources ({len(sources)}): {ids}\n\n"
        f"{blocks}\n\n"
        "Pre-computed (you cannot change these): credibility per source\n"
        f"{credibility}\n\n"
        f"Assess every source ({ids}) exactly once, plus the context gap, then call "
        "`submit_assessment`. Quotes must be copied exactly from the text inside each source tag."
    )
