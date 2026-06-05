# §NFR-10, §NFR-11 — In-process token-bucket rate limiter.
# IPs are held as salted SHA-256 hashes only — never plaintext (NFR-11).
import asyncio
import hashlib
import os
import time

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response

# Salt generated once per process; in-memory only — never logged
_IP_SALT: bytes = os.urandom(32)

_RATE_LIMIT_PATH = "/api/verify"


def _hash_ip(ip: str) -> str:
    return hashlib.sha256(_IP_SALT + ip.encode("utf-8")).hexdigest()


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Token-bucket rate limiter for POST /api/verify (NFR-10)."""

    def __init__(self, app, rate_per_hour: int = 20) -> None:
        super().__init__(app)
        self._rate = rate_per_hour
        self._window = 3600.0
        self._buckets: dict[str, list[float]] = {}
        self._lock = asyncio.Lock()

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        if request.url.path != _RATE_LIMIT_PATH:
            return await call_next(request)

        client_ip = request.client.host if request.client else "unknown"
        key = _hash_ip(client_ip)
        now = time.monotonic()

        async with self._lock:
            timestamps = self._buckets.get(key, [])
            timestamps = [t for t in timestamps if now - t < self._window]

            if len(timestamps) >= self._rate:
                oldest = timestamps[0]
                retry_after = max(1, int(self._window - (now - oldest)))
                request_id = getattr(request.state, "request_id", "unknown")
                return JSONResponse(
                    status_code=429,
                    content={
                        "error": "rate_limit_exceeded",
                        "retry_after_seconds": retry_after,
                        "request_id": request_id,
                    },
                    headers={"Retry-After": str(retry_after)},
                )

            timestamps.append(now)
            self._buckets[key] = timestamps

        return await call_next(request)
