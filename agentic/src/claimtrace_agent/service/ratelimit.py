"""Per-IP sliding-window rate limiter (DESIGN §14.7).

v1 reference: C:\\Claude\\ClaimTrace\\app\\ratelimit.py. Differences: one limiter instance per app
(v1 rebuilt state per request in some paths), a sliding window instead of a token bucket, and a
configurable salt (`IP_HASH_SALT`) so hashes are stable across restarts in prod.
"""

import ipaddress
import math
import secrets
import time
from collections import deque
from collections.abc import Callable

from starlette.requests import Request

from claimtrace_agent.logging_setup import salted_hash

WINDOW_S = 3600.0
MAX_TRACKED_KEYS = 50_000  # §0 AUDIT-SEC-H-1 — bounded memory even under key spraying


class RateLimiter:  # DESIGN §14.7
    """`limit` hits per key per sliding hour. Keys are salted IP hashes, never raw IPs."""

    # DESIGN §14.7
    def __init__(
        self,
        limit_per_hour: int,
        *,
        window_s: float = WINDOW_S,
        clock: Callable[[], float] = time.monotonic,
        max_keys: int = MAX_TRACKED_KEYS,
    ) -> None:
        self.limit = limit_per_hour
        self.max_keys = max(1, max_keys)
        self.window_s = window_s
        self._clock = clock
        self._hits: dict[str, deque[float]] = {}
        self._checks = 0

    # DESIGN §14.7 — records a hit and returns None, or returns seconds until the oldest hit expires
    def hit(self, key: str) -> int | None:
        now = self._clock()
        self._checks += 1
        if self._checks % 256 == 0:
            self._prune(now)
        if key not in self._hits and len(self._hits) >= self.max_keys:
            # §0 AUDIT-SEC-H-1 — at the cap: prune, then evict the oldest-inserted keys
            self._prune(now)
            while len(self._hits) >= self.max_keys:
                del self._hits[next(iter(self._hits))]
        window = self._hits.setdefault(key, deque())
        while window and now - window[0] >= self.window_s:
            window.popleft()
        if len(window) >= self.limit:
            return max(1, math.ceil(window[0] + self.window_s - now))
        window.append(now)
        return None

    def _prune(self, now: float) -> None:
        # DESIGN §14.7 — bound memory: drop keys whose hits have all expired
        stale = [k for k, w in self._hits.items() if not w or now - w[-1] >= self.window_s]
        for k in stale:
            del self._hits[k]

    @property
    def tracked_keys(self) -> int:
        return len(self._hits)


# DESIGN §14.7 (+ §0 AUDIT-SEC-H-1) — client IP: request.client.host, or, when proxy headers are
# trusted, the X-Forwarded-For entry `trusted_hops` from the RIGHT. Each trusted proxy appends the
# address it saw, so entries further left are client-controlled and are never used. A header with
# fewer entries than trusted hops, or a non-IP entry, falls back to the socket peer.
def client_ip(request: Request, *, trust_proxy_headers: bool, trusted_hops: int = 1) -> str:
    peer = request.client.host if request.client else "unknown"
    if not trust_proxy_headers or trusted_hops < 1:
        return peer
    entries = [e.strip() for e in request.headers.get("x-forwarded-for", "").split(",") if e.strip()]
    if len(entries) < trusted_hops:
        return peer
    candidate = entries[-trusted_hops]
    try:
        return str(ipaddress.ip_address(candidate))
    except ValueError:
        return peer


# DESIGN §14.7 — salted_ip_hash = sha256(IP_HASH_SALT + ip)[:16]
def ip_hash(ip: str, salt: str) -> str:
    return salted_hash(ip, salt)


# DESIGN §14.7 / §16.1 — dev/test without IP_HASH_SALT: a random per-process salt
def process_salt() -> str:
    return secrets.token_hex(16)
