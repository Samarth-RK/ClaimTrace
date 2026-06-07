# scripts/run_golden.py
# §16.7 — Golden-set runner + regression gate. Runs the full pipeline (real LLM +
# Serper) over tests/golden_set/claims.json against a live staging instance,
# computes overall and per-verdict accuracy, enforces the gate, and appends to
# results_history.json.
#
#   GOLDEN_BASE_URL=https://<staging>.onrender.com \
#   EXTENSION_ORIGIN=chrome-extension://<id> \
#   python scripts/run_golden.py
import asyncio
import json
import os
from collections import defaultdict
from datetime import datetime, timezone

import httpx

BASE = os.environ["GOLDEN_BASE_URL"]  # staging URL (required)
ORIGIN = os.environ.get("EXTENSION_ORIGIN", "chrome-extension://test-extension-id")
GOLDEN = "tests/golden_set/claims.json"
HISTORY = "tests/golden_set/results_history.json"

OVERALL_GATE = 0.85
PER_TYPE_FLOOR = 0.70
REGRESSION_LIMIT = 0.03


async def verify(client: httpx.AsyncClient, text: str, url: str) -> dict:
    r = await client.post(
        f"{BASE}/api/verify",
        json={"highlighted_text": text, "source_url": url},
        headers={"Origin": ORIGIN},
        timeout=30.0,
    )
    r.raise_for_status()
    return r.json()


async def main() -> None:
    claims = json.load(open(GOLDEN))
    if not claims:
        raise SystemExit(
            "Golden set is empty. Populate tests/golden_set/claims.json with "
            "claim_text / expected_verdict / source_of_truth_url entries first."
        )

    correct = 0
    per_verdict: dict[str, list[int]] = defaultdict(lambda: [0, 0])  # verdict -> [correct, total]

    async with httpx.AsyncClient() as client:
        for c in claims:
            res = await verify(
                client, c["claim_text"], c.get("source_of_truth_url", "https://example.com")
            )
            got = res["verdicts"][0]["verdict"] if res.get("verdicts") else "UNVERIFIABLE"
            expected = c["expected_verdict"]
            per_verdict[expected][1] += 1
            if got == expected:
                correct += 1
                per_verdict[expected][0] += 1

    total = len(claims)
    accuracy = correct / total
    per_type_acc = {v: (n[0] / n[1] if n[1] else 0.0) for v, n in per_verdict.items()}

    print(f"Overall accuracy: {accuracy:.3f} ({correct}/{total})")
    for v, a in per_type_acc.items():
        print(f"  {v}: {a:.3f}")

    prev = None
    if os.path.exists(HISTORY):
        history = json.load(open(HISTORY))
        if history:
            prev = history[-1]["accuracy"]

    entry = {
        "date": datetime.now(timezone.utc).isoformat(),
        "accuracy": round(accuracy, 4),
        "per_type": {k: round(v, 4) for k, v in per_type_acc.items()},
        "total": total,
    }
    history = json.load(open(HISTORY)) if os.path.exists(HISTORY) else []
    history.append(entry)
    json.dump(history, open(HISTORY, "w"), indent=2)

    assert accuracy >= OVERALL_GATE, f"Overall {accuracy:.3f} < {OVERALL_GATE}"
    for v, a in per_type_acc.items():
        assert a >= PER_TYPE_FLOOR, f"{v} accuracy {a:.3f} < {PER_TYPE_FLOOR}"
    if prev is not None:
        assert accuracy >= prev - REGRESSION_LIMIT, (
            f"Regression: {accuracy:.3f} is > {REGRESSION_LIMIT} below previous {prev:.3f}"
        )
    print("Golden gate passed")


if __name__ == "__main__":
    asyncio.run(main())
