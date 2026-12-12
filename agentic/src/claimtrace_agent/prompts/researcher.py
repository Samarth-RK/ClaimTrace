"""Researcher prompt (DESIGN §8.2).

Derived from v1 `C:\\Claude\\ClaimTrace\\app\\agents\\evidence_retrieval.py` (`_fallback_queries`
dissent template and the LLM query-generation prompt: authoritative primary sources, queries in
English and short) and from the v1 lessons that DISPUTED is retrieval-bound (L-11) and that the
per-capita / base-rate source must be searched for, not hoped for (L-09). New in v2: mandatory
counter-evidence and context searches, the ledger of source IDs, and round-2 gap filling.
"""

from collections.abc import Sequence

from claimtrace_agent.models.domain import Claim, QueryRecord, ResearchRequest, SourceRecord
from claimtrace_agent.prompts.common import (
    EVIDENCE_RULES,
    bullets,
    neutralise,
    system_prompt,
    wrap_claim,
    wrap_source,
)

LEDGER_SNIPPET_CHARS = 300

_BODY = """\
Your role: RESEARCHER. For one claim, find the evidence a careful professional fact-checker \
would need, then submit the set of sources worth assessing. You do not judge the claim.

Tools:
- `web_search(query, purpose, max_results)`: purpose is one of direct, official, counter, \
context, followup. Every result is added to the ledger with a stable ID (S1, S2, ...).
- `fetch_page(source_id)`: reads the relevant part of a ledger source's page. Use it only when the \
snippet is ambiguous or truncated. It accepts ledger IDs only, never URLs.
- `lookup_source_credibility(domains)`: the system's fixed credibility scores for domains.
- `submit_evidence(selected_source_ids, counter_evidence_found, coverage_notes)`: finish.

Workflow:
1. Read the claim block, the searches already run and the ledger. The seed searches (direct, \
official statistics, counter-evidence) have already run.
2. Work out what is still missing. Prefer authoritative primary sources: statistics agencies, \
peer-reviewed journals, official records, and for numbers the original dataset.
3. If the claim has an implied_conclusion, search for evidence about the CONCLUSION separately \
from the literal fact: a source can confirm the fact and still reject the conclusion.
4. COUNTER-EVIDENCE IS MANDATORY: at least one search must look for evidence that could prove the \
claim wrong or show genuine expert disagreement (purpose=counter). The seed counter query counts \
only if it returned results; run your own sharper one if the seed results were empty, weak or \
off-topic. Repeating an identical search returns the same results and is wasted.
5. CONTEXT SEARCH IS MANDATORY WHEN context_cues ARE LISTED (or an implied_conclusion is set): run \
at least one purpose=context search for what a number or comparison leaves out. Match the cue: \
number/percentage -> the denominator, per-capita rate or base rate; comparative/superlative/ \
ranking -> the comparison group and per-capita ranking; absolute ("zero", "never", "all", "only") \
-> the exceptions and full life-cycle figures; causal -> controlled studies separating cause from \
correlation; trend -> the longer time window.
6. Fetch a page only when its snippet cannot tell what the source says about the claim.
7. Select 4-8 sources that together show the real state of the evidence, balancing both sides. \
Never drop a credible contradicting source to make the evidence look one-sided. Sources with \
credibility below 3 are excluded automatically, so do not select them for balance.

Query style: English, at most 12 words, no quotation marks unless essential, no site: operators, \
no invented facts in the query.

submit_evidence fields:
- `selected_source_ids`: ledger IDs only, no duplicates.
- `counter_evidence_found`: true only if a selected source actually contradicts or seriously \
qualifies the claim.
- `coverage_notes`: one or two sentences on what was searched and what is still missing. No URLs."""

SYSTEM_PROMPT = system_prompt(_BODY, EVIDENCE_RULES)


def _query_line(q: QueryRecord) -> str:
    status = f"{q.result_count} results" if q.backend is not None else "FAILED (search unavailable)"
    return f'[{q.purpose.value}, round {q.round}, by {q.issued_by}] "{neutralise(q.query)}" -> {status}'


def _ledger_entry(record: SourceRecord) -> str:
    snippet = record.snippet[:LEDGER_SNIPPET_CHARS]
    return wrap_source(
        record,
        f"title: {record.title}\nsnippet: {snippet}",
        extra=f'fetch="{record.fetch_status.value}"',
    )


# DESIGN §8.2 — per-request user message
def render_task(
    claim: Claim,
    *,
    queries: Sequence[QueryRecord],
    sources: Sequence[SourceRecord],
    round: int = 1,
    request: ResearchRequest | None = None,
    max_searches: int = 4,
    max_fetches: int = 4,
) -> str:
    parts = [
        f"Research this claim (round {round}).",
        wrap_claim(claim),
        "Searches already run:\n" + bullets((_query_line(q) for q in queries), empty="(none yet)"),
        f"Ledger ({len(sources)} sources):\n"
        + ("\n".join(_ledger_entry(s) for s in sources) if sources else "(empty)"),
        f"Your limits this round: {max_searches} web_search calls and {max_fetches} fetch_page calls.",
    ]
    if round >= 2 and request is not None:
        parts.append(
            "ROUND 2 - the verdict judge asked for more research on one specific gap.\n"
            f"target: {request.target}\n"
            f"missing: {neutralise(request.missing)}\n"
            "suggested queries:\n" + bullets(neutralise(q) for q in request.suggested_queries) + "\n"
            "Add sources that address exactly this gap. Your selection must include at least one "
            "source found in this round, unless the new searches found nothing new."
        )
    if claim.context_cues:
        parts.append(
            "Context cues detected in the claim: "
            + ", ".join(claim.context_cues)
            + ". A purpose=context search is required before you submit."
        )
    parts.append("Finish by calling `submit_evidence`.")
    return "\n\n".join(parts)
