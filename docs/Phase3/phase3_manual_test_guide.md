# Phase 3 — Manual Test Guide

**Phase:** 3 — Evidence Ranking
**Prerequisites:** Phase 0 + Phase 1 + Phase 2 passing locally

This guide verifies every Phase 3 requirement by running commands yourself. All commands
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

### 0.2 Confirm prior phases still pass

```bash
python -m pytest tests/unit/ -q
```
Expected: `49 passed` (19 Phase 0 + 10 Phase 1 + 8 Phase 2 + 12 Phase 3).

---

## 1. Import Smoke Test

```bash
python -c "from app.agents.evidence_ranking import rank_evidence; print('ranking agent OK')"
```
Expected: `ranking agent OK` with no traceback.

---

## 2. Full Phase 3 Unit Suite

```bash
python -m pytest tests/unit/test_ranking.py -v
```

Expected (all 12 green):
```
test_rnk_01_bls_gov_score PASSED
test_rnk_02_reddit_low_score PASSED
test_rnk_03_reuters_score PASSED
test_rnk_04_historical_recency_suppressed PASSED
test_rnk_05_economic_18_months_penalty PASSED
test_rnk_06_economic_30_months_penalty PASSED
test_rnk_07_scientific_48_months_no_penalty PASSED
test_rnk_08_composite_score_formula PASSED
test_rnk_09_top_5_returned PASSED
test_rnk_10_hallucinated_url_rejected PASSED
test_rnk_11_out_of_range_relevance_clamped PASSED
test_rnk_12_historical_weight_vector PASSED

12 passed
```

---

## 3. Targeted Acceptance Checks (via unit tests)

### AC-21 — HISTORICAL recency suppressed
```bash
python -m pytest tests/unit/test_ranking.py -v -k "rnk_04"
```
Expected: `1 passed`. Proves HISTORICAL age 10 y → recency_score = 10.0.

### AC-5 — URL hallucination guard
```bash
python -m pytest tests/unit/test_ranking.py -v -k "rnk_10"
```
Expected: `1 passed`. Proves an LLM-returned URL not in the input set is rejected.

### AC-20 — Top-5 selection
```bash
python -m pytest tests/unit/test_ranking.py -v -k "rnk_09"
```
Expected: `1 passed`. Proves 30 sources → exactly 5 RankedSource returned.

### Out-of-range relevance clamped
```bash
python -m pytest tests/unit/test_ranking.py -v -k "rnk_11"
```
Expected: `1 passed`. Proves relevance 11.0 is clamped into [0, 10].

---

## 4. Full Unit Suite (Phase 0 + 1 + 2 + 3)

```bash
python -m pytest tests/unit/ -v
```
Expected: `49 passed`.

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
- `39 files already formatted`
- `Success: no issues found in 25 source files`
- `Contracts: 2 kept, 0 broken.`

---

## 6. Coverage Gate (CI parity)

```bash
python -m pytest tests/unit/ --cov=app --cov-report=term-missing --cov-fail-under=35
```
Expected: `Required test coverage of 35% reached.` (currently ~54%).

---

## 7. Interactive Behavioural Tests (no real API keys)

These exercise the deterministic helpers directly.

### 7.1 Domain credibility (§9.1)
```bash
python -c "from app.utils.domain_tiers import get_domain_credibility as g; print('bls.gov', g('bls.gov')); print('reuters.com', g('reuters.com')); print('reddit.com', g('reddit.com')); print('unknown', g('some-random-blog.xyz'))"
```
Expected:
```
bls.gov (9.5, False)
reuters.com (7.75, False)
reddit.com (0.75, False)
unknown (4.0, True)
```
(reddit < 3.0 → excluded by FR-19; unknown → 4.0 flagged.)

### 7.2 Recency penalties + composite + weights (§9.2)
```bash
python -c "from datetime import datetime,timezone,timedelta; from app.utils.recency import get_recency_score,compute_composite_score,get_weight_vector; from app.models import ClaimType as C; n=datetime.now(timezone.utc); print('HIST', get_recency_score(n-timedelta(days=3650),n,C.HISTORICAL)); print('ECON18mo', get_recency_score(n-timedelta(days=540),n,C.ECONOMIC)); print('nodate', get_recency_score(None,n,C.ECONOMIC)); print('composite', compute_composite_score(8.0,7.0,9.0,C.ECONOMIC)); print('histW', get_weight_vector(C.HISTORICAL))"
```
Expected:
```
HIST (10.0, False)
ECON18mo (7.0, False)
nodate (6.0, True)
composite 7.8999999999999995
histW (0.65, 0.35, 0.0)
```
(HISTORICAL recency=10.0; missing date capped at 6.0 + estimated; composite 8/7/9 → 7.9; HISTORICAL weights 0.65/0.35/0.00.)

### 7.3 Full agent run with mocked LLM (AC-4 / AC-5 / AC-20 / AC-21)

Because this needs a multi-line script with mocking, save it to a file and run it
(more reliable than `python -c` on Windows). Create `_phase3_check.py` in the project
root with the following content:

