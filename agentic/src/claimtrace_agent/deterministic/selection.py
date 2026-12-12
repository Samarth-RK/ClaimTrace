"""Selection (DESIGN §12.6) — v1: C:/Claude/ClaimTrace/app/agents/evidence_ranking.py
(FR-19 credibility filter, MAX_SOURCES_RANKED cap, `_reserve_opposing_slot`). Pure."""

from collections.abc import Sequence

from claimtrace_agent.deterministic.domains import CREDIBILITY_EXCLUDE_BELOW
from claimtrace_agent.deterministic.scoring import scored_sort_key
from claimtrace_agent.models.common import Stance
from claimtrace_agent.models.domain import ScoredSource, SourceRecord

RELEVANCE_FLOOR = 2.0  # DESIGN §12.6 — v1 relevance floor
TOP_K = 5


# DESIGN §12.6 — drop credibility < 3.0 (count returned); keep the top `max_assessed` by
# credibility desc, ties by ledger order; output in ledger order. v1: rank_evidence steps 2/2b.
def filter_and_cap(sources: Sequence[SourceRecord], *, max_assessed: int) -> tuple[list[SourceRecord], int]:
    kept = [s for s in sources if s.credibility_score >= CREDIBILITY_EXCLUDE_BELOW]
    dropped = len(sources) - len(kept)
    if len(kept) > max_assessed:
        order = {id(s): i for i, s in enumerate(kept)}
        best = sorted(kept, key=lambda s: (-s.credibility_score, order[id(s)]))[: max(max_assessed, 0)]
        chosen = {id(s) for s in best}
        kept = [s for s in kept if id(s) in chosen]
    return kept, dropped


def _swap_in(top: list[ScoredSource], rest: list[ScoredSource], role: Stance, protect: set[str]) -> bool:
    # DESIGN §12.6 — v1 `_reserve_opposing_slot`: swap the lowest-composite top entry (not
    # protected) for the best `role` source in the remainder.
    if any(s.role == role for s in top):
        return False
    candidates = [s for s in rest if s.role == role]
    if not candidates:
        return False
    best = min(candidates, key=scored_sort_key)
    victims = [s for s in top if s.source_id not in protect]
    if not victims:
        return False
    victim = max(victims, key=scored_sort_key)  # lowest composite (sort key ascending = best first)
    top.remove(victim)
    rest.remove(best)
    rest.append(victim)
    top.append(best)
    protect.add(best.source_id)
    return True


# DESIGN §12.6 — relevance floor 2.0 (unless that leaves < 2), top-k by composite, then the v1
# opposing-slot reservation (CONTRADICTING first, then the SUPPORTING mirror case, L-11).
def select_top(scored: Sequence[ScoredSource], *, k: int = TOP_K) -> list[ScoredSource]:
    pool = sorted(scored, key=scored_sort_key)
    floored = [s for s in pool if s.relevance_score >= RELEVANCE_FLOOR]
    if len(floored) >= 2:
        pool = floored
    top = pool[:k]
    rest = pool[k:]
    if rest and k > 0:
        protect: set[str] = set()
        _swap_in(top, rest, Stance.CONTRADICTING, protect)
        _swap_in(top, rest, Stance.SUPPORTING, protect)
    top.sort(key=scored_sort_key)
    return top
