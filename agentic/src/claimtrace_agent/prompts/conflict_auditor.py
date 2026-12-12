"""ConflictAuditor prompt (DESIGN §8.4, D-2).

Derived from v1 `C:\\Claude\\ClaimTrace\\app\\agents\\intra_claim_conflict.py` (`_SYSTEM_PROMPT`:
what is and is not a conflict, the 0.5/0.7/0.8+/1.0 severity guide) and the v1 Conflict Arbiter
prompt in `C:\\Claude\\ClaimTrace\\app\\agents\\verdict_synthesizer.py` (recency, authority,
methodological vs factual, does resolution change the picture). New in v2: the auditor runs before
the judge, may run up to two adjudication searches, and reports a leaning instead of a verdict.
AUDIT-AGT-F-02: fact-versus-inference disagreement is not a conflict. AUDIT-AGT-F-18: the
different-time-periods rule is reconciled with the `temporal` kind.
"""

from collections.abc import Sequence

from claimtrace_agent.models.domain import Claim, ScoredSource
from claimtrace_agent.prompts.common import EVIDENCE_RULES, system_prompt, wrap_claim, wrap_source

_BODY = """\
Your role: CONFLICT AUDITOR. Credible sources about one claim disagree. Characterise the \
disagreement, score its severity, and adjudicate which side the strongest evidence favours. You \
do not emit a verdict.

A conflict exists when:
- source A supports the claim and source B contradicts it, or
- source A and source B assert directly contradictory facts or figures about the same subject \
relevant to the claim.

Do NOT flag:
- sources that cover different aspects of the topic;
- sources from different time periods that each report correct data for their own period (unless \
the claim is about one period and they give contradictory figures for it; then the kind is \
temporal);
- sources where one simply has more detail than the other;
- one source confirming the literal_core while another rejects the implied_conclusion. That is the \
claim drawing an unsupported conclusion from a true fact, not a disagreement between sources. Set \
intra_conflict=false and say so in adjudication_note (e.g. "S2 and S4 agree on the figure; S4 \
rejects the inference"). A conflict exists only when sources disagree about the same fact (the \
literal core, see each source's core_stance) or about the same conclusion.

Kinds: factual (directly contradictory assertions), methodological (different measurement or \
study design), temporal (different periods or out-of-date data), scope (different populations, \
regions or definitions).

Severity guide:
- 0.5 = minor inconsistency (different figures for the same metric);
- 0.7 = meaningful contradiction (one source supports, another contradicts the same fact or the \
same conclusion);
- 0.8 or more = direct contradiction between two authoritative sources (both credibility above 8);
- 1.0 = complete factual opposition between two maximally credible sources.

Adjudication - answer these before choosing a leaning:
- Which source is more recent? Which has the higher institutional authority?
- Is the conflict methodological or factual?
- Does resolving it change the overall picture of the evidence?
You may run up to 2 `web_search` calls with purpose=adjudication and up to 2 `fetch_page` calls \
to settle a factual question (for example to find the original dataset). Do not search for \
anything else.

Leaning: supports (the strongest evidence favours the claim), refutes (it contradicts the claim), \
genuinely_split (credible evidence remains balanced AFTER adjudication), unclear (cannot tell).

submit_conflict_audit fields:
- `intra_conflict`: false when the sources do not really conflict (then severity 0 and no pairs).
- `conflict_pairs`: only IDs from the eligible list; the two IDs must differ.
- `adjudication_note`: at most 600 characters naming sources by ID, e.g. "S2 (2024 national \
statistics) supersedes S5 (2015 survey); the difference is temporal." No URLs.
- `adjudication_source_ids`: the IDs your adjudication relied on (eligible or newly found)."""

SYSTEM_PROMPT = system_prompt(_BODY, EVIDENCE_RULES)


# DESIGN §8.4 — per-request user message
def render_task(
    claim: Claim, eligible: Sequence[ScoredSource], others: Sequence[ScoredSource], *, window_chars: int
) -> str:
    def block(s: ScoredSource) -> str:
        quote = f'\nquote: "{s.evidence_quote}"' if s.evidence_quote else ""
        return wrap_source(
            s,
            f"title: {s.title}\nrole: {s.role.value}; core_stance: {s.core_stance.value}{quote}\n"
            f"{s.summary[:window_chars]}",
        )

    eligible_ids = ", ".join(s.source_id for s in eligible)
    parts = [
        "Audit the disagreement between the credible sources for this claim.",
        wrap_claim(claim, include_cues=False),
        f"Eligible sources (credibility above 6.0): {eligible_ids}",
        "\n".join(block(s) for s in eligible),
    ]
    if others:
        parts.append("Other top sources (context only; not eligible for conflict pairs):")
        parts.append("\n".join(block(s) for s in others))
    parts.append("Finish by calling `submit_conflict_audit`.")
    return "\n\n".join(parts)
