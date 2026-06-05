# Phase 2 — Manual Test Guide

**Phase:** 2 — Evidence Retrieval
**Prerequisites:** Phase 0 + Phase 1 passing locally

This guide verifies every Phase 2 requirement by running commands yourself. All commands run from the project root (`C:\Claude\ClaimTrace`). Sections are ordered — follow top to bottom.

---

## 0. Setup

### 0.1 Activate the virtual environment

**Windows (PowerShell):**
```powershell
.\.venv\Scripts\Activate.ps1
```

Confirm you are on the venv interpreter:
```powershell
python --version       # 3.11.x or 3.12.x
```

### 0.2 Confirm python-dateutil is installed (new in Phase 2)

```bash
python -c "import dateutil; print('dateutil', dateutil.__version__)"
```
Expected: `dateutil 2.9.0...` (or newer). If missing: `pip install python-dateutil>=2.9.0`.

### 0.3 Confirm prior phases still pass

```bash
python -m pytest tests/unit/test_models.py tests/unit/test_domain_tiers.py tests/unit/test_recency.py tests/unit/test_extraction.py -q
```
Expected: `29 passed` (19 Phase 0 + 10 Phase 1).

---

## 1. Import Smoke Tests

```bash
python -c "from app.agents.evidence_retrieval import retrieve_evidence; print('agent OK')"
python -c "from app.utils.serper import search_serper, parse_serper_results, strip_tracking_params; print('serper OK')"
python -c "from app.utils.brave import search_brave, parse_brave_results; print('brave OK')"
```
Each should print its `OK` line with no traceback.

---

## 2. Full Phase 2 Unit Suite

```bash
python -m pytest tests/unit/test_retrieval.py -v
```

Expected (all 8 green):
```
test_era_01_returns_20_plus_sources PASSED
test_era_02_deduplication PASSED
test_era_03_empty_snippets_removed PASSED
test_era_04_serper_429_triggers_brave PASSED
test_era_05_both_apis_fail_returns_empty PASSED
test_era_06_tracking_params_stripped PASSED
test_era_07_serper_called_three_times PASSED
test_era_08_published_at_parsed PASSED

8 passed
```

---

## 3. Targeted Acceptance Checks

### AC-8 — Brave fallback on Serper 429
```bash
python -m pytest tests/unit/test_retrieval.py -v -k "era_04"
```
Expected: `1 passed`. Proves `search_brave` is invoked when Serper raises `SerperRateLimitError`.

### Both providers fail → empty, no exception
```bash
python -m pytest tests/unit/test_retrieval.py -v -k "era_05"
```
Expected: `1 passed`. Proves the agent returns `[]` instead of raising.

### Tracking params stripped (FR-15)
```bash
python -m pytest tests/unit/test_retrieval.py -v -k "era_06"
```
Expected: `1 passed`.

### tz-aware published_at (guards Phase 3 recency)
```bash
python -m pytest tests/unit/test_retrieval.py -v -k "era_08"
```
Expected: `1 passed`. Asserts `published_at.tzinfo is not None`.

---

## 4. Full Unit Suite (Phase 0 + 1 + 2)

```bash
python -m pytest tests/unit/ -v
```
Expected: `37 passed`.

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
- `N files already formatted`
- `Success: no issues found in N source files`
- `Contracts: 2 kept, 0 broken.`

---

## 6. Coverage Gate (CI parity)

```bash
python -m pytest tests/unit/ --cov=app --cov-report=term-missing --cov-fail-under=35
```
Expected: `Required test coverage of 35% reached.` (currently ~51%).

---

## 7. Interactive Behavioural Tests (no real API keys)

These exercise the deterministic helpers directly.

### 7.1 Tracking-param stripping
```python
python -c "from app.utils.serper import strip_tracking_params; print(strip_tracking_params('https://reuters.com/a/1?utm_source=google&utm_medium=cpc&ref=home&id=42'))"
```
Expected: `https://reuters.com/a/1?id=42` (utm_*/ref gone, real param `id` kept).

### 7.2 Serper parser drops short snippets + invalid URLs
```python
python -c "
from datetime import datetime, timezone
from app.utils.serper import parse_serper_results
raw = [
  {'link':'https://reuters.com/1','title':'A','snippet':'This is a valid snippet of sufficient length.'},
  {'link':'https://x.com/2','title':'B','snippet':'too short'},
  {'link':'ftp://bad/3','title':'C','snippet':'Valid snippet but the URL scheme is not http or https here.'},
]
out = parse_serper_results(raw, datetime.now(timezone.utc))
print('kept:', len(out), '| domains:', [s.domain for s in out])
"
```
Expected: `kept: 1 | domains: ['reuters.com']` (short snippet + ftp URL dropped).

