# ClaimTrace — Phase 6 Manual Test Guide

Step-by-step commands to verify Phase 6 (Verdict Synthesis + Full API) locally.
All commands assume the repo root `C:\Claude\ClaimTrace` and the project venv at
`.venv\`. On Windows PowerShell, call the venv interpreter explicitly:
`.\.venv\Scripts\python.exe`. (POSIX shells: `./.venv/bin/python`.)

---

## 0. Environment setup

```powershell
# From repo root
.\.venv\Scripts\python.exe -m pip install -r requirements.txt   # if not already
Copy-Item .env.example .env                                      # then edit .env
```

Minimum `.env` for local API runs:

```
LLM_PROVIDER=gemini
GEMINI_API_KEY=<your key>
SERPER_API_KEY=<your key>
ALLOWED_EXTENSION_ORIGIN=chrome-extension://test-extension-id
RATE_LIMIT_PER_HOUR=20
```

> Unit/contract/integration tests **mock the LLM and search** — they need **no** API
> keys. Only the live smoke test (§7) calls real Gemini + Serper.

---

## 1. Full gate run (the Phase 6 acceptance bar)

```powershell
.\.venv\Scripts\python.exe -m pytest tests\ -q
.\.venv\Scripts\ruff.exe check app\ tests\
.\.venv\Scripts\ruff.exe format --check app\ tests\
.\.venv\Scripts\mypy.exe app\ --ignore-missing-imports
.\.venv\Scripts\lint-imports.exe --config .importlinter
```

Expected:
- pytest: **107 passed**
- ruff check: `All checks passed!`
- ruff format: `49 files already formatted`
- mypy: `Success: no issues found in 29 source files`
- import-linter: `Contracts: 2 kept, 0 broken.`

---

## 2. VerdictSynthesizer unit tests (UT-VS-01…19)

```powershell
.\.venv\Scripts\python.exe -m pytest tests\unit\test_verdict_synthesizer.py -v
```

Each test mocks `app.agents.verdict_synthesizer.call_llm_with_retry`. Spot-check that
these pass:
- `UT-VS-05` — confidence math: `cred 7.5 × agreement 0.6 / 10 → 0.45`
- `UT-VS-13…15` — deterministic rule overrides a disagreeing LLM verdict
- `UT-VS-16` — a fabricated URL in LLM reasoning becomes `[source removed]`
- `UT-VS-17` — two LLM failures → `UNVERIFIABLE`, `error_flag="llm_validation_error"`

---

## 3. Deterministic metric + verdict spot-checks (interactive)

Run an ad-hoc Python REPL to prove the deterministic core needs no LLM:

```powershell
.\.venv\Scripts\python.exe -
```

Then paste:

```python
import asyncio
from app.agents.verdict_synthesizer import _apply_verdict_rules
from app.models import EvidenceMetrics

def m(**kw):
    base = dict(claim_id="c1", support_score=0.0, contradiction_score=0.0,
                context_risk=0.0, intra_conflict_severity=0.0, avg_credibility=8.0,
                agreement_factor=1.0, confidence=0.8, source_count=5)
    base.update(kw); return EvidenceMetrics(**base)

# VERIFIED
print(_apply_verdict_rules(m(support_score=0.8, avg_credibility=8.0), [], [])[0])
# FALSE
print(_apply_verdict_rules(m(contradiction_score=0.8, support_score=0.0,
                             avg_credibility=6.0), [], [])[0])
# DISPUTED (intra >= 0.5)
print(_apply_verdict_rules(m(intra_conflict_severity=0.7), [], [])[0])
# MISLEADING_CONTEXT (gap, low contradiction)
print(_apply_verdict_rules(m(context_risk=1.0, contradiction_score=0.1), [], [])[0])
# UNVERIFIABLE (too few sources)
print(_apply_verdict_rules(m(source_count=1, avg_credibility=2.0), [], [])[0])
```

Expected output (verdict enum reprs):
```
Verdict.VERIFIED
Verdict.FALSE
Verdict.DISPUTED
Verdict.MISLEADING_CONTEXT
Verdict.UNVERIFIABLE
```

Priority check — DISPUTED must win even when VERIFIED conditions also hold:

```python
print(_apply_verdict_rules(
    m(support_score=0.8, avg_credibility=9.0, intra_conflict_severity=0.6),
    [], [])[0])     # → Verdict.DISPUTED
