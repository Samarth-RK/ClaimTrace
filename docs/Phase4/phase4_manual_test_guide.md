# Phase 4 — Manual Test Guide

**Phase:** 4 — Context Analysis + Parallel Orchestrator
**Prerequisites:** Phase 0 + 1 + 2 + 3 passing locally

This guide verifies every Phase 4 requirement by running commands yourself. All commands
run from the project root (`C:\Claude\ClaimTrace`). Sections are ordered — follow top to
bottom. On Windows use the PowerShell venv interpreter `.\.venv\Scripts\python.exe`; on
bash/macOS/Linux use `python` after activating the venv.

---

## 0. Setup

### 0.1 Activate the virtual environment

**Windows (PowerShell):**
```powershell
.\.venv\Scripts\Activate.ps1
python --version       # 3.11.x or 3.12.x
```

### 0.2 Confirm the full suite passes

```bash
python -m pytest tests/unit/ tests/integration/ -q
```
Expected: `68 passed`. IT-09 sleeps to force an 8 s per-claim timeout, so the integration
run takes ~8–10 s — this is expected.

---

## 1. Import Smoke Test

```bash
python -c "from app.agents.context_analysis import analyse_context; from app.orchestrator import run_pipeline; print('Phase 4 imports OK')"
```
Expected: `Phase 4 imports OK` with no traceback.

---

## 2. Full Phase 4 Unit Suite (UT-CAA-01…06)

```bash
python -m pytest tests/unit/test_context.py -v
```

Expected (all 6 green):
```
test_caa_01_base_rate_omission_detected PASSED
test_caa_02_complete_context_returns_none PASSED
test_caa_03_wrong_prefix_coerced_to_none PASSED
test_caa_04_oversized_response_truncated_or_none PASSED
test_caa_05_snippets_truncated_in_prompt PASSED
test_caa_06_timeout_returns_none PASSED

6 passed
```

---

## 3. Targeted Gate Checks

### AC-7 / IT-09 — claim failure isolation
```bash
python -m pytest tests/integration/test_pipeline.py -v -k "it_09"
```
Expected: `1 passed`. Proves that when claim 2 of 3 exceeds the 8 s per-claim cap, it
alone gets `error="timeout"` while claims 1 and 3 return `error=None`.

### IT-01 — retrieval called once per claim
```bash
python -m pytest tests/integration/test_pipeline.py -v -k "it_01"
```
Expected: `1 passed`. Proves 3 claims → `retrieve_evidence` called 3× with distinct ids.

### IT-02 — no-claims short-circuit
```bash
python -m pytest tests/integration/test_pipeline.py -v -k "it_02"
```
Expected: `1 passed`. Proves empty extraction → retrieval never called, no-claims state.

### Context guard — prefix + 300-char coercion
```bash
python -m pytest tests/unit/test_context.py -v -k "caa_03 or caa_04"
```
Expected: `2 passed`. Proves a wrong-prefix string and an over-300-char string both
coerce to `None`.

---

## 4. Full Unit Suite (Phase 0 + 1 + 2 + 3 + 4 + 4.5)

```bash
python -m pytest tests/unit/ -v
```
Expected: `62 passed`.

---

## 5. Code Quality Gates

```bash
ruff check app/ tests/
ruff format --check app/ tests/
mypy app/ --ignore-missing-imports
lint-imports --config .importlinter
```
Expected:
- `All checks passed!`
- `44 files already formatted`
- `Success: no issues found in 27 source files`
- `Contracts: 2 kept, 0 broken.`

---

## 6. Coverage Gate (CI parity)

```bash
python -m pytest tests/unit/ tests/integration/ --cov=app --cov-report=term-missing --cov-fail-under=35
```
Expected: `Required test coverage of 35% reached.` (currently ~59%). The
`app\agents\context_analysis.py` line should read 100% covered.

---

## 7. Interactive Behavioural Tests (no real API keys)

