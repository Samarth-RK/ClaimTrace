"""WP2 — EvidenceLedger (DESIGN §11.2; UT-LED-01..03)."""

import json
from datetime import UTC, datetime

import pytest

from claimtrace_agent.evidence.ledger import EvidenceLedger
from claimtrace_agent.models.common import Degradation, FetchStatus, SearchBackendName, SearchPurpose
from claimtrace_agent.models.domain import QueryRecord, SearchHit

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 11, 10, 0, tzinfo=UTC)


def hit(url: str, domain: str, n: int = 1) -> SearchHit:
    return SearchHit(
        url=url,
        title="title",
        snippet="a snippet that is long enough",
        domain=domain,
        position=n,
        backend=SearchBackendName.SERPER,
    )


def record(query: str, purpose: SearchPurpose = SearchPurpose.DIRECT, round: int = 1) -> QueryRecord:
    return QueryRecord(
        query=query,
        purpose=purpose,
        backend=SearchBackendName.SERPER,
        result_count=0,
        issued_by="seed",
        round=round,
    )


def test_ut_led_01_register_dedup_ids_found_by_and_cap() -> None:
    ledger = EvidenceLedger("c1", max_sources=3)
    r1 = record("q1")
    out = ledger.register_hits(
        [
            hit("https://www.cdc.gov/a?utm_source=x", "cdc.gov"),
            hit("https://pubmed.ncbi.nlm.nih.gov/1/", "pubmed.ncbi.nlm.nih.gov"),
            hit("https://www.cdc.gov/a", "cdc.gov"),  # same canonical URL within one query
        ],
        r1,
        retrieved_at=NOW,
    )
    assert [s.source_id for s in out] == ["S1", "S2"]
    assert r1.new_source_ids == ["S1", "S2"]
    s1 = ledger.get("S1")
    assert s1 is not None and (s1.credibility_score, s1.credibility_tier) == (9.5, "tier1_official")
    assert ledger.get("S2").credibility_score == 9.0  # type: ignore[union-attr] — subdomain entry (L-31)
    assert s1.first_purpose == SearchPurpose.DIRECT and s1.found_by == ["q1"]

    r2 = record("q2", SearchPurpose.COUNTER)
    out2 = ledger.register_hits(
        [
            hit("https://blog.example.net/x", "blog.example.net", 1),
            hit("https://WWW.CDC.GOV/a/", "cdc.gov", 2),
            hit("https://overflow.example.org/", "overflow.example.org", 3),  # beyond max_sources
        ],
        r2,
        retrieved_at=NOW,
    )
    assert [s.source_id for s in out2] == ["S3", "S1"]  # hit order, pre-existing included
    assert r2.new_source_ids == ["S3"]
    assert ledger.get("S1").found_by == ["q1", "q2"]  # type: ignore[union-attr]
    assert ledger.get("S3").domain_unknown is True  # type: ignore[union-attr]
    assert len(ledger.sources) == 3 and [q.query for q in ledger.queries] == ["q1", "q2"]


def test_ut_led_01_found_by_capped_at_five() -> None:
    ledger = EvidenceLedger("c1")
    for i in range(8):
        ledger.register_hits(
            [hit("https://a.example.org/", "a.example.org")], record(f"q{i}"), retrieved_at=NOW
        )
    assert ledger.get("S1").found_by == ["q0", "q1", "q2", "q3", "q4"]  # type: ignore[union-attr]


def test_ut_led_02_purpose_rounds_fetch_and_bundle() -> None:
    ledger = EvidenceLedger("c1")
    ledger.register_hits([hit("https://a.example.org/", "a.example.org")], record("q1"), retrieved_at=NOW)
    ledger.register_hits(
        [hit("https://b.example.org/", "b.example.org")],
        record("q2", SearchPurpose.COUNTER),
        retrieved_at=NOW,
    )
    failed = QueryRecord(
        query="q3",
        purpose=SearchPurpose.CONTEXT,
        backend=None,
        result_count=0,
        issued_by="researcher",
        round=2,
    )
    ledger.register_hits([], failed, retrieved_at=NOW)
    ledger.register_hits(
        [hit("https://c.example.org/", "c.example.org"), hit("https://a.example.org/", "a.example.org")],
        record("q4", SearchPurpose.FOLLOWUP, round=2),
        retrieved_at=NOW,
    )
    assert ledger.has_purpose(SearchPurpose.COUNTER)
    assert ledger.has_purpose(SearchPurpose.CONTEXT)
    assert not ledger.has_purpose(SearchPurpose.CONTEXT, max_round=1)
    assert not ledger.has_purpose(SearchPurpose.ADJUDICATION)
    assert ledger.ids_registered_in_round(1) == {"S1", "S2"}
    assert ledger.ids_registered_in_round(2) == {"S3"}
    assert ledger.ids_first_found_by(SearchPurpose.COUNTER) == {"S2"}

    updated = ledger.update_fetch("S2", FetchStatus.OK, "w" * 5000)
    assert updated.fetch_status == FetchStatus.OK and len(updated.page_window or "") == 4000
    assert ledger.update_fetch("S3", FetchStatus.FAILED, None).page_window is None
    with pytest.raises(KeyError):
        ledger.update_fetch("S99", FetchStatus.OK, "x")

    bundle = ledger.to_bundle(
        ["S3", "S1"],
        counter_evidence_found=True,
        coverage_notes="n" * 700,
        research_rounds=2,
        degradations=[Degradation.FETCH_PARTIAL, Degradation.FETCH_PARTIAL],
    )
    assert [s.source_id for s in bundle.sources] == ["S1", "S3"]  # ledger order
    assert len(bundle.queries) == 4 and bundle.research_rounds == 2
    assert bundle.degradations == [Degradation.FETCH_PARTIAL] and len(bundle.coverage_notes) == 500
    bundle.sources[0].title = "mutated"
    assert ledger.get("S1").title == "title"  # type: ignore[union-attr] — copies
    with pytest.raises(KeyError):
        ledger.to_bundle(["S42"], counter_evidence_found=False, coverage_notes="", research_rounds=1)


def test_ut_led_02_bundle_caps_at_twelve() -> None:
    ledger = EvidenceLedger("c1")
    hits = [hit(f"https://s{i}.example.org/", f"s{i}.example.org", i + 1) for i in range(15)]
    ledger.register_hits(hits, record("q"), retrieved_at=NOW)
    bundle = ledger.to_bundle(
        [s.source_id for s in ledger.sources],
        counter_evidence_found=False,
        coverage_notes="",
        research_rounds=1,
    )
    assert len(bundle.sources) == 12


def test_ut_led_03_dump_load_round_trip() -> None:
    ledger = EvidenceLedger("c2", max_sources=10)
    ledger.register_hits([hit("https://a.example.org/", "a.example.org")], record("q1"), retrieved_at=NOW)
    ledger.register_hits(
        [hit("https://b.example.org/", "b.example.org")], record("q2", round=2), retrieved_at=NOW
    )
    ledger.update_fetch("S1", FetchStatus.OK, "window text")
    data = json.loads(json.dumps(ledger.dump()))
    loaded = EvidenceLedger.load(data)
    assert loaded.dump() == ledger.dump()
    assert loaded.ids_registered_in_round(2) == {"S2"}
    # dedup state survives: re-registering a known URL creates no new id
    loaded.register_hits([hit("https://a.example.org", "a.example.org")], record("q3"), retrieved_at=NOW)
    assert len(loaded.sources) == 2
    loaded.register_hits([hit("https://c.example.org/", "c.example.org")], record("q4"), retrieved_at=NOW)
    assert loaded.sources[-1].source_id == "S3"