```

---

## 4. Hallucination-guard spot-check (interactive)

```python
from app.agents.verdict_synthesizer import _remove_hallucinated_urls
valid = {"https://reuters.com/a"}
text = "Per https://reuters.com/a and https://fake.example/x it is true."
print(_remove_hallucinated_urls(text, valid))
# → Per https://reuters.com/a and [source removed] it is true.
```

---

## 5. Integration tests (IT-08, IT-11)

```powershell
.\.venv\Scripts\python.exe -m pytest tests\integration\test_pipeline.py -v
```

- `IT-08` — full mocked pipeline returns a `VerificationResult` with populated verdicts.
- `IT-11` — a per-claim failure appears as `UNVERIFIABLE` inside `verdicts[]`, and the
  overall response is still a `VerificationResult` (per-claim failures never 500).

---

## 6. Contract tests (CT-01…07) — API shape

```powershell
.\.venv\Scripts\python.exe -m pytest tests\contract\test_contracts.py -v
```

Covers: 200 schema (CT-01), 422 (CT-02), 429 + `Retry-After` (CT-03), 403 forbidden
origin (CT-04), `/health` + `/ready` (CT-05), OpenAPI (CT-06), and **cache hit sets
`cache_hit=true` without re-running the pipeline** (CT-07).

---

## 7. Live API smoke test (real Gemini + Serper)

This is the only step that spends quota. Start the server:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8000
```

In a second terminal:

```powershell
# Health + readiness
curl http://localhost:8000/health
curl http://localhost:8000/ready

# Full verification — note the Origin header must match ALLOWED_EXTENSION_ORIGIN
curl -X POST http://localhost:8000/api/verify `
  -H "Content-Type: application/json" `
  -H "Origin: chrome-extension://test-extension-id" `
  -d '{\"highlighted_text\":\"The US unemployment rate fell to 3.7% in October 2023.\",\"source_url\":\"https://example.com/article\"}'
```

Verify the 200 body contains: `request_id`, `claims_processed` (1–6), `verdicts[]` each
with `verdict` ∈ the closed set, `confidence` ∈ [0,1], `reasoning_chain` (8 fields),
`sources[]` (≤ 5), `inter_claim_conflicts`, `pipeline_duration_ms`, `cache_hit: false`,
`timestamp`.

**Cache hit:** re-run the exact same `curl` — the second response should be near-instant
and show `"cache_hit": true`.

**Origin guard:** repeat with `-H "Origin: https://evil.com"` → **403**
`{"error":"forbidden_origin"}`.

**Validation:** send `"highlighted_text":"too short"` → **422**.

**Rate limit:** with `RATE_LIMIT_PER_HOUR=2`, fire 3 distinct requests quickly → the 3rd
returns **429** with a `Retry-After` header and `retry_after_seconds` in the body.

---

## 8. Known limitations to expect (not failures)

These are documented in `docs/Phase6/PHASE6.md` §11 and are intentionally deferred to
Phase 9 — do not treat them as regressions:

- 422 / 500 bodies use FastAPI's default envelope, not the §6.1 `{error, detail,
  request_id}` shape.
- 403 body omits `request_id` and has no `X-Request-ID` header (middleware ordering).
- `Idempotency-Key` header is ignored (content-hash cache only).
- `/ready` omits the `checks: {env, search, llm}` block.
- `google.generativeai` prints a deprecation `FutureWarning`.

---

## 9. One-shot verification (copy/paste)

```powershell
.\.venv\Scripts\python.exe -m pytest tests\ -q; `
.\.venv\Scripts\ruff.exe check app\ tests\; `
.\.venv\Scripts\ruff.exe format --check app\ tests\; `
.\.venv\Scripts\mypy.exe app\ --ignore-missing-imports; `
.\.venv\Scripts\lint-imports.exe --config .importlinter
```

All five must pass for the Phase 6 gate to be considered green.