Save the block below to `_phase4_check.py` in the project root:

```python
import asyncio
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

from app.agents.context_analysis import analyse_context
from app.models import Claim, ClaimType, RankedSource, SourceRole, LLMProvider

now = datetime.now(timezone.utc)


def claim():
    return Claim(id="c1", text="Violent crime rose 5% last year.",
                 type=ClaimType.OTHER, verifiable=True,
                 verbatim_span="Violent crime rose 5%")


def src(i, summary="A valid evidence snippet long enough to pass filters."):
    return RankedSource(url=f"https://reuters.com/a/{i}", title=f"Reuters {i}",
                        snippet=summary[:1000], domain="reuters.com", retrieved_at=now,
                        published_at=None, credibility_score=7.5, relevance_score=8.0,
                        recency_score=9.0, recency_estimated=False, composite_score=7.9,
                        role=SourceRole.SUPPORTING, summary=summary[:500],
                        domain_unknown=False)


def resp(text):
    return MagicMock(content=text)


async def gap_detected():
    with patch("app.agents.context_analysis.call_llm_with_retry",
               new=AsyncMock(return_value=resp("Context missing: no base rate per 100,000 population."))):
        r = await analyse_context(claim(), [src(i) for i in range(3)], AsyncMock(spec=LLMProvider))
    print(f"[gap] result={r!r}")


async def no_gap():
    with patch("app.agents.context_analysis.call_llm_with_retry",
               new=AsyncMock(return_value=resp("null"))):
        r = await analyse_context(claim(), [src(i) for i in range(3)], AsyncMock(spec=LLMProvider))
    print(f"[no gap] result={r!r}")


async def wrong_prefix():
    with patch("app.agents.context_analysis.call_llm_with_retry",
               new=AsyncMock(return_value=resp("The claim seems to lack some context."))):
        r = await analyse_context(claim(), [src(i) for i in range(3)], AsyncMock(spec=LLMProvider))
    print(f"[wrong prefix] result={r!r}")


async def oversized():
    big = "Context missing: " + "x" * 400
    with patch("app.agents.context_analysis.call_llm_with_retry",
               new=AsyncMock(return_value=resp(big))):
        r = await analyse_context(claim(), [src(i) for i in range(3)], AsyncMock(spec=LLMProvider))
    print(f"[oversized >300] result={r!r}")


async def timeout():
    with patch("app.agents.context_analysis.call_llm_with_retry",
               new=AsyncMock(side_effect=asyncio.TimeoutError())):
        r = await analyse_context(claim(), [src(i) for i in range(3)], AsyncMock(spec=LLMProvider))
    print(f"[timeout] result={r!r}")


async def snippet_capped():
    captured = {}

    async def cap(provider, messages, **kwargs):
        captured["user"] = messages[-1].content
        return resp("null")

    with patch("app.agents.context_analysis.call_llm_with_retry", side_effect=cap):
        await analyse_context(claim(), [src(i, summary="A" * 1000) for i in range(3)], AsyncMock(spec=LLMProvider))
    print(f"[snippet cap] 501-char run present in prompt: {'A' * 501 in captured['user']}")


asyncio.run(gap_detected())
asyncio.run(no_gap())
asyncio.run(wrong_prefix())
asyncio.run(oversized())
asyncio.run(timeout())
asyncio.run(snippet_capped())
```

Run it:
```bash
python _phase4_check.py
```
Expected (a warning log line on stderr for the wrong-prefix / oversized cases is normal —
that is the guard firing):
```
[gap] result='Context missing: no base rate per 100,000 population.'
[no gap] result=None
[wrong prefix] result=None
[oversized >300] result=None
[timeout] result=None
[snippet cap] 501-char run present in prompt: False
```
(`[oversized >300] result=None` confirms the §8.4 coerce-to-None guard; `[snippet cap] …
False` confirms summaries are capped at 500 chars before the prompt.)