```python
import asyncio
import json
from datetime import datetime, timezone, timedelta
from unittest.mock import AsyncMock, patch

from app.agents.evidence_ranking import rank_evidence
from app.models import Claim, ClaimType, RawSource, LLMProvider, LLMResponse, SourceRole
from app.utils.recency import get_recency_score

now = datetime.now(timezone.utc)


def claim(t=ClaimType.ECONOMIC):
    return Claim(id="c1", text="The unemployment rate fell to 3.7% in October 2023.",
                 type=t, verifiable=True, verbatim_span="unemployment rate fell to 3.7%")


def src(domain, i, pub=None):
    return RawSource(url=f"https://{domain}/article/{i}", title=f"T{i}",
                     snippet="A valid evidence snippet long enough to pass the minimum length filter.",
                     domain=domain, retrieved_at=now, published_at=pub)


def resp(c):
    return LLMResponse(content=c, provider="m", model="t", input_tokens=1, output_tokens=1)


async def ac4():
    s = [src("reuters.com", i) for i in range(4)] + [src("reddit.com", i) for i in range(4)]
    items = [{"url": str(x.url), "relevance_score": 8.0, "role": "SUPPORTING"} for x in s]
    with patch("app.agents.evidence_ranking.call_llm_with_retry", new=AsyncMock(return_value=resp(json.dumps(items)))):
        out = await rank_evidence(claim(), s, AsyncMock(spec=LLMProvider))
    print("AC-4 output domains:", sorted({x.domain for x in out}), "| reddit excluded:", "reddit.com" not in {x.domain for x in out})


async def ac5():
    real = [src("reuters.com", i) for i in range(5)]
    items = [{"url": str(x.url), "relevance_score": 8.0, "role": "SUPPORTING"} for x in real]
    fake = {"url": "https://fake-site.com/x/999", "relevance_score": 9.9, "role": "SUPPORTING"}
    with patch("app.agents.evidence_ranking.call_llm_with_retry", new=AsyncMock(return_value=resp(json.dumps(items + [fake])))):
        out = await rank_evidence(claim(), real, AsyncMock(spec=LLMProvider))
    print("AC-5 fake URL in output:", "https://fake-site.com/x/999" in [str(x.url) for x in out], "| output size:", len(out))


async def ac20():
    real = [src("reuters.com", i) for i in range(5)]
    roles = ["SUPPORTING", "CONTRADICTING", "NEUTRAL", "SUPPORTING", "NEUTRAL"]
    items = [{"url": str(real[i].url), "relevance_score": 9 - i, "role": roles[i]} for i in range(5)]
    with patch("app.agents.evidence_ranking.call_llm_with_retry", new=AsyncMock(return_value=resp(json.dumps(items)))):
        out = await rank_evidence(claim(), real, AsyncMock(spec=LLMProvider))
    n = len(out)
    sup = sum(1 for s in out if s.role == SourceRole.SUPPORTING)
    con = sum(1 for s in out if s.role == SourceRole.CONTRADICTING)
    neu = sum(1 for s in out if s.role == SourceRole.NEUTRAL)
    print(f"AC-20 n={n} support={sup} contradict={con} neutral={neu} | sum==n: {sup + con + neu == n}")


def ac21():
    h, _ = get_recency_score(now - timedelta(days=3650), now, ClaimType.HISTORICAL)
    nd, est = get_recency_score(None, now, ClaimType.ECONOMIC)
    print(f"AC-21 HISTORICAL recency={h} | no-published_at recency={nd} estimated={est}")


asyncio.run(ac4())
asyncio.run(ac5())
asyncio.run(ac20())
ac21()
```

Run it:
```bash
python _phase3_check.py
```
Expected (a `rank_evidence: hallucinated URL rejected: ...` log line on stderr is normal — it is the guard firing):
```
AC-4 output domains: ['reuters.com'] | reddit excluded: True
AC-5 fake URL in output: False | output size: 5
AC-20 n=5 support=2 contradict=1 neutral=2 | sum==n: True
AC-21 HISTORICAL recency=10.0 | no-published_at recency=6.0 estimated=True
```

Delete the scratch file when done:
```bash
rm _phase3_check.py      # PowerShell: Remove-Item _phase3_check.py
```

---

## 8. Live Integration Note

Phase 3 has **no** live-API path of its own — its only LLM call (relevance + role) goes
through the shared `call_llm_with_retry` provider abstraction, which is fully covered by
the mocked tests above. A real end-to-end run (extract → retrieve → rank) is exercised
once the orchestrator is wired in **Phase 4/6**. No new API keys are required for Phase 3.

---

## Summary Checklist

- [ ] `pytest tests/unit/` → 49 passed
- [ ] `pytest tests/unit/test_ranking.py -v` → 12 passed
- [ ] import smoke test → `ranking agent OK`
- [ ] `ruff check` + `ruff format --check` → clean
- [ ] `mypy app/ --ignore-missing-imports` → no issues
- [ ] `lint-imports --config .importlinter` → 2 kept, 0 broken
- [ ] coverage ≥ 35%
- [ ] Interactive 7.1 → reddit < 3.0, unknown → 4.0 flagged
- [ ] Interactive 7.2 → HISTORICAL 10.0, nodate 6.0/estimated, composite 7.9
- [ ] Interactive 7.3 → AC-4 reddit excluded, AC-5 fake rejected, AC-20 sum==n, AC-21 correct
