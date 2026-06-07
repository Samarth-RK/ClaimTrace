# tests/performance/test_performance.py
# §16.8 / NFR-1 / NFR-3 / §13 / §15.4 — latency, cold start, concurrency.
#
# These run against a LIVE staging instance (real LLM + Serper), not per-commit.
# Set PERF_BASE_URL to the staging URL; otherwise the whole module is skipped so
# the fast suite stays green. scripts/release_checklist.py runs it with the env
# set as the pre-release performance gate.
import asyncio
import os
import statistics
import time

import pytest

httpx = pytest.importorskip("httpx")

BASE = os.environ.get("PERF_BASE_URL")
ORIGIN = os.environ.get("EXTENSION_ORIGIN", "chrome-extension://test-extension-id")

pytestmark = pytest.mark.skipif(
    not BASE,
    reason="PERF_BASE_URL not set — performance tests run pre-release vs live staging.",
)

EXCERPT = (
    "The United States unemployment rate fell to 3.7 percent in October 2023. "
    "The Federal Reserve raised interest rates several times during 2022 and 2023. "
    "Global average temperatures in 2023 were among the highest on record."
)


async def _one(client: "httpx.AsyncClient") -> tuple[int, float]:
    t0 = time.monotonic()
    r = await client.post(
        f"{BASE}/api/verify",
        json={"highlighted_text": EXCERPT, "source_url": "https://example.com/perf"},
        headers={"Origin": ORIGIN},
        timeout=30.0,
    )
    return r.status_code, time.monotonic() - t0


# p50 < 3.5 s and p95 < 7.5 s over 20 warm runs (NFR-1)
@pytest.mark.asyncio
async def test_latency_p50_p95():
    async with httpx.AsyncClient() as client:
        await _one(client)  # warm (cold start excluded from this metric)
        timings: list[float] = []
        for _ in range(20):
            status, dt = await _one(client)
            assert status == 200
            timings.append(dt)
    timings.sort()
    p50 = statistics.median(timings)
    p95 = timings[int(len(timings) * 0.95) - 1]
    print(f"p50={p50:.2f}s p95={p95:.2f}s")
    assert p50 < 3.5
    assert p95 < 7.5


# Cold start < 10 s after idle (§15.4) — run against a freshly-woken instance.
@pytest.mark.asyncio
async def test_cold_start_under_10s():
    # Precondition: staging idle >= 15 min (auto-suspended). Schedule after an
    # idle window, or skip if not applicable.
    async with httpx.AsyncClient() as client:
        status, dt = await _one(client)
    assert status == 200
    print(f"cold start total={dt:.2f}s")
    assert dt < 10.0


# 5 concurrent → all valid, zero 500s.
@pytest.mark.asyncio
async def test_5_concurrent_all_valid():
    async with httpx.AsyncClient() as client:
        await _one(client)  # warm
        results = await asyncio.gather(*[_one(client) for _ in range(5)])
    statuses = [s for s, _ in results]
    assert all(s == 200 for s in statuses)
    assert 500 not in statuses
