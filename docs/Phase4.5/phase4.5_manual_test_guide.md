# Phase 4.5 — Manual Test Guide

**Phase:** 4.5 — Intra-Claim Conflict Detection
**Prerequisites:** Phase 0 + 1 + 2 + 3 + 4 passing locally

This guide verifies every Phase 4.5 requirement by running commands yourself. All
commands run from the project root (`C:\Claude\ClaimTrace`). Sections are ordered —
follow top to bottom. On Windows use the PowerShell venv interpreter
`.\.venv\Scripts\python.exe`; on bash/macOS/Linux use `python` after activating the venv.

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
Expected: `68 passed` (62 unit + 6 integration). Note IT-09 sleeps to force an 8 s
timeout, so the integration run takes ~8–10 s — this is normal.

---

## 1. Import Smoke Test

```bash
python -c "from app.agents.intra_claim_conflict import detect_intra_conflict; from app.orchestrator import run_pipeline; print('Phase 4.5 imports OK')"
```
Expected: `Phase 4.5 imports OK` with no traceback.

---

## 2. Full Phase 4.5 Unit Suite (UT-ICA-01…07)

```bash
python -m pytest tests/unit/test_intra_conflict.py -v
```

Expected (all 7 green):
```
test_ica_01_conflict_detected PASSED
test_ica_02_no_conflict PASSED
test_ica_03_low_credibility_not_flagged PASSED
test_ica_04_authoritative_conflict_high_severity PASSED
test_ica_05_timeout_returns_conservative_default PASSED
test_ica_06_hallucinated_url_pair_rejected PASSED
test_ica_07_severity_clamped_and_source_a_rejected PASSED

7 passed
```

---

## 3. Targeted Gate Checks

### UT-ICA-03 — low-credibility sources skip the LLM entirely
```bash
python -m pytest tests/unit/test_intra_conflict.py -v -k "ica_03"
```
Expected: `1 passed`. Proves that when no source has cred > 6.0, the LLM is never
called (`mock_llm.assert_not_called()`) and the conservative default is returned.

### UT-ICA-05 — timeout returns conservative default, no raise
```bash
python -m pytest tests/unit/test_intra_conflict.py -v -k "ica_05"
```
Expected: `1 passed`. Proves an `asyncio.TimeoutError` is swallowed and
`IntraConflictResult(intra_conflict=False, severity=0.0, conflict_pairs=[])` is returned.

### UT-ICA-06 — hallucinated SourcePair URL rejected
```bash
python -m pytest tests/unit/test_intra_conflict.py -v -k "ica_06"
```
Expected: `1 passed`. Proves a conflict pair referencing a URL not in the input set is
dropped from the output.

### IT-05 — context and intra-conflict run concurrently
```bash
python -m pytest tests/integration/test_pipeline.py -v -k "it_05"
```
Expected: `1 passed`. Proves both `analyse_context` and `detect_intra_conflict` are
called per claim and `intra_conflict_result` is present in `claim_results`.

### IT-06 — severity flows through unchanged
```bash
python -m pytest tests/integration/test_pipeline.py -v -k "it_06"
```
Expected: `1 passed`. Proves a mocked severity of 0.7 reaches
`claim_results[0]["intra_conflict_result"].severity`.

### No regressions on prior integration tests
```bash
python -m pytest tests/integration/test_pipeline.py -v -k "it_01 or it_02 or it_09"
```
Expected: `3 passed`.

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
`app\agents\intra_claim_conflict.py` line should read 100% covered.

---

## 7. Interactive Behavioural Tests (no real API keys)

Because these need multi-line scripts with mocking, save the block below to a file and
run it (more reliable than `python -c` on Windows). Create `_phase45_check.py` in the
project root:

```python
import asyncio
import json
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

from app.agents.intra_claim_conflict import detect_intra_conflict
from app.models import Claim, ClaimType, RankedSource, SourceRole, LLMProvider

now = datetime.now(timezone.utc)


def claim():
    return Claim(id="c1", text="The unemployment rate fell to 3.7% in October 2023.",
                 type=ClaimType.ECONOMIC, verifiable=True,
                 verbatim_span="unemployment rate fell to 3.7%")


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


async def conflict_high_cred():
    s = [src("https://who.int/a/1", 9.5, SourceRole.SUPPORTING),
         src("https://cdc.gov/a/1", 9.0, SourceRole.CONTRADICTING)]
    payload = {"intra_conflict": True, "severity": 0.85,
               "conflict_pairs": [{"source_a_url": "https://who.int/a/1",
                                   "source_b_url": "https://cdc.gov/a/1",
                                   "conflict_description": "WHO supports; CDC contradicts."}]}
    with patch("app.agents.intra_claim_conflict.call_llm_with_retry",
               new=AsyncMock(return_value=resp(payload))):
        r = await detect_intra_conflict(claim(), s, AsyncMock(spec=LLMProvider))
    print(f"[authoritative conflict] intra={r.intra_conflict} severity={r.severity} pairs={len(r.conflict_pairs)}")


async def low_cred_skips_llm():
    s = [src("https://blog1.com/a/1", 4.5), src("https://blog2.com/a/1", 5.5)]
    mock = AsyncMock()
    with patch("app.agents.intra_claim_conflict.call_llm_with_retry", new=mock):
        r = await detect_intra_conflict(claim(), s, AsyncMock(spec=LLMProvider))
    print(f"[low cred] llm_called={mock.called} intra={r.intra_conflict} severity={r.severity}")


async def hallucinated_url_rejected():
    s = [src("https://reuters.com/a/1", 7.5, SourceRole.SUPPORTING),
         src("https://apnews.com/a/1", 7.5, SourceRole.CONTRADICTING)]
    payload = {"intra_conflict": True, "severity": 0.7,
               "conflict_pairs": [{"source_a_url": "https://reuters.com/a/1",
                                   "source_b_url": "https://fake-hallucinated.com/x/999",
                                   "conflict_description": "Fake source contradicts Reuters."}]}
    with patch("app.agents.intra_claim_conflict.call_llm_with_retry",
               new=AsyncMock(return_value=resp(payload))):
        r = await detect_intra_conflict(claim(), s, AsyncMock(spec=LLMProvider))
    print(f"[hallucinated url] pairs_in_output={len(r.conflict_pairs)} intra={r.intra_conflict}")


async def timeout_default():
    s = [src("https://reuters.com/a/1", 7.5), src("https://apnews.com/a/1", 7.5)]
    with patch("app.agents.intra_claim_conflict.call_llm_with_retry",
               new=AsyncMock(side_effect=asyncio.TimeoutError())):
        r = await detect_intra_conflict(claim(), s, AsyncMock(spec=LLMProvider))
    print(f"[timeout] intra={r.intra_conflict} severity={r.severity} pairs={len(r.conflict_pairs)}")


asyncio.run(conflict_high_cred())
asyncio.run(low_cred_skips_llm())
asyncio.run(hallucinated_url_rejected())
asyncio.run(timeout_default())
```

Run it:
```bash
python _phase45_check.py
```
Expected (warning log lines on stderr from the guard firing are normal):
```
[authoritative conflict] intra=True severity=0.85 pairs=1
[low cred] llm_called=False intra=False severity=0.0
[hallucinated url] pairs_in_output=0 intra=False
[timeout] intra=False severity=0.0 pairs=0
```

Delete the scratch file when done:
```bash
rm _phase45_check.py      # PowerShell: Remove-Item _phase45_check.py
```

---

## 8. Orchestrator Concurrency Check (context ‖ intra-conflict)

This confirms both agents run inside the same per-claim `asyncio.gather`. Save as
`_phase45_orch.py`:

```python
import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

from app.orchestrator import run_pipeline
from app.models import LLMProvider, ClaimType, IntraConflictResult


async def main():
    order = []

    async def ctx(claim, ranked_sources, provider):
        order.append(("context_start", claim.id))
        await asyncio.sleep(0.05)
        order.append(("context_end", claim.id))
        return "Context missing: no base rate."

    async def conf(claim, ranked_sources, provider):
        order.append(("conflict_start", claim.id))
        await asyncio.sleep(0.05)
        order.append(("conflict_end", claim.id))
        return IntraConflictResult(claim_id=claim.id, intra_conflict=True,
                                   severity=0.7, conflict_pairs=[])

    with patch("app.orchestrator.extract_claims", new_callable=AsyncMock) as me, \
         patch("app.orchestrator.retrieve_evidence", new_callable=AsyncMock) as mr, \
         patch("app.orchestrator.rank_evidence", new_callable=AsyncMock) as mk, \
         patch("app.orchestrator.analyse_context", side_effect=ctx), \
         patch("app.orchestrator.detect_intra_conflict", side_effect=conf), \
         patch("app.orchestrator.get_config",
               return_value={"SERPER_API_KEY": "k", "BRAVE_API_KEY": None}):
        me.return_value = [MagicMock(id="claim-1", text="C", type=ClaimType.ECONOMIC,
                                     verifiable=True, verbatim_span="C")]
        mr.return_value = []
        mk.return_value = []
        result = await run_pipeline("text", "https://example.com", AsyncMock(spec=LLMProvider))

    cr = result["claim_results"][0]
    # Concurrency proof: conflict_start happens before context_end (interleaved, not sequential)
    concurrent = order.index(("conflict_start", "claim-1")) < order.index(("context_end", "claim-1"))
    print("event order:", [e[0] for e in order])
    print("ran concurrently:", concurrent)
    print("context_gap:", cr["context_gap"])
    print("intra severity in claim_results:", cr["intra_conflict_result"].severity)

asyncio.run(main())
```

Run it:
```bash
python _phase45_orch.py
```
Expected:
```
event order: ['context_start', 'conflict_start', 'context_end', 'conflict_end']
ran concurrently: True
context_gap: Context missing: no base rate.
intra severity in claim_results: 0.7
```
(The interleaved `context_start, conflict_start, context_end, conflict_end` order proves
the two agents run concurrently inside one `asyncio.gather`, not one-after-the-other.)

Delete the scratch file:
```bash
rm _phase45_orch.py       # PowerShell: Remove-Item _phase45_orch.py
```

---

## 9. Live Integration Note

Phase 4.5 has **no** live-API path of its own — its only LLM call (conflict detection)
goes through the shared `call_llm_with_retry` provider abstraction, fully covered by the
mocked tests above. A real end-to-end run (extract → retrieve → rank → context ‖ conflict)
is exercised once the full route is wired in **Phase 6**. No new API keys are required.

---

## Summary Checklist

- [ ] `pytest tests/unit/ tests/integration/` → 68 passed
- [ ] `pytest tests/unit/test_intra_conflict.py -v` → 7 passed
- [ ] import smoke test → `Phase 4.5 imports OK`
- [ ] UT-ICA-03 → LLM not called for low-credibility sources
- [ ] UT-ICA-05 → timeout returns conservative default
- [ ] UT-ICA-06 → hallucinated URL pair rejected
- [ ] UT-ICA-07 → out-of-range severity clamped + source_a hallucination rejected
- [ ] IT-05 → context + conflict concurrent, result stored
- [ ] IT-06 → severity 0.7 flows through
- [ ] `ruff check` + `ruff format --check` → clean
- [ ] `mypy app/ --ignore-missing-imports` → no issues
- [ ] `lint-imports --config .importlinter` → 2 kept, 0 broken
- [ ] coverage ≥ 35% (intra_claim_conflict.py 100%)
- [ ] Interactive §7 → all four scenarios match expected output
- [ ] Orchestrator §8 → `ran concurrently: True`, severity 0.7 in claim_results
```