Delete the scratch file:
```bash
rm _phase4_check.py       # PowerShell: Remove-Item _phase4_check.py
```

---

## 8. Orchestrator Wall-Clock + Failure-Isolation Check

Save as `_phase4_orch.py`:

```python
import asyncio
import time
from unittest.mock import AsyncMock, MagicMock, patch

from app.orchestrator import run_pipeline
from app.models import LLMProvider, ClaimType, IntraConflictResult


async def timing():
    with patch("app.orchestrator.extract_claims", new_callable=AsyncMock) as me, \
         patch("app.orchestrator.retrieve_evidence", new_callable=AsyncMock) as mr, \
         patch("app.orchestrator.rank_evidence", new_callable=AsyncMock) as mk, \
         patch("app.orchestrator.analyse_context", new_callable=AsyncMock) as mc, \
         patch("app.orchestrator.detect_intra_conflict", new_callable=AsyncMock) as mi, \
         patch("app.orchestrator.get_config",
               return_value={"SERPER_API_KEY": "k", "BRAVE_API_KEY": None}):
        me.return_value = [MagicMock(id=f"c{i}", text=f"Claim {i}", type=ClaimType.ECONOMIC,
                                     verifiable=True, verbatim_span=f"Claim {i}") for i in range(3)]
        mr.return_value = []
        mk.return_value = []
        mc.return_value = None
        mi.return_value = IntraConflictResult(claim_id="c0", intra_conflict=False,
                                              severity=0.0, conflict_pairs=[])
        start = time.monotonic()
        result = await run_pipeline("text", "https://example.com", AsyncMock(spec=LLMProvider))
        elapsed = time.monotonic() - start
    print(f"3-claim block elapsed: {elapsed:.3f}s  (budget < 4.5s) -> {'OK' if elapsed < 4.5 else 'SLOW'}")
    print(f"claim_results count: {len(result['claim_results'])}  errors: {[c['error'] for c in result['claim_results']]}")

asyncio.run(timing())
```

Run it:
```bash
python _phase4_orch.py
```
Expected:
```
3-claim block elapsed: 0.00Xs  (budget < 4.5s) -> OK
claim_results count: 3  errors: [None, None, None]
```

Delete the scratch file:
```bash
rm _phase4_orch.py        # PowerShell: Remove-Item _phase4_orch.py
```

> The IT-09 integration test already proves the 8 s per-claim hard-timeout isolation
> (one claim times out, the other two succeed). Re-run it directly with
> `python -m pytest tests/integration/test_pipeline.py -v -k "it_09"` if you want to watch
> it (~8 s).

---

## 9. Live Integration Note

Phase 4 has **no** live-API path of its own — the context LLM call goes through the shared
`call_llm_with_retry` provider abstraction, fully covered by the mocked tests above. A
real end-to-end run (extract → retrieve → rank → context) is exercised once the full route
is wired in **Phase 6**. No new API keys are required for Phase 4.

---

## Summary Checklist

- [ ] `pytest tests/unit/ tests/integration/` → 68 passed
- [ ] `pytest tests/unit/test_context.py -v` → 6 passed
- [ ] import smoke test → `Phase 4 imports OK`
- [ ] IT-09 → timed-out claim isolated; others succeed (AC-7)
- [ ] IT-01 → retrieval called 3× distinct ids
- [ ] IT-02 → no-claims short-circuit
- [ ] context guard (CAA-03/04) → wrong-prefix + >300 chars coerced to None
- [ ] `ruff check` + `ruff format --check` → clean
- [ ] `mypy app/ --ignore-missing-imports` → no issues
- [ ] `lint-imports --config .importlinter` → 2 kept, 0 broken
- [ ] coverage ≥ 35% (context_analysis.py 100%)
- [ ] Interactive §7 → gap/no-gap/wrong-prefix/oversized/timeout/snippet-cap all match
- [ ] Orchestrator §8 → 3-claim block < 4.5 s, all errors None
```
