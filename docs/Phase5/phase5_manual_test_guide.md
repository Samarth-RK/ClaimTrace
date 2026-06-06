# Phase 5 — Manual Test Guide

**Phase:** 5 — Cross-Reference (Inter-Claim Conflict Detection)
**Prerequisites:** Phase 0 + 1 + 2 + 3 + 4 + 4.5 passing locally

This guide verifies every Phase 5 requirement by running commands yourself. All commands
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
Expected: `78 passed` (71 unit + 7 integration). Note IT-09 sleeps to force an 8 s
timeout, so the integration run takes ~8–10 s — this is normal.

---

## 1. Import Smoke Test

```bash
python -c "from app.agents.cross_reference import cross_reference; from app.orchestrator import run_pipeline; print('Phase 5 imports OK')"
```
Expected: `Phase 5 imports OK` with no traceback.

---

## 2. Full Phase 5 Unit Suite (UT-CRA-01…09)

```bash
python -m pytest tests/unit/test_cross_reference.py -v
```

Expected (all 9 green — 01…05 are the spec gate, 06…09 are audit-added defensive-guard
coverage):
```
test_cra_01_cross_claim_contradiction_detected PASSED
test_cra_02_no_contradictions_returns_empty PASSED
test_cra_03_same_url_both_claims_deduped PASSED
test_cra_04_severity_weighted_by_mean_credibility PASSED
test_cra_05_timeout_returns_empty PASSED
test_cra_06_hallucinated_urls_rejected PASSED
test_cra_09_sparse_input_skips_llm PASSED
test_cra_07_invalid_claim_id_rejected PASSED
test_cra_08_identical_membership_rejected PASSED

9 passed
```

---

## 3. Targeted Gate Checks

### UT-CRA-03 — same-URL self-conflict deduped
```bash
python -m pytest tests/unit/test_cross_reference.py -v -k "cra_03"
```
Expected: `1 passed`. Proves a pair with the same URL on both sides is rejected.

### UT-CRA-04 — credibility-weighted severity exact
```bash
python -m pytest tests/unit/test_cross_reference.py -v -k "cra_04"
```
Expected: `1 passed`. Proves `severity_final = 0.8 × (7.5/10) = 0.60`.

### UT-CRA-05 — timeout returns empty list, no raise
```bash
python -m pytest tests/unit/test_cross_reference.py -v -k "cra_05"
```
Expected: `1 passed`. Proves an `asyncio.TimeoutError` is swallowed and `[]` is returned.

### IT-12 — single-claim request skips cross-reference (FR-23)
```bash
python -m pytest tests/integration/test_pipeline.py -v -k "it_12"
```
Expected: `1 passed`. Proves `cross_reference` is **not called** when there is one claim
and `cross_conflicts == []`.

### No regressions on prior integration tests
```bash
python -m pytest tests/integration/test_pipeline.py -v -k "it_01 or it_02 or it_05 or it_06 or it_09"
```
Expected: `5 passed`.

---

## 4. Full Unit Suite (Phase 0 + 1 + 2 + 3 + 4 + 4.5 + 5)

```bash
python -m pytest tests/unit/ -v
```
Expected: `71 passed`.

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
- `46 files already formatted`
- `Success: no issues found in 28 source files`
- `Contracts: 2 kept, 0 broken.`

---

## 6. Coverage Gate (CI parity)

```bash
python -m pytest tests/unit/ tests/integration/ --cov=app --cov-report=term-missing --cov-fail-under=35
```
Expected: `Required test coverage of 35% reached.` The
`app\agents\cross_reference.py` line should read 100% covered.

---

## 7. Interactive Behavioural Tests (no real API keys)

Save the block below to `_phase5_check.py` in the project root (more reliable than
`python -c` on Windows):

