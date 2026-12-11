"""Rate limiting and retry policy shared by all providers (DESIGN §5.6)."""

import asyncio
import logging
import random
import time
from collections import deque
from collections.abc import Awaitable, Callable
from typing import TypeVar

from claimtrace_agent.providers.base import ProviderError, ProviderErrorKind

logger = logging.getLogger(__name__)

T = TypeVar("T")

RETRYABLE_KINDS: frozenset[ProviderErrorKind] = frozenset(
    {ProviderErrorKind.RATE_LIMITED, ProviderErrorKind.UNAVAILABLE, ProviderErrorKind.TIMEOUT}
)


class AsyncTokenBucket:  # DESIGN §5.6 — sliding 60 s window; one per provider instance
    # DESIGN §5.6
    def __init__(
        self,
        rpm: int,
        *,
        window_s: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        if rpm < 1:
            raise ValueError("rpm must be >= 1")
        self.rpm = rpm
        self.window_s = window_s
        self._clock = clock
        self._sleep = sleep
        self._stamps: deque[float] = deque()
        self._lock = asyncio.Lock()

    # DESIGN §5.6 — waits until a slot in the window is free
    async def acquire(self) -> None:
        async with self._lock:
            while True:
                now = self._clock()
                while self._stamps and now - self._stamps[0] >= self.window_s:
                    self._stamps.popleft()
                if len(self._stamps) < self.rpm:
                    self._stamps.append(now)
                    return
                wait = self.window_s - (now - self._stamps[0])
                await self._sleep(max(wait, 0.001))


def _jitter() -> float:
    return random.uniform(0.8, 1.2)  # noqa: S311 — backoff jitter, not crypto


# DESIGN §5.6 — retries RATE_LIMITED/UNAVAILABLE/TIMEOUT; Retry-After above max_wait → QUOTA
async def retry_with_backoff(
    fn: Callable[[], Awaitable[T]],
    *,
    max_retries: int,
    max_wait_s: float,
    classify: Callable[[Exception], ProviderError],
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> T:
    attempt = 0
    while True:
        try:
            return await fn()
        except Exception as exc:
            err = exc if isinstance(exc, ProviderError) else classify(exc)
            if err.kind not in RETRYABLE_KINDS:
                raise err from (None if err is exc else exc)
            if err.retry_after_s is not None and err.retry_after_s > max_wait_s:
                raise ProviderError(
                    ProviderErrorKind.QUOTA,
                    f"server asked to wait {err.retry_after_s:.0f}s (> {max_wait_s:.0f}s)",
                    status=err.status,
                    retry_after_s=err.retry_after_s,
                    provider=err.provider,
                    model=err.model,
                ) from exc
            if attempt >= max_retries:
                raise err from (None if err is exc else exc)
            base = err.retry_after_s if err.retry_after_s is not None else 0.5 * (3**attempt)
            wait = min(max_wait_s, base) * _jitter()
            attempt += 1
            logger.warning(
                "provider_retry",
                extra={
                    "provider": err.provider,
                    "model": err.model,
                    "kind": err.kind.value,
                    "attempt": attempt,
                    "wait_s": round(wait, 2),
                },
            )
            await sleep(wait)


class ProviderLimiter:  # DESIGN §5.6 (L-26) — RPM bucket + concurrency limit, shared per (kind, model)
    # DESIGN §5.6
    def __init__(self, *, rpm: int, max_concurrency: int, bucket: AsyncTokenBucket | None = None) -> None:
        self.bucket = bucket or AsyncTokenBucket(rpm)
        self.semaphore = asyncio.Semaphore(max_concurrency)

    # DESIGN §5.6 — one HTTP attempt: concurrency slot + RPM token
    async def run(self, fn: Callable[[], Awaitable[T]]) -> T:
        async with self.semaphore:
            await self.bucket.acquire()
            return await fn()
