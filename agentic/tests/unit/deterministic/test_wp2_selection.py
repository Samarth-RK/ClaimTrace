"""WP2 — selection (DESIGN §12.6; UT-SEL-01..03)."""

from datetime import UTC, datetime

import pytest

from claimtrace_agent.deterministic.selection import filter_and_cap, select_top
from claimtrace_agent.models.common import SearchPurpose, Stance
from claimtrace_agent.models.domain import ScoredSource, SourceRecord

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 11, 10, 0, tzinfo=UTC)
S, C, N = Stance.SUPPORTING, Stance.CONTRADICTING, Stance.NEUTRAL


def rec(sid: str, cred: float) -> SourceRecord:
    return SourceRecord(
        source_id=sid,
        url=f"https://{sid.lower()}.example.org/",
        canonical_url=f"https://{sid.lower()}.example.org/",
        title="t",
        domain=f"{sid.lower()}.example.org",
        snippet="snippet",
        retrieved_at=NOW,
        credibility_score=cred,
        credibility_tier="x",
        domain_unknown=False,
        first_purpose=SearchPurpose.DIRECT,
    )


def scored(sid: str, comp: float, role: Stance = S, rel: float = 7.0, cred: float = 7.0) -> ScoredSource:
    return ScoredSource(
        source_id=sid,
        url=f"https://{sid.lower()}.example.org/",
        title="t",
        snippet="s",
        domain="example.org",
        published_at=None,
        retrieved_at=NOW,
        credibility_score=cred,
        relevance_score=rel,
        recency_score=6.0,
        composite_score=comp,
        role=role,
        core_stance=role,
        recency_estimated=True,
        summary="s",
        domain_unknown=False,
        credibility_tier="x",
    )


def ids(items: list[ScoredSource] | list[SourceRecord]) -> list[str]:
    return [i.source_id for i in items]


def test_ut_sel_01_filter_and_cap() -> None:
    sources = [
        rec("S1", 6.0),
        rec("S2", 1.5),
        rec("S3", 9.0),
        rec("S4", 3.0),
        rec("S5", 2.99),
        rec("S6", 6.0),
    ]
    kept, dropped = filter_and_cap(sources, max_assessed=8)
    assert (ids(kept), dropped) == (["S1", "S3", "S4", "S6"], 2)
    kept, dropped = filter_and_cap(sources, max_assessed=2)
    assert (ids(kept), dropped) == (["S1", "S3"], 2)  # S1 beats S6 on ledger order (tie at 6.0)
    kept, dropped = filter_and_cap(sources, max_assessed=3)
    assert ids(kept) == ["S1", "S3", "S6"]  # output in ledger order
    assert filter_and_cap([], max_assessed=8) == ([], 0)


def test_ut_sel_02_relevance_floor() -> None:
    pool = [
        scored("S1", 9.0, rel=1.0),
        scored("S2", 8.0, rel=2.0),
        scored("S3", 7.0, rel=5.0),
        scored("S4", 6.0),
    ]
    assert ids(select_top(pool)) == ["S2", "S3", "S4"]
    # floor would leave < 2 → keep everything
    few = [scored("S1", 9.0, rel=1.0), scored("S2", 8.0, rel=1.5), scored("S3", 7.0, rel=6.0)]
    assert ids(select_top(few)) == ["S1", "S2", "S3"]
    assert select_top([]) == []


def test_ut_sel_02_top_k_by_composite() -> None:
    pool = [scored(f"S{i}", float(i)) for i in range(1, 9)]
    assert ids(select_top(pool)) == ["S8", "S7", "S6", "S5", "S4"]
    assert ids(select_top(pool, k=2)) == ["S8", "S7"]


def test_ut_sel_03_opposing_slot_contradicting() -> None:
    pool = [scored(f"S{i}", 10.0 - i, S) for i in range(1, 7)] + [
        scored("S7", 2.0, C),
        scored("S8", 2.5, C),
    ]
    top = select_top(pool)
    assert ids(top) == ["S1", "S2", "S3", "S4", "S8"]  # S5 (lowest of top-5) swapped for best C
    # no swap when dissent already present or absent everywhere
    with_dissent = [*pool[:4], scored("S9", 5.5, C), *pool[4:6], scored("S10", 1.0, C)]
    assert ids(select_top(with_dissent)) == ["S1", "S2", "S3", "S4", "S9"]
    all_support = [scored(f"S{i}", 10.0 - i, S) for i in range(1, 8)]
    assert ids(select_top(all_support)) == ["S1", "S2", "S3", "S4", "S5"]


def test_ut_sel_03_opposing_slot_supporting_mirror() -> None:
    pool = [scored(f"S{i}", 10.0 - i, C) for i in range(1, 7)] + [scored("S7", 1.0, S)]
    assert ids(select_top(pool)) == ["S1", "S2", "S3", "S4", "S7"]


def test_ut_sel_03_both_sides_reserved_from_neutral_top() -> None:
    pool = [scored(f"S{i}", 10.0 - i, N) for i in range(1, 6)] + [scored("S6", 3.0, C), scored("S7", 2.0, S)]
    top = select_top(pool)
    assert set(ids(top)) == {"S1", "S2", "S3", "S6", "S7"}
    assert ids(top) == ["S1", "S2", "S3", "S6", "S7"]  # composite order