### 7.3 published_at is tz-aware (the Phase 3 guard)
```python
python -c "
from datetime import datetime, timezone
from app.utils.serper import parse_serper_results
raw = [{'link':'https://reuters.com/1','title':'A','snippet':'Valid snippet of sufficient length to be kept.','date':'Oct 15, 2023'}]
out = parse_serper_results(raw, datetime.now(timezone.utc))
print('published_at:', out[0].published_at, '| tzinfo:', out[0].published_at.tzinfo)
"
```
Expected: a datetime with `tzinfo: UTC` (not `None`).

### 7.4 Full agent run with mocked Serper (no network)
```python
python -c "
import asyncio, json
from unittest.mock import AsyncMock, patch
from app.agents.evidence_retrieval import retrieve_evidence
from app.models import Claim, ClaimType, LLMProvider, LLMResponse

claim = Claim(id='c1', text='The unemployment rate fell to 3.7% in October 2023.', type=ClaimType.ECONOMIC, verifiable=True, verbatim_span='unemployment rate fell to 3.7%')
prov = AsyncMock(spec=LLMProvider)
qresp = LLMResponse(content=json.dumps(['q1','q2','q3']), provider='m', model='t', input_tokens=1, output_tokens=1)
serper = [{'link':f'https://reuters.com/{i}','title':f'T{i}','snippet':'A valid snippet long enough to survive the filter.'} for i in range(12)]

async def run():
    with patch('app.agents.evidence_retrieval.call_llm_with_retry', return_value=qresp), \
         patch('app.agents.evidence_retrieval.search_serper', new=AsyncMock(return_value=serper)):
        out = await retrieve_evidence(claim, prov, 'fake-key')
    print('sources:', len(out), '| unique:', len({str(s.url) for s in out}))

asyncio.run(run())
"
```
Expected: `sources: 12 | unique: 12` (dedup leaves 12 unique URLs).

---

## 8. Live Integration Test (requires a real SERPER_API_KEY)

Skip if you don't have a Serper key. **Brave is optional — leave `BRAVE_API_KEY` blank.**

### 8.1 Populate `.env`
```bash
cp .env.example .env
# Set GEMINI_API_KEY and SERPER_API_KEY. Leave BRAVE_API_KEY empty.
# ALLOWED_EXTENSION_ORIGIN can be any chrome-extension://... placeholder for this test.
```

### 8.2 Run a real retrieval
```python
python -c "
import asyncio
from dotenv import load_dotenv; load_dotenv()
import os
from app.utils.llm_provider import get_llm_provider
from app.agents.evidence_retrieval import retrieve_evidence
from app.models import Claim, ClaimType

claim = Claim(id='c1', text='The US unemployment rate fell to 3.7% in October 2023.', type=ClaimType.ECONOMIC, verifiable=True, verbatim_span='unemployment rate fell to 3.7%')
provider = get_llm_provider()

async def run():
    out = await retrieve_evidence(claim, provider, os.environ['SERPER_API_KEY'], os.environ.get('BRAVE_API_KEY') or None)
    print(f'Retrieved {len(out)} sources')
    for s in out[:5]:
        print(f'  {s.domain:25} pub={s.published_at}  {s.title[:60]}')

asyncio.run(run())
"
```
Expected:
- 10–30 sources retrieved
- Domains are real (reuters.com, bls.gov, etc.)
- Any `pub=` value shown is timezone-aware (ends with `+00:00`) or `None`

---

## 9. Brave Fallback Note

You do **not** need a Brave key for Phase 2 or Phase 3.
- `BRAVE_API_KEY` blank → Brave fallback disabled; Serper-only is a valid V1 config (FR-14 / NFR-8).
- With Serper healthy, Brave is never called.
- The fallback path is fully covered by mocked tests (UT-ERA-04/05), so its correctness does not depend on having a live Brave key.

---

## Summary Checklist

- [ ] `python -c "import dateutil"` → version printed
- [ ] 3 import smoke tests → all `OK`
- [ ] `pytest tests/unit/test_retrieval.py -v` → 8 passed
- [ ] `pytest tests/unit/ -v` → 37 passed
- [ ] `ruff check` + `ruff format --check` → clean
- [ ] `mypy app/ --ignore-missing-imports` → no issues
- [ ] `lint-imports --config .importlinter` → 2 kept, 0 broken
- [ ] coverage ≥ 35%
- [ ] Interactive 7.1 → tracking params stripped
- [ ] Interactive 7.3 → `tzinfo: UTC`
- [ ] Interactive 7.4 → `sources: 12 | unique: 12`
