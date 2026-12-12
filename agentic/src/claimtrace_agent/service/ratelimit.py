"""Per-IP sliding-window rate limiter (DESIGN §14.7).

v1 reference: C:\\Claude\\ClaimTrace\\app\\ratelimit.py. Differences: one limiter instance per app
(v1 rebuilt state per request in some paths), a sliding window instead of a token bucket, and a
configurable salt (`IP_HASH_SALT`) so hashes are stable across restarts in prod.
"""

import math
import secrets
import time
from collections import deque
from collections.abc import Callable

from starlette.requests import Request

from claimtrace_agent.logging_setup import salted_hash

WINDOW_S = 3600.0


class RateLimiter:  # DESIGN §14.7
    """`limit` hits per key per sliding hour. Keys are salted IP hashes, never raw IPs."""

    # DESIGN §14.7
    def __init__(
        self,
        limit_per_hour: int,
        *,
        window_s: float = WINDOW_S,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.limit = limit_per_hour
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


# DESIGN §14.7 — client IP: request.client.host, or the first X-Forwarded-For entry when trusted
def client_ip(request: Request, *, trust_proxy_headers: bool) -> str:
    if trust_proxy_headers:
        forwarded = request.headers.get("x-forwarded-for", "")
        first = forwarded.split(",")[0].strip()
        if first:
            return first
    return request.client.host if request.client else "unknown"


# DESIGN §14.7 — salted_ip_hash = sha256(IP_HASH_SALT + ip)[:16]
def ip_hash(ip: str, salt: str) -> str:
    return salted_hash(ip, salt)


# DESIGN §14.7 / §16.1 — dev/test without IP_HASH_SALT: a random per-process salt
def process_salt() -> str:
    return secrets.token_hex(16)