```python
import asyncio
import json
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

from app.agents.cross_reference import cross_reference
from app.models import RankedSource, SourceRole, LLMProvider

now = datetime.now(timezone.utc)


def src(url, cred, role=SourceRole.SUPPORTING):
    dom = url.split("/")[2]
    return RankedSource(url=url, title=f"Article {dom}",
                        snippet="A valid evidence snippet long enough to pass.",
                        domain=dom, retrieved_at=now, published_at=None,
                        credibility_score=cred, relevance_score=8.0, recency_score=9.0,
                        recency_estimated=False, composite_score=7.5, role=role,
                        summary="A valid evidence snippet long enough to pass.",
                        domain_unknown=False)


def resp(d):
    return MagicMock(content=json.dumps(d))


async def cross_conflict_detected():
    cs = {"claim-1": [src("https://reuters.com/a/1", 8.0, SourceRole.SUPPORTING)],
          "claim-2": [src("https://apnews.com/a/2", 8.0, SourceRole.CONTRADICTING)]}
    payload = {"conflict_pairs": [{"claim_a_id": "claim-1", "claim_b_id": "claim-2",
                                   "source_a_url": "https://reuters.com/a/1",
                                   "source_b_url": "https://apnews.com/a/2",
                                   "conflict_description": "Reuters and AP report opposite figures.",
                                   "severity": 0.9}]}
    with patch("app.agents.cross_reference.call_llm_with_retry",
               new=AsyncMock(return_value=resp(payload))):
        r = await cross_reference(cs, AsyncMock(spec=LLMProvider))
    # 0.9 * (mean 8.0 / 10) = 0.72
    print(f"[conflict] pairs={len(r)} severity={r[0].severity} a={r[0].claim_a_id} b={r[0].claim_b_id}")


async def no_conflict():
    cs = {"claim-1": [src("https://reuters.com/a/1", 8.0)],
          "claim-2": [src("https://apnews.com/a/2", 7.5)]}
    with patch("app.agents.cross_reference.call_llm_with_retry",
               new=AsyncMock(return_value=resp({"conflict_pairs": []}))):
        r = await cross_reference(cs, AsyncMock(spec=LLMProvider))
    print(f"[no conflict] pairs={len(r)}")


async def self_conflict_deduped():
    shared = "https://reuters.com/a/shared"
    cs = {"claim-1": [src(shared, 8.0)], "claim-2": [src(shared, 8.0)]}
    payload = {"conflict_pairs": [{"claim_a_id": "claim-1", "claim_b_id": "claim-2",
                                   "source_a_url": shared, "source_b_url": shared,
                                   "conflict_description": "Source vs itself.",
                                   "severity": 0.7}]}
    with patch("app.agents.cross_reference.call_llm_with_retry",
               new=AsyncMock(return_value=resp(payload))):
        r = await cross_reference(cs, AsyncMock(spec=LLMProvider))
    print(f"[self-conflict] pairs={len(r)}")


async def hallucinated_url_rejected():
    cs = {"claim-1": [src("https://reuters.com/a/1", 8.0)],
          "claim-2": [src("https://apnews.com/a/2", 8.0)]}
    payload = {"conflict_pairs": [{"claim_a_id": "claim-1", "claim_b_id": "claim-2",
                                   "source_a_url": "https://reuters.com/a/1",
                                   "source_b_url": "https://fake-hallucinated.com/x/999",
                                   "conflict_description": "Fake source contradicts Reuters.",
                                   "severity": 0.9}]}
    with patch("app.agents.cross_reference.call_llm_with_retry",
               new=AsyncMock(return_value=resp(payload))):
        r = await cross_reference(cs, AsyncMock(spec=LLMProvider))
    print(f"[hallucinated url] pairs={len(r)}")


async def sparse_skips_llm():
    # 2 claims but only one has sources → < 2 claims-with-sources → LLM never called
    cs = {"claim-1": [src("https://reuters.com/a/1", 8.0)], "claim-2": []}
    mock = AsyncMock()
    with patch("app.agents.cross_reference.call_llm_with_retry", new=mock):
        r = await cross_reference(cs, AsyncMock(spec=LLMProvider))
    print(f"[sparse] llm_called={mock.called} pairs={len(r)}")


async def timeout_default():
    cs = {"claim-1": [src("https://reuters.com/a/1", 8.0)],
          "claim-2": [src("https://apnews.com/a/2", 8.0)]}
    with patch("app.agents.cross_reference.call_llm_with_retry",
               new=AsyncMock(side_effect=asyncio.TimeoutError())):
        r = await cross_reference(cs, AsyncMock(spec=LLMProvider))
    print(f"[timeout] pairs={len(r)}")


asyncio.run(cross_conflict_detected())
asyncio.run(no_conflict())
asyncio.run(self_conflict_deduped())
asyncio.run(hallucinated_url_rejected())
asyncio.run(sparse_skips_llm())
asyncio.run(timeout_default())
```

