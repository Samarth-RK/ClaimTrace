# tests/performance/load_test.py
# §16.8 — 20-concurrent load: >= 90% valid, p95 < 15 s. Run manually pre-release:
#   PERF_BASE_URL=https://<staging>.onrender.com \
#   EXTENSION_ORIGIN=chrome-extension://<id> \
#   python tests/performance/load_test.py
import asyncio
import os
import time

import httpx

BASE = os.environ.get("PERF_BASE_URL", "http://localhost:8000")
ORIGIN = os.environ.get("EXTENSION_ORIGIN", "chrome-extension://test-extension-id")
EXCERPT = "The unemployment rate fell to 3.7 percent in October 2023 according to official data."


async def one(client: httpx.AsyncClient) -> tuple[int, float]:
    t0 = time.monotonic()
    try:
        r = await client.post(
            f"{BASE}/api/verify",
            json={"highlighted_text": EXCERPT, "source_url": "https://example.com"},
            headers={"Origin": ORIGIN},
            timeout=30.0,
        )
        return r.status_code, time.monotonic() - t0
    except Exception:
        return 0, time.monotonic() - t0


async def main() -> None:
    async with httpx.AsyncClient() as client:
        await one(client)  # warm
        results = await asyncio.gather(*[one(client) for _ in range(20)])
    statuses = [s for s, _ in results]
    timings = sorted(dt for _, dt in results)
    valid = sum(1 for s in statuses if s in (200, 429))  # 429 is a valid throttle
    p95 = timings[int(len(timings) * 0.95) - 1]
    print(f"valid={valid}/20  p95={p95:.2f}s  statuses={statuses}")
    assert valid / 20 >= 0.90, f"only {valid}/20 valid"
    assert p95 < 15.0, f"p95={p95:.2f}s >= 15s"
    print("OK — load gate passed")


if __name__ == "__main__":
    asyncio.run(main())
