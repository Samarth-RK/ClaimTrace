# §13.4 — In-process LRU cache with TTL. Thread-safe via asyncio.Lock.
# Key: SHA-256(normalised_text + "|" + host) — see §6.1 idempotency semantics.
import asyncio
import hashlib
import os
import time
from collections import OrderedDict

from app.models import VerificationResult

_CACHE_MAX_ENTRIES = int(os.getenv("CACHE_MAX_ENTRIES", "500"))
_CACHE_TTL_SECONDS = int(os.getenv("CACHE_TTL_SECONDS", "14400"))


class LRUCache:
    def __init__(
        self,
        max_entries: int = _CACHE_MAX_ENTRIES,
        ttl_seconds: int = _CACHE_TTL_SECONDS,
    ) -> None:
        self._max = max_entries
        self._ttl = float(ttl_seconds)
        self._store: OrderedDict[str, tuple[float, VerificationResult]] = OrderedDict()
        self._lock = asyncio.Lock()

    @staticmethod
    def make_key(normalised_text: str, source_url: str) -> str:
        data = normalised_text + "|" + source_url
        return hashlib.sha256(data.encode("utf-8")).hexdigest()

    async def get(self, key: str) -> VerificationResult | None:
        async with self._lock:
            if key not in self._store:
                return None
            stored_at, result = self._store[key]
            if time.monotonic() - stored_at > self._ttl:
                del self._store[key]
                return None
            self._store.move_to_end(key)
            return result

    async def set(self, key: str, value: VerificationResult) -> None:
        async with self._lock:
            if key in self._store:
                self._store.move_to_end(key)
            self._store[key] = (time.monotonic(), value)
            while len(self._store) > self._max:
                self._store.popitem(last=False)

    async def clear(self) -> None:
        async with self._lock:
            self._store.clear()


_instance: LRUCache | None = None


def get_cache() -> LRUCache:
    global _instance
    if _instance is None:
        _instance = LRUCache()
    return _instance
