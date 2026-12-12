"""Run gate (DESIGN §14.7): semaphore of MAX_CONCURRENT_RUNS with a queue timeout."""

import asyncio
from collections.abc import Callable


class ServiceBusy(Exception):  # DESIGN §14.7 — mapped to 503 service_busy
    """No run slot became free within RUN_QUEUE_TIMEOUT_S."""


class RunGate:  # DESIGN §14.7
    # DESIGN §14.7
    def __init__(
        self,
        max_concurrent: int,
        queue_timeout_s: float,
        *,
        on_change: Callable[[int], None] | None = None,
    ) -> None:
        self._semaphore = asyncio.Semaphore(max_concurrent)
        self.queue_timeout_s = queue_timeout_s
        self._in_flight = 0
        self._on_change = on_change

    @property
    def in_flight(self) -> int:
        return self._in_flight

    # DESIGN §14.7 — wait at most queue_timeout_s, else ServiceBusy
    async def acquire(self) -> None:
        try:
            await asyncio.wait_for(self._semaphore.acquire(), timeout=self.queue_timeout_s)
        except TimeoutError as exc:
            raise ServiceBusy from exc
        self._in_flight += 1
        if self._on_change:
            self._on_change(self._in_flight)

    # DESIGN §14.7
    def release(self) -> None:
        self._in_flight -= 1
        self._semaphore.release()
        if self._on_change:
            self._on_change(self._in_flight)
