"""Result cache with negative entries and in-flight dedup (DESIGN §14.6).

v1 reference: C:\\Claude\\ClaimTrace\\app\\cache.py (in-memory LRU + TTL).
"""

import asyncio
import hashlib
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass

from claimtrace_agent.deterministic.domains import normalize_host as _normalize_host
from claimtrace_agent.deterministic.text import normalize_for_match as _normalize_for_match
from claimtrace_agent.models.common import ClaimType, Degradation, RequestErrorCode
from claimtrace_agent.models.domain import RequestFailure, VerificationResult

Outcome = VerificationResult | RequestFailure
Normalizer = Callable[[str], str]

NEGATIVE_CODES: frozenset[RequestErrorCode] = frozenset(
    {RequestErrorCode.NO_CLAIMS, RequestErrorCode.LANGUAGE_NOT_SUPPORTED}
)


# DESIGN §14.6 — key = sha256(normalize_for_match(text) | normalize_host(url) | fingerprint
# | options) — §0 AUDIT-SEC-M-2: every request option that changes the result is in the key.
def make_cache_key(
    highlighted_text: str,
    source_url: str,
    fingerprint: str,
    *,
    max_claims: int = 6,
    include_internal: bool = False,
    normalize_for_match: Normalizer | None = None,
    normalize_host: Normalizer | None = None,
) -> str:
    nfm = normalize_for_match or _normalize_for_match
    nh = normalize_host or _normalize_host
    opts = f"max_claims={max_claims};internal={int(include_internal)}"
    raw = f"{nfm(highlighted_text)}|{nh(source_url)}|{fingerprint}|{opts}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


@dataclass
class CacheEntry:  # DESIGN §14.6 — (value, stored_at, ttl)
    value: Outcome
    stored_at: float
    ttl: float

    def age_s(self, now: float) -> int:
        return max(0, int(now - self.stored_at))


class ResultCache:  # DESIGN §14.6
    # DESIGN §14.6
    def __init__(
        self,
        *,
        max_entries: int = 512,
        ttl_s: float = 14400,
        ttl_historical_s: float = 86400,
        negative_ttl_s: float = 3600,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.max_entries = max_entries
        self.ttl_s = ttl_s
        self.ttl_historical_s = ttl_historical_s
        self.negative_ttl_s = negative_ttl_s
        self._clock = clock
        self._entries: OrderedDict[str, CacheEntry] = OrderedDict()
        self._inflight: dict[str, asyncio.Future[Outcome]] = {}

    def now(self) -> float:
        return self._clock()

    def __len__(self) -> int:
        return len(self._entries)

    # DESIGN §14.6 — LRU get; expired entries are evicted
    def get(self, key: str) -> CacheEntry | None:
        entry = self._entries.get(key)
        if entry is None:
            return None
        if self._clock() - entry.stored_at >= entry.ttl:
            del self._entries[key]
            return None
        self._entries.move_to_end(key)
        return entry

    # DESIGN §14.6 — TTL for an outcome, or None when it must never be cached
    def ttl_for(self, value: Outcome) -> float | None:
        if isinstance(value, RequestFailure):
            return float(self.negative_ttl_s) if value.code in NEGATIVE_CODES else None
        if any(v.error_flag is not None for v in value.verdicts):
            return None
        snapshot_miss = Degradation.SNAPSHOT_MISS.value
        if snapshot_miss in value.trace.degradations or any(
            snapshot_miss in v.degradations for v in value.verdicts
        ):
            return None
        if all(v.claim_type == ClaimType.HISTORICAL for v in value.verdicts):
            return float(self.ttl_historical_s)
        return float(self.ttl_s)

    # DESIGN §14.6 — stores when cacheable; returns whether it was stored
    def put(self, key: str, value: Outcome) -> bool:
        ttl = self.ttl_for(value)
        if ttl is None:
            return False
        self._entries[key] = CacheEntry(value=value, stored_at=self._clock(), ttl=ttl)
        self._entries.move_to_end(key)
        while len(self._entries) > self.max_entries:
            self._entries.popitem(last=False)
        return True

    # ---- in-flight dedup (DESIGN §14.6) ----

    # DESIGN §14.6 — the running leader's future for this key, if any
    def inflight(self, key: str) -> "asyncio.Future[Outcome] | None":
        return self._inflight.get(key)

    # DESIGN §14.6 — register the caller as leader; followers await the returned future
    def begin(self, key: str) -> "asyncio.Future[Outcome]":
        future: asyncio.Future[Outcome] = asyncio.get_running_loop().create_future()
        self._inflight[key] = future
        return future

    # DESIGN §14.6 — leader finished: cache when allowed and wake followers
    def finish(self, key: str, value: Outcome) -> None:
        self.put(key, value)
        future = self._inflight.pop(key, None)
        if future is not None and not future.done():
            future.set_result(value)

    # DESIGN §14.6 — leader cancelled/failed: followers fall back to running themselves
    def abandon(self, key: str) -> None:
        future = self._inflight.pop(key, None)
        if future is not None and not future.done():
            future.cancel()
