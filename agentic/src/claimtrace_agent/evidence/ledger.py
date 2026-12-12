"""Evidence ledger (DESIGN §11.2, D-6): per-claim registry of every source seen, with stable
ids S1, S2, …. Ledger mutation happens only inside tool handlers, seed searches and prefetch;
ids never change."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

from claimtrace_agent.deterministic.domains import get_domain_credibility
from claimtrace_agent.deterministic.urls import canonicalize_url
from claimtrace_agent.models.common import Degradation, ErrorFlag, FetchStatus, SearchPurpose
from claimtrace_agent.models.domain import Claim, EvidenceBundle, QueryRecord, SearchHit, SourceRecord

FOUND_BY_MAX = 5  # DESIGN §7.4 — found_by keeps ≤ 5 query strings
BUNDLE_MAX_SOURCES = 12  # DESIGN §7.4 — EvidenceBundle.sources max_length
PAGE_WINDOW_MAX = 4000  # DESIGN §7.4 — SourceRecord.page_window max_length


@dataclass
class ResearchScratch:  # DESIGN §11.2 — ToolContext.scratch for researcher / conflict auditor
    claim: Claim
    ledger: "EvidenceLedger"
    round: int = 1
    issued_by: Literal["researcher", "conflict_auditor"] = "researcher"
    max_searches: int = 4
    max_fetches: int = 4
    searches_used: int = 0
    fetches_used: int = 0
    # Additive (amendment WP2-1): non-fatal degradations seen by seed searches and tools
    # (search_fallback_used, search_partial, snapshot_miss), deduplicated, in first-seen order.
    degradations: list[Degradation] = field(default_factory=list)
    # §0 AUDIT-AGT-F-15 — web_search results by normalised (query, purpose): a repeat is answered
    # from here without consuming the search budget or a backend call
    search_cache: dict[tuple[str, str], str] = field(default_factory=dict)

    # DESIGN §11.2 / amendment WP2-1
    def add_degradation(self, flag: Degradation) -> None:
        if flag not in self.degradations:
            self.degradations.append(flag)


class EvidenceLedger:  # DESIGN §11.2
    # DESIGN §11.2
    def __init__(self, claim_id: str, *, max_sources: int = 40) -> None:
        self.claim_id = claim_id
        self.max_sources = max_sources
        self._sources: list[SourceRecord] = []
        self._by_id: dict[str, SourceRecord] = {}
        self._by_canonical: dict[str, str] = {}
        self._queries: list[QueryRecord] = []
        self._round_of: dict[str, int] = {}

    # DESIGN §11.2 — dedup by canonical URL (§12.8); new hits get the next id; credibility via
    # get_domain_credibility (§12.1); found_by appended (≤5); sets record.new_source_ids;
    # appends the record; hits beyond max_sources are ignored. Returns the records for all
    # registered hits (new and pre-existing) in hit order.
    def register_hits(
        self, hits: Sequence[SearchHit], record: QueryRecord, *, retrieved_at: datetime
    ) -> list[SourceRecord]:
        out: list[SourceRecord] = []
        new_ids: list[str] = []
        for hit in hits:
            canonical = canonicalize_url(hit.url)
            existing_id = self._by_canonical.get(canonical)
            if existing_id is not None:
                src = self._by_id[existing_id]
                if record.query not in src.found_by and len(src.found_by) < FOUND_BY_MAX:
                    src.found_by.append(record.query)
                if src not in out:
                    out.append(src)
                continue
            if len(self._sources) >= self.max_sources:
                continue
            source_id = f"S{len(self._sources) + 1}"
            cred = get_domain_credibility(hit.domain or hit.url)
            src = SourceRecord(
                source_id=source_id,
                url=hit.url,
                canonical_url=canonical,
                title=hit.title,
                domain=hit.domain,
                snippet=hit.snippet,
                published_at=hit.published_at,
                retrieved_at=retrieved_at,
                credibility_score=cred.score,
                credibility_tier=cred.tier,
                domain_unknown=cred.domain_unknown,
                found_by=[record.query],
                first_purpose=record.purpose,
            )
            self._sources.append(src)
            self._by_id[source_id] = src
            self._by_canonical[canonical] = source_id
            self._round_of[source_id] = record.round
            new_ids.append(source_id)
            out.append(src)
        record.new_source_ids = new_ids
        self._queries.append(record)
        return out

    # DESIGN §11.2
    def get(self, source_id: str) -> SourceRecord | None:
        return self._by_id.get(source_id)

    # DESIGN §11.2 — raises KeyError for an unknown id; window capped at 4000 chars.
    def update_fetch(self, source_id: str, status: FetchStatus, window: str | None) -> SourceRecord:
        src = self._by_id[source_id]
        src.fetch_status = status
        src.page_window = window[:PAGE_WINDOW_MAX] if window is not None else None
        return src

    # DESIGN §11.2 — registration order
    @property
    def sources(self) -> list[SourceRecord]:
        return list(self._sources)

    # DESIGN §11.2
    @property
    def queries(self) -> list[QueryRecord]:
        return list(self._queries)

    # DESIGN §11.2 — any query (succeeded or failed) with this purpose, optionally ≤ max_round.
    def has_purpose(self, purpose: SearchPurpose, *, max_round: int | None = None) -> bool:
        return any(
            q.purpose == purpose and (max_round is None or q.round <= max_round) for q in self._queries
        )

    # §0 AUDIT-AGT-F-15 — the mandatory counter / context check: an agent-issued query with this
    # purpose (whatever it returned), or a seed query with this purpose that returned results.
    # A failed or empty seed query no longer pre-satisfies it.
    def has_effective_purpose(self, purpose: SearchPurpose, *, max_round: int | None = None) -> bool:
        return any(
            q.purpose == purpose
            and (max_round is None or q.round <= max_round)
            and (q.issued_by != "seed" or q.result_count > 0)
            for q in self._queries
        )

    # DESIGN §11.2 — ids first registered by a query of this round.
    def ids_registered_in_round(self, round: int) -> set[str]:
        return {sid for sid, r in self._round_of.items() if r == round}

    # DESIGN §11.2 — ids whose first registering query had this purpose (counter-evidence check).
    def ids_first_found_by(self, purpose: SearchPurpose) -> set[str]:
        return {s.source_id for s in self._sources if s.first_purpose == purpose}

    # DESIGN §11.2 — bundle of the selected ids in LEDGER order (≤ 12; unknown ids raise
    # KeyError); every query record is included. Copies, so later ledger mutation does not leak.
    def to_bundle(
        self,
        selected_ids: Sequence[str],
        *,
        counter_evidence_found: bool,
        coverage_notes: str,
        research_rounds: int,
        degradations: Sequence[Degradation] = (),
        error_flag: ErrorFlag | None = None,
    ) -> EvidenceBundle:
        wanted = set(selected_ids)
        unknown = wanted - set(self._by_id)
        if unknown:
            raise KeyError(f"unknown source ids: {sorted(unknown)}")
        chosen = [s.model_copy(deep=True) for s in self._sources if s.source_id in wanted]
        flags: list[Degradation] = []
        for d in degradations:
            if d not in flags:
                flags.append(d)
        return EvidenceBundle(
            claim_id=self.claim_id,
            sources=chosen[:BUNDLE_MAX_SOURCES],
            queries=[q.model_copy(deep=True) for q in self._queries],
            counter_evidence_found=counter_evidence_found,
            coverage_notes=coverage_notes[:500],
            research_rounds=research_rounds,
            degradations=flags,
            error_flag=error_flag,
        )

    # DESIGN §11.2 / §13.3 level 2 — freeze support (JSON-safe).
    def dump(self) -> dict[str, Any]:
        return {
            "claim_id": self.claim_id,
            "max_sources": self.max_sources,
            "sources": [s.model_dump(mode="json") for s in self._sources],
            "queries": [q.model_dump(mode="json") for q in self._queries],
            "rounds": dict(self._round_of),
        }

    # DESIGN §11.2
    @classmethod
    def load(cls, data: dict[str, Any]) -> "EvidenceLedger":
        ledger = cls(str(data["claim_id"]), max_sources=int(data.get("max_sources", 40)))
        rounds = {str(k): int(v) for k, v in dict(data.get("rounds", {})).items()}
        for raw in data.get("sources", []):
            src = SourceRecord.model_validate(raw)
            ledger._sources.append(src)
            ledger._by_id[src.source_id] = src
            ledger._by_canonical[src.canonical_url] = src.source_id
            ledger._round_of[src.source_id] = rounds.get(src.source_id, 1)
        for raw in data.get("queries", []):
            ledger._queries.append(QueryRecord.model_validate(raw))
        return ledger