Run it:
```bash
python _phase5_check.py
```
Expected (warning log lines on stderr from the guards firing are normal):
```
[conflict] pairs=1 severity=0.72 a=claim-1 b=claim-2
[no conflict] pairs=0
[self-conflict] pairs=0
[hallucinated url] pairs=0
[sparse] llm_called=False pairs=0
[timeout] pairs=0
```

Delete the scratch file when done:
```bash
rm _phase5_check.py      # PowerShell: Remove-Item _phase5_check.py
```

---

## 8. Orchestrator FR-23 Gate Check (single vs. multi claim)

This confirms the orchestrator only invokes cross-reference when claims ≥ 2. Save as
`_phase5_orch.py`:

```python
import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

from app.orchestrator import run_pipeline
from app.models import LLMProvider, ClaimType, IntraConflictResult


def fake_claim(i):
    return MagicMock(id=f"claim-{i}", text=f"Claim {i}", type=ClaimType.ECONOMIC,
                     verifiable=True, verbatim_span=f"Claim {i}")


async def run(n_claims):
    xref_calls = {"n": 0}

    async def fake_xref(claim_sources, provider):
        xref_calls["n"] += 1
        return []

    async def fake_conf(claim, ranked_sources, provider):
        return IntraConflictResult(claim_id=claim.id, intra_conflict=False,
                                   severity=0.0, conflict_pairs=[])

    with patch("app.orchestrator.extract_claims", new_callable=AsyncMock) as me, \
         patch("app.orchestrator.retrieve_evidence", new_callable=AsyncMock) as mr, \
         patch("app.orchestrator.rank_evidence", new_callable=AsyncMock) as mk, \
         patch("app.orchestrator.analyse_context", new_callable=AsyncMock) as mc, \
         patch("app.orchestrator.detect_intra_conflict", side_effect=fake_conf), \
         patch("app.orchestrator.cross_reference", side_effect=fake_xref), \
         patch("app.orchestrator.get_config",
               return_value={"SERPER_API_KEY": "k", "BRAVE_API_KEY": None}):
        me.return_value = [fake_claim(i) for i in range(n_claims)]
        mr.return_value = []
        mk.return_value = []
        mc.return_value = None
        result = await run_pipeline("text", "https://example.com", AsyncMock(spec=LLMProvider))
    print(f"[{n_claims} claim(s)] cross_reference_called={xref_calls['n']} "
          f"cross_conflicts={result['cross_conflicts']}")


asyncio.run(run(1))
asyncio.run(run(3))
```

Run it:
```bash
python _phase5_orch.py
```
Expected:
```
[1 claim(s)] cross_reference_called=0 cross_conflicts=[]
[3 claim(s)] cross_reference_called=1 cross_conflicts=[]
```
(One claim → cross-reference skipped entirely per FR-23; three claims → called exactly
once over the combined source sets.)

Delete the scratch file:
```bash
rm _phase5_orch.py       # PowerShell: Remove-Item _phase5_orch.py
```

---

## 9. Live Integration Note

Phase 5 has **no** live-API path of its own — its only LLM call (cross-reference
detection) goes through the shared `call_llm_with_retry` provider abstraction, fully
covered by the mocked tests above. A real end-to-end run
(extract → retrieve → rank → context ‖ conflict → cross-reference) is exercised once the
full route is wired in **Phase 6**. No new API keys are required.

---

## Summary Checklist

- [ ] `pytest tests/unit/ tests/integration/` → 78 passed
- [ ] `pytest tests/unit/test_cross_reference.py -v` → 9 passed
- [ ] import smoke test → `Phase 5 imports OK`
- [ ] UT-CRA-03 → same-URL self-conflict rejected
- [ ] UT-CRA-04 → severity `0.8 × 7.5/10 = 0.60`
- [ ] UT-CRA-05 → timeout returns empty list
- [ ] IT-12 → single-claim skips cross-reference, `cross_conflicts == []`
- [ ] `ruff check` + `ruff format --check` → clean
- [ ] `mypy app/ --ignore-missing-imports` → no issues
- [ ] `lint-imports --config .importlinter` → 2 kept, 0 broken
- [ ] coverage ≥ 35% (cross_reference.py 100%)
- [ ] Interactive §7 → all six scenarios match expected output
- [ ] Orchestrator §8 → 1 claim skips, 3 claims calls once
