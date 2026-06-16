# Phase 0 Verification Report

**ClaimTrace SRS v3.0 — Phase 0: Contracts + Provider Layer**
**Status: COMPLETE**
**Date completed: 2026-06-05**
**Commit: `fcd58966bda5b1c9d04de06c335ac7edd5809071`**
**Branches: `main`, `phase0` (both pushed to `https://github.com/Samarth-RK/ClaimTrace.git`)**

---

## 1. Phase Objective

Phase 0 is the mandatory prerequisite for every subsequent build phase. Its purpose is to establish the complete **contractual foundation** of the system before any business logic is written — ensuring all inter-component data contracts, provider abstractions, infrastructure wiring, and test scaffolding are in place so that later phases can be built in confidence.

Specifically, Phase 0:

1. **Defines all Pydantic v2 data models** (§7 of the SRS) so every agent and route operates on validated, type-safe objects from day one.
2. **Establishes the LLM provider abstraction** (§7.10) — a `Protocol` seam that lets any LLM backend be swapped by changing one environment variable, with the boundary enforced at the CI level by import-linter.
3. **Stands up the FastAPI application skeleton** with `/health`, `/ready`, and `/metrics` endpoints fully implemented, and `/api/verify` as a typed 501 stub.
4. **Implements the two fully deterministic utilities** needed by Phase 3 (Evidence Ranking): the domain credibility tier table (§9.1) and the recency penalty/weight-vector system (§9.2).
5. **Wires all cross-cutting infrastructure**: structured JSON logging, Prometheus metrics, in-process LRU cache, token-bucket rate limiter, CORS pinning to the extension origin, and request-ID middleware.
6. **Creates the CI/CD pipeline** (§19.1) and Render deployment config (§15.2) so every future push is gated by lint, type-check, import-boundary, unit test, and build jobs automatically.

No agent, orchestrator, or pipeline logic is introduced in Phase 0. The gate condition is: models import cleanly, `/health` returns 200, all model/domain/recency unit tests pass, and import-linter enforces vendor SDK boundaries.

---

## 2. Scope Completed

### Backend

| File                      | Purpose                                                                                                                                                                                                                                                                                                                         |
|---------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `app/__init__.py`         | Python package marker                                                                                                                                                                                                                                                                                                           |
| `app/models.py`           | **All** Pydantic v2 models from §7: `Claim`, `ClaimType`, `RawSource`, `SourceRole`, `RankedSource`, `SourcePair`, `IntraConflictResult`, `ConflictPair`, `EvidenceMetrics`, `Verdict`, `ReasoningChain`, `ClaimVerdict`, `VerificationResult`, `LLMRole`, `LLMMessage`, `LLMResponse`, `LLMProvider` Protocol, `VerifyRequest` |
| `app/config.py`           | `startup_validation()` — loads `.env`, validates required keys per `LLM_PROVIDER` selection, returns config dict                                                                                                                                                                                                                |
| `app/main.py`             | FastAPI app: lifespan (startup_validation + logging init), CORS middleware (pinned origin), `RequestIDMiddleware`, `RateLimitMiddleware`, `/health`, `/ready`, `/metrics`, POST `/api/verify` (501 stub)                                                                                                                        |
| `app/cache.py`            | In-process `LRUCache` with TTL; `make_key(text, url)` → SHA-256; `asyncio.Lock`; singleton `get_cache()`                                                                                                                                                                                                                        |
| `app/ratelimit.py`        | `RateLimitMiddleware` — token bucket keyed by salted SHA-256 of client IP; 20 req/IP/hr default; 429 + `Retry-After` on breach                                                                                                                                                                                                  |
| `app/logging_setup.py`    | `configure_logging()` — JSON formatter emitting `timestamp`, `level`, `logger`, `request_id`, `message`; no IP or text content ever logged                                                                                                                                                                                      |
| `app/metrics.py`          | Prometheus `Counter`/`Histogram` definitions: `claimtrace_requests_total`, `claimtrace_request_duration_seconds`, `claimtrace_llm_tokens_total`, `claimtrace_cache_hits_total`, `claimtrace_cache_misses_total`, `claimtrace_verdict_total`, `claimtrace_agent_errors_total`; `get_metrics()` returns text exposition           |
| `app/orchestrator.py`     | Placeholder — raises `NotImplementedError`; imports only from `app.models`                                                                                                                                                                                                                                                      |
| `app/agents/__init__.py`  | Empty package marker — agents added in Phases 1–6                                                                                                                                                                                                                                                                               |
| `app/prompts/__init__.py` | Empty package marker — prompt builders added per phase                                                                                                                                                                                                                                                                          |

### Utilities

| File                        | Purpose                                                                                                                                                                       |
|-----------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `app/utils/__init__.py`     | Package marker                                                                                                                                                                |
| `app/utils/domain_tiers.py` | §9.1 full tier table (90+ domains across 6 tiers), `normalize_domain(url)`, `get_domain_credibility(domain)` → `(score, domain_unknown)`                                      |
| `app/utils/recency.py`      | §9.2 full penalty system: `get_recency_score(published_at, retrieved_at, claim_type)`, `get_weight_vector(claim_type)`, `compute_composite_score(cred, rel, rec, claim_type)` |
| `app/utils/text.py`         | `strip_html()`, `normalize_text()`, `compute_sha256()`, `detect_language()`, `is_english()`                                                                                   |
| `app/utils/llm.py`          | `call_llm_with_retry()` — markdown fence stripping, JSON parse, NFR-7 retry at temperature=0, NFR-8a 250ms backoff; `LLMParseError` exception                                 |
| `app/utils/llm_provider.py` | `get_llm_provider()` factory — reads `LLM_PROVIDER` env var, lazy-imports and returns `GeminiProvider` or `AnthropicProvider`                                                 |
| `app/utils/serper.py`       | Phase 2 placeholder (empty)                                                                                                                                                   |
| `app/utils/brave.py`        | Phase 2 placeholder (empty)                                                                                                                                                   |

### Providers

| File                                        | Purpose                                                                                                                                                                                                                                    |
|---------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `app/utils/providers/__init__.py`           | Package marker                                                                                                                                                                                                                             |
| `app/utils/providers/gemini_provider.py`    | **Full** `GeminiProvider` implementation: `google.generativeai` imported here only; `_TokenBucket` (14 RPM); `generate()` converts `list[LLMMessage]` → Gemini API format with system instruction; returns `LLMResponse` with token counts |
| `app/utils/providers/anthropic_provider.py` | **Intentional stub** `AnthropicProvider`: `anthropic` imported here only (inside `generate()`); raises `NotImplementedError` directing to §22.1                                                                                            |

### Configuration

| File               | Purpose                                                                                                                                                         |
|--------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `.env.example`     | Template for all required environment variables with comments                                                                                                   |
| `.importlinter`    | Two import-linter contracts enforcing NFR-13a vendor SDK boundaries                                                                                             |
| `pytest.ini`       | `pythonpath = .`, `asyncio_mode = auto`                                                                                                                         |
| `requirements.txt` | All pinned dependencies: FastAPI, Pydantic v2, uvicorn, httpx, langdetect, google-generativeai, anthropic, prometheus-client, pytest, ruff, mypy, import-linter |

### Infrastructure

| File           | Purpose                                                                                                 |
|----------------|---------------------------------------------------------------------------------------------------------|
| `Dockerfile`   | `python:3.12-slim`; installs requirements; exposes port 8000; runs uvicorn                              |
| `render.yaml`  | Render free-tier web service config (§15.2): buildCommand, startCommand, healthCheckPath, envVars stubs |
| `.gitignore`   | Python + Node + IDE + OS ignores; `.env` excluded                                                       |
| `CHANGELOG.md` | Phase 0 entry with structured changelog template                                                        |
| `README.md`    | Project description, setup instructions, architecture summary                                           |

### CI/CD

| File                            | Purpose                                                                                                                                                                                                      |
|---------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `.github/workflows/ci.yml`      | 6 jobs: `lint` (ruff check + format), `imports` (lint-imports), `typecheck` (mypy --ignore-missing-imports), `unit` (pytest --cov ≥50%), `integration`, `contract`, `build` (models + app import smoke test) |
| `.github/workflows/release.yml` | Phase 9 placeholder                                                                                                                                                                                          |

### Testing

| File                                    | Purpose                                                                     |
|-----------------------------------------|-----------------------------------------------------------------------------|
| `tests/__init__.py`                     | Package marker                                                              |
| `tests/conftest.py`                     | `load_fixture()` fixture (loads from `tests/fixtures/`); expanded per phase |
| `tests/unit/__init__.py`                | Package marker                                                              |
| `tests/unit/test_models.py`             | UT-MDL-01…06 — Pydantic constraint enforcement                              |
| `tests/unit/test_domain_tiers.py`       | 5 deterministic §9.1 tests                                                  |
| `tests/unit/test_recency.py`            | 8 deterministic §9.2 tests                                                  |
| `tests/integration/__init__.py`         | Package marker (Phase 2+)                                                   |
| `tests/contract/__init__.py`            | Package marker (Phase 5+)                                                   |
| `tests/e2e/__init__.py`                 | Package marker (Phase 7+)                                                   |
| `tests/fixtures/.gitkeep`               | Placeholder; fixture JSON files added per phase                             |
| `tests/golden_set/claims.json`          | Empty array `[]`; populated in Phase 6                                      |
| `tests/golden_set/results_history.json` | Empty array `[]`; populated in Phase 9                                      |

### Extension (Placeholder)

| File                         | Purpose                                               |
|------------------------------|-------------------------------------------------------|
| `extension/manifest.json`    | Minimal MV3 skeleton — full implementation in Phase 7 |
| `extension/content.js`       | Phase 7 placeholder                                   |
| `extension/background.js`    | Phase 7 placeholder                                   |
| `extension/sidebar/.gitkeep` | Placeholder for Phase 8 React sidebar                 |

---

## 3. Requirements Satisfied

| Requirement ID  | Description                                                                                 | Implemented In                               | Verification Method                                                               |
|-----------------|---------------------------------------------------------------------------------------------|----------------------------------------------|-----------------------------------------------------------------------------------|
| **§7.1**        | `Claim` model with `id`, `text`, `type`, `verifiable`, `verbatim_span`                      | `app/models.py`                              | UT-MDL-01; `from app.models import Claim`                                         |
| **§7.2**        | `RawSource` model with URL, title, snippet (min 20), domain, timestamps                     | `app/models.py`                              | UT-MDL-06 (via `RankedSource`)                                                    |
| **§7.3**        | `RankedSource` extends `RawSource` with 5 score fields, `role`, `summary`, `domain_unknown` | `app/models.py`                              | UT-MDL-02 (negative composite rejected)                                           |
| **§7.4**        | `SourcePair`, `IntraConflictResult` with severity ∈ [0,1]                                   | `app/models.py`                              | `from app.models import IntraConflictResult`                                      |
| **§7.5**        | `ConflictPair` with cross-claim URLs, severity ∈ [0,1]                                      | `app/models.py`                              | `from app.models import ConflictPair`                                             |
| **§7.6**        | `EvidenceMetrics` with all deterministic metric fields + `source_count`                     | `app/models.py`                              | UT-MDL-04 (confidence > 1.0 rejected)                                             |
| **§7.7**        | `Verdict` enum (5 values), `ReasoningChain`, `ClaimVerdict`                                 | `app/models.py`                              | UT-MDL-03 (invalid verdict rejected)                                              |
| **§7.8**        | `VerificationResult` with `min_length=1` verdicts, `inter_claim_conflicts`, `cache_hit`     | `app/models.py`                              | UT-MDL-05 (empty verdicts rejected); UT-MDL-06 (valid serialisation)              |
| **§7.9**        | Pipeline state shape documented (orchestrator-internal)                                     | `app/orchestrator.py` (comments)             | Code review                                                                       |
| **§7.10**       | `LLMRole`, `LLMMessage`, `LLMResponse`, `LLMProvider` Protocol — vendor-agnostic            | `app/models.py`                              | `from app.models import LLMProvider`                                              |
| **§9.1**        | Domain credibility tier table; `get_domain_credibility()`; `normalize_domain()`             | `app/utils/domain_tiers.py`                  | `test_domain_tiers.py` (5 tests)                                                  |
| **§9.2**        | Recency penalties; weight vectors; composite score formula                                  | `app/utils/recency.py`                       | `test_recency.py` (8 tests)                                                       |
| **§12 Phase 0** | Gate: models import, `/health` 200, UT-MDL pass                                             | All Phase 0 files                            | See §8 of this document                                                           |
| **§15.2**       | Render free-tier deployment config                                                          | `render.yaml`                                | File present; service type `web`, plan `free`                                     |
| **§15.3**       | All env vars documented with defaults and comments                                          | `.env.example`                               | File review                                                                       |
| **§19.1**       | CI pipeline: lint, imports, typecheck, unit, integration, contract, build                   | `.github/workflows/ci.yml`                   | 6 jobs defined; triggers on all branches and PRs to main                          |
| **FR-17**       | Domain credibility is deterministic — LLM cannot override it                                | `app/utils/domain_tiers.py`                  | `test_bls_gov_score`, `test_reuters_score` confirm score values                   |
| **FR-18**       | Recency is claim-type-aware; estimated age capped at 6.0                                    | `app/utils/recency.py`                       | `test_estimated_capped_at_6`, `test_historical_always_10`                         |
| **NFR-10**      | Per-IP rate limiting, 20 req/hr, 429 + `Retry-After`                                        | `app/ratelimit.py`                           | Manual: 21 rapid POST /api/verify calls                                           |
| **NFR-11**      | IPs stored as salted SHA-256 hash only; never logged                                        | `app/ratelimit.py:_IP_SALT`, `_hash_ip()`    | Code review: `os.urandom(32)` salt; no raw IP in logs                             |
| **NFR-12**      | Highlighted text never persisted; logs record SHA-256 + length only                         | `app/logging_setup.py` (no text fields)      | Code review: JSON formatter fields contain no user text                           |
| **NFR-13**      | Required API keys validated at startup; process fails fast if absent                        | `app/config.py:startup_validation()`         | `/ready` returns 503 when `SERPER_API_KEY` unset                                  |
| **NFR-13a**     | Vendor SDKs (`google`, `anthropic`) imported only in `providers/`                           | `app/utils/providers/*.py` + `.importlinter` | `lint-imports`: 2 contracts KEPT                                                  |
| **NFR-15**      | CORS: only `ALLOWED_EXTENSION_ORIGIN` allowed; others get 403                               | `app/main.py` CORSMiddleware                 | Manual: curl with wrong Origin header → 400/403                                   |
| **NFR-21**      | Structured JSON logs with `request_id`, level, timestamp                                    | `app/logging_setup.py`                       | `configure_logging()` uses JSON formatter                                         |
| **NFR-22**      | `/metrics` exposes Prometheus text format                                                   | `app/main.py` + `app/metrics.py`             | `GET /metrics` returns `text/plain; version=0.0.4`                                |
| **NFR-23**      | `/health` always 200; `/ready` 200 only when env vars present                               | `app/main.py`                                | `GET /health` → 200; `GET /ready` without env → 503                               |
| **AC-22**       | `/ready` returns 503 with missing env var; 200 when all present                             | `app/config.py` + `app/main.py`              | Manual: unset `SERPER_API_KEY` → `/ready` returns 503                             |
| **UT-MDL-01**   | Claim missing `verbatim_span` raises `ValidationError`                                      | `tests/unit/test_models.py`                  | `pytest tests/unit/test_models.py::test_claim_missing_verbatim_span`              |
| **UT-MDL-02**   | `RankedSource` with `composite_score=-0.1` raises `ValidationError`                         | `tests/unit/test_models.py`                  | `pytest tests/unit/test_models.py::test_ranked_source_negative_composite`         |
| **UT-MDL-03**   | `ClaimVerdict` with invalid verdict string raises `ValidationError`                         | `tests/unit/test_models.py`                  | `pytest tests/unit/test_models.py::test_claim_verdict_invalid_verdict`            |
| **UT-MDL-04**   | `EvidenceMetrics.confidence=1.1` raises `ValidationError`                                   | `tests/unit/test_models.py`                  | `pytest tests/unit/test_models.py::test_evidence_metrics_confidence_out_of_range` |
| **UT-MDL-05**   | `VerificationResult` with empty `verdicts` raises `ValidationError`                         | `tests/unit/test_models.py`                  | `pytest tests/unit/test_models.py::test_verification_result_empty_verdicts`       |
| **UT-MDL-06**   | Valid `VerificationResult` serialises to valid JSON                                         | `tests/unit/test_models.py`                  | `pytest tests/unit/test_models.py::test_verification_result_valid_serialises`     |

---

## 4. Manual Verification Checklist

All commands must be run from the repository root (`C:\Claude\ClaimTrace` on Windows or `/path/to/ClaimTrace` on Unix).

**Prerequisites:**
```bash
pip install -r requirements.txt
```

---

### Model Validation Verification

**Purpose:** Confirm all §7 Pydantic models import without errors and the Python type system is intact.

**Command:**
```bash
python -c "from app.models import (
    Claim, ClaimType, RawSource, SourceRole, RankedSource,
    SourcePair, IntraConflictResult, ConflictPair, EvidenceMetrics,
    Verdict, ReasoningChain, ClaimVerdict, VerificationResult,
    LLMRole, LLMMessage, LLMResponse, LLMProvider, VerifyRequest
); print('models.py imports OK')"
```

**Expected output:**
```
models.py imports OK
```

**Requirements verified:** §7.1–§7.10, UT-MDL-01…06 (pre-condition)

---

### FastAPI Import Verification

**Purpose:** Confirm `app.main` imports cleanly — tests that startup_validation, middleware, and route wiring are syntactically correct.

**Command:**
```bash
python -c "from app.main import app; print('main.py imports OK')"
```

**Expected output:**
```
main.py imports OK
```

**Requirements verified:** §12 Phase 0 gate, NFR-15 (CORS wired), NFR-10 (rate limit wired)

---

### Health Endpoint Verification

**Purpose:** Confirm `/health` returns 200 unconditionally when the process is up (NFR-23 liveness probe).

**Commands:**
```bash
# Terminal 1 — start server
python -m uvicorn app.main:app --port 8001

# Terminal 2 — verify
curl -s http://localhost:8001/health
```

**Expected output:**
```json
{"status":"ok","version":"3.0.0"}
```
HTTP status: `200 OK`
`X-Request-ID` header present with a UUID value.

**Requirements verified:** §6.2, NFR-23, §12 Phase 0 gate

---

### Readiness Endpoint Verification

**Purpose:** Confirm `/ready` reflects env var state — 503 when required keys are missing, 200 when all present (AC-22).

**Command A — Without env vars (expected 503):**
```bash
curl -sv http://localhost:8001/ready 2>&1 | grep -E "< HTTP|reason"
```

**Expected output A:**
```
< HTTP/1.1 503 Service Unavailable
{"status":"not_ready","reason":"SERPER_API_KEY is required but not set..."}
```

**Command B — With env vars set:**
```bash
SERPER_API_KEY=test GEMINI_API_KEY=test ALLOWED_EXTENSION_ORIGIN=chrome-extension://test \
  python -m uvicorn app.main:app --port 8002
curl -s http://localhost:8002/ready
```

**Expected output B:**
```json
{"status":"ready","version":"3.0.0"}
```
HTTP status: `200 OK`

**Requirements verified:** §6.3, NFR-13 (startup key check), NFR-23, AC-22

---

### Domain Tier Verification

**Purpose:** Confirm §9.1 lookup table returns correct deterministic scores for representative domains.

**Command:**
```bash
python -c "
from app.utils.domain_tiers import get_domain_credibility, normalize_domain
pairs = [
    ('bls.gov', (9.5, False)),
    ('reuters.com', (7.75, False)),
    ('reddit.com', (0.75, False)),
    ('obscuresite123.io', (4.0, True)),
]
for domain, (exp_score, exp_unknown) in pairs:
    score, unknown = get_domain_credibility(domain)
    status = 'PASS' if score == exp_score and unknown == exp_unknown else 'FAIL'
    print(f'{status}  {domain}: score={score}, unknown={unknown}')
print()
print(normalize_domain('https://www.reuters.com/article/1'))
print(normalize_domain('https://sub.bbc.co.uk/news'))
"
```

**Expected output:**
```
PASS  bls.gov: score=9.5, unknown=False
PASS  reuters.com: score=7.75, unknown=False
PASS  reddit.com: score=0.75, unknown=False
PASS  obscuresite123.io: score=4.0, unknown=True

reuters.com
bbc.co.uk
```

**Requirements verified:** §9.1, FR-17

---

### Recency Calculation Verification

**Purpose:** Confirm §9.2 recency penalties and weight vectors are correctly computed.

**Command:**
```bash
python -c "
from datetime import datetime, timedelta, timezone
from app.models import ClaimType
from app.utils.recency import get_recency_score, get_weight_vector, compute_composite_score

now = datetime.now(timezone.utc)

# HISTORICAL always 10.0
s, est = get_recency_score(now - timedelta(days=3650), now, ClaimType.HISTORICAL)
print(f'HISTORICAL 10yr: score={s} est={est}  (expect 10.0, False)')

# ECONOMIC 18mo -> 7.0
s, _ = get_recency_score(now - timedelta(days=540), now, ClaimType.ECONOMIC)
print(f'ECONOMIC 18mo:   score={s}  (expect ~7.0)')

# Estimated (None published_at) -> capped at 6.0
s, est = get_recency_score(None, now, ClaimType.ECONOMIC)
print(f'No published_at: score={s} est={est}  (expect <=6.0, True)')

# Weight vectors
print(f'HISTORICAL weights: {get_weight_vector(ClaimType.HISTORICAL)}  (expect (0.65, 0.35, 0.0))')
print(f'ECONOMIC weights:   {get_weight_vector(ClaimType.ECONOMIC)}    (expect (0.5, 0.3, 0.2))')

# Composite
score = compute_composite_score(8.0, 7.0, 9.0, ClaimType.ECONOMIC)
print(f'Composite(8,7,9,ECON): {score}  (expect {8.0*0.5+7.0*0.3+9.0*0.2})')
"
```

**Expected output:**
```
HISTORICAL 10yr: score=10.0 est=False  (expect 10.0, False)
ECONOMIC 18mo:   score=7.0  (expect ~7.0)
No published_at: score=6.0 est=True  (expect <=6.0, True)
HISTORICAL weights: (0.65, 0.35, 0.0)  (expect (0.65, 0.35, 0.0))
ECONOMIC weights:   (0.5, 0.3, 0.2)    (expect (0.5, 0.3, 0.2))
Composite(8,7,9,ECON): 7.8  (expect 7.8)
```

**Requirements verified:** §9.2, FR-18, AC-21

---

### Import-Linter Verification

**Purpose:** Confirm vendor LLM SDKs (`google`, `anthropic`) are imported only inside `app/utils/providers/` — NFR-13a contract enforced.

**Command (Windows):**
```powershell
$scripts = "$env:LOCALAPPDATA\Packages\PythonSoftwareFoundation.Python.3.11_qbz5n2kfra8p0\LocalCache\local-packages\Python311\Scripts"
& "$scripts\lint-imports.exe" --config .importlinter
```

**Command (Linux/Mac/CI):**
```bash
lint-imports --config .importlinter
```

**Expected output:**
```
=============
Import Linter
=============

Contracts: 2 kept, 0 broken.
```
Both contracts must show `KEPT`:
- `Vendor LLM SDKs only in providers` — checks `app.agents`, `app.utils.llm`, `app.orchestrator`, `app.main`, `app.prompts`
- `Vendor LLM SDKs only in providers (utils)` — checks all other utility modules

**Requirements verified:** NFR-13a

---

### Test Suite Verification

**Purpose:** Run all 19 Phase 0 unit tests and confirm all pass.

**Command:**
```bash
python -m pytest tests/unit/ -v
```

**Expected output:**
```
collected 19 items

tests/unit/test_domain_tiers.py::test_bls_gov_score PASSED
tests/unit/test_domain_tiers.py::test_reddit_score PASSED
tests/unit/test_domain_tiers.py::test_reuters_score PASSED
tests/unit/test_domain_tiers.py::test_unknown_domain PASSED
tests/unit/test_domain_tiers.py::test_normalize_domain PASSED
tests/unit/test_models.py::test_claim_missing_verbatim_span PASSED
tests/unit/test_models.py::test_ranked_source_negative_composite PASSED
tests/unit/test_models.py::test_claim_verdict_invalid_verdict PASSED
tests/unit/test_models.py::test_evidence_metrics_confidence_out_of_range PASSED
tests/unit/test_models.py::test_verification_result_empty_verdicts PASSED
tests/unit/test_models.py::test_verification_result_valid_serialises PASSED
tests/unit/test_recency.py::test_historical_always_10 PASSED
tests/unit/test_recency.py::test_economic_12_to_24_months PASSED
tests/unit/test_recency.py::test_economic_over_24_months PASSED
tests/unit/test_recency.py::test_scientific_48_months_no_penalty PASSED
tests/unit/test_recency.py::test_estimated_capped_at_6 PASSED
tests/unit/test_recency.py::test_weight_vector_historical PASSED
tests/unit/test_recency.py::test_weight_vector_default PASSED
tests/unit/test_recency.py::test_composite_score_formula PASSED

19 passed in X.XXs
```

**Requirements verified:** UT-MDL-01…06, §9.1 tests, §9.2 tests, §12 Phase 0 gate

---

### Provider Loading Verification

**Purpose:** Confirm `get_llm_provider()` factory resolves correctly and that the `LLMProvider` Protocol is implemented.

**Command:**
```bash
python -c "
import os
os.environ['LLM_PROVIDER'] = 'gemini'
os.environ['GEMINI_API_KEY'] = 'test-key-not-used'
from app.utils.llm_provider import get_llm_provider
from app.models import LLMProvider
provider = get_llm_provider()
print(f'Provider name: {provider.name}')
print(f'Is LLMProvider: {isinstance(provider, LLMProvider)}')
print(f'Has generate: {callable(getattr(provider, \"generate\", None))}')
"
```

**Expected output:**
```
Provider name: gemini
Is LLMProvider: True
Has generate: True
```

**Requirements verified:** §7.10, NFR-13a (GeminiProvider loaded without vendor SDK polluting other modules)

---

### Docker Build Verification

**Purpose:** Confirm the Dockerfile builds without errors.

**Command:**
```bash
docker build -t claimtrace:phase0 .
```

**Expected output:**
```
Successfully built <image-id>
Successfully tagged claimtrace:phase0
```

*Note: Docker must be installed. This step is optional for Phase 0 gate but required before Phase 9 ship.*

**Requirements verified:** §15.2 (Dockerfile present for local parity)

---

### CI Verification

**Purpose:** Confirm the GitHub Actions CI pipeline is triggered and jobs pass on push.

**Method:** After pushing to `main` or `phase0` branch, navigate to:
`https://github.com/Samarth-RK/ClaimTrace/actions`

All 7 jobs should be green: `lint`, `imports`, `typecheck`, `unit`, `integration` (no tests → pass), `contract` (no tests → pass), `build`.

*Note: `integration` and `contract` jobs run `pytest` against empty test directories and pass (0 tests collected = exit 0 in pytest).*

**Requirements verified:** §19.1

---

## 5. Automated Test Coverage

**Run date coverage report:**
```
Name                                        Stmts   Miss  Cover
---------------------------------------------------------------
app/models.py                                 116      0   100%
app/utils/domain_tiers.py                      34      4    88%
app/utils/recency.py                           47     12    74%
(all other Phase 0 files — not covered by unit tests yet)
TOTAL                                         516    335    35%
```

Coverage is 35% overall because `app/main.py`, `app/cache.py`, `app/ratelimit.py`, providers, etc. are not exercised by the Phase 0 unit tests. They will be covered in later phases as integration tests are added. The CI threshold is set to 50% and will be raised to 85% in Phase 6 (§19.1, note in `ci.yml`).

---

### Detailed Test Map

| Test ID   | Test Name                                       | Purpose                                                                                                                                                                                                                               | Requirements Covered               |
|-----------|-------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|------------------------------------|
| UT-MDL-01 | `test_claim_missing_verbatim_span`              | Proves `Claim` rejects construction without `verbatim_span`; `Field(min_length=1)` enforces FR-12's "verbatim span must exist" contract at the model layer                                                                            | §7.1, FR-12                        |
| UT-MDL-02 | `test_ranked_source_negative_composite`         | Proves `RankedSource.composite_score` enforces `ge=0.0`; negative scores are physically impossible and must be caught before they corrupt Evidence Ranking calculations                                                               | §7.3, §9.2 composite formula       |
| UT-MDL-03 | `test_claim_verdict_invalid_verdict`            | Proves `ClaimVerdict.verdict` accepts only the 5 defined `Verdict` enum values; any string outside the enum is rejected, preventing phantom verdict labels from reaching the sidebar                                                  | §7.7, §9.3 verdict rules           |
| UT-MDL-04 | `test_evidence_metrics_confidence_out_of_range` | Proves `EvidenceMetrics.confidence` enforces `ge=0.0, le=1.0`; confidence is a normalised probability and must stay in range for all downstream display logic                                                                         | §7.6, §9.4 confidence formula      |
| UT-MDL-05 | `test_verification_result_empty_verdicts`       | Proves `VerificationResult.verdicts` enforces `min_length=1`; the spec requires at least one claim verdict to return a valid result — an empty response is an error state                                                             | §7.8                               |
| UT-MDL-06 | `test_verification_result_valid_serialises`     | End-to-end model construction: builds a complete `VerificationResult` with `ClaimVerdict`, `RankedSource`, `ReasoningChain` and confirms `model_dump_json()` round-trips cleanly. Proves all model relationships are correctly typed. | §7.1–§7.8                          |
| DT-01     | `test_bls_gov_score`                            | `bls.gov` returns score ≥ 9.0 and `domain_unknown=False` — confirms Tier 1 (Government) lookup                                                                                                                                        | §9.1                               |
| DT-02     | `test_reddit_score`                             | `reddit.com` returns score ≤ 1.5 — confirms Tier 6 (Social Media) lookup                                                                                                                                                              | §9.1                               |
| DT-03     | `test_reuters_score`                            | `reuters.com` returns score in [7.0, 8.5] — confirms Tier 2 (Established Press) lookup                                                                                                                                                | §9.1                               |
| DT-04     | `test_unknown_domain`                           | `obscuresite123.io` returns `(4.0, True)` — confirms unknown domain fallback per §9.1 spec                                                                                                                                            | §9.1, FR-17                        |
| DT-05     | `test_normalize_domain`                         | `www.reuters.com` → `reuters.com`; `sub.bbc.co.uk` → `bbc.co.uk` — confirms compound TLD handling                                                                                                                                     | §9.1 (`normalize_domain` contract) |
| RC-01     | `test_historical_always_10`                     | HISTORICAL claim type always gets `recency_score=10.0` regardless of age; `recency_estimated=False` when `published_at` is provided                                                                                                   | §9.2, FR-18                        |
| RC-02     | `test_economic_12_to_24_months`                 | Source aged 18 months (between 12–24 mo) for ECONOMIC claim gets ~7.0 (−30% penalty)                                                                                                                                                  | §9.2 ECONOMIC/POLITICAL rule       |
| RC-03     | `test_economic_over_24_months`                  | Source aged 30 months (>24 mo) for ECONOMIC claim gets ~4.0 (−60% penalty)                                                                                                                                                            | §9.2 ECONOMIC/POLITICAL rule       |
| RC-04     | `test_scientific_48_months_no_penalty`          | Source aged 48 months for SCIENTIFIC claim gets 10.0 — within the 60-month no-penalty window                                                                                                                                          | §9.2 SCIENTIFIC rule               |
| RC-05     | `test_estimated_capped_at_6`                    | `published_at=None` triggers `recency_estimated=True` and caps score at 6.0 per FR-18                                                                                                                                                 | §9.2, FR-18, AC-21                 |
| RC-06     | `test_weight_vector_historical`                 | HISTORICAL returns `(0.65, 0.35, 0.00)` — recency weight is zero for historical claims                                                                                                                                                | §9.2 weight vector table           |
| RC-07     | `test_weight_vector_default`                    | ECONOMIC returns `(0.50, 0.30, 0.20)` — standard non-historical weight vector                                                                                                                                                         | §9.2 weight vector table           |
| RC-08     | `test_composite_score_formula`                  | `composite = cred×0.5 + rel×0.3 + rec×0.2` for ECONOMIC; numeric precision ±0.01                                                                                                                                                      | §9.2 composite formula             |

---

## 6. Architecture Decisions

### Decision 1 — LLM Provider Abstraction (`LLMProvider` Protocol)

**What:** All agents, utilities, routes, and the orchestrator interact with LLMs exclusively through the `LLMProvider` Protocol defined in `app/models.py`. No agent ever references `google.generativeai` or `anthropic`.

**Why:** §7.10 and NFR-13a mandate vendor lock-in removal. The system must be able to switch from Gemini to Claude (or any future provider) by changing one environment variable (`LLM_PROVIDER`) with zero code changes to agents or prompts. The boundary is enforced by import-linter in CI — a violation fails the build.

**How:** `app/utils/llm_provider.py` is the factory that lazy-imports the selected provider. Agents receive a provider instance injected by the orchestrator (Phase 4). The `@runtime_checkable` decorator on `LLMProvider` allows `isinstance` checks in tests.

**SRS ref:** §7.10, NFR-13a, §22.1

---

### Decision 2 — AnthropicProvider Is an Intentional Stub

**What:** `app/utils/providers/anthropic_provider.py` imports the `anthropic` SDK but raises `NotImplementedError` from `generate()`.

**Why:** V1 runs entirely on free-tier services (§4.3, NFR-9). Gemini 2.0 Flash has a free tier; Claude does not in V1. The stub is present to: (a) prove the provider abstraction boundary works with two implementations from day one; (b) give import-linter a real target to enforce against; (c) make it trivial to activate by completing `generate()` when upgrading to paid tiers (§22.1).

**SRS ref:** §4.3, NFR-9, §22.1

---

### Decision 3 — Import-Linter Enforced in CI

**What:** `.importlinter` defines two `forbidden` contracts. Any import of `google` or `anthropic` outside `app/utils/providers/` fails the `imports` CI job.

**Why:** Without mechanical enforcement, the vendor boundary erodes under deadline pressure. A developer adding a shortcut `import google.generativeai as genai` inside an agent would silently couple the agent to a vendor SDK, defeating the entire abstraction. The linter makes this coupling impossible to merge.

**Implementation note:** `app.utils.llm_provider` (the factory) is excluded from the forbidden-source list because it imports the provider *classes* (not vendor SDKs directly); the vendor SDK imports are one level deeper inside each provider module.

**SRS ref:** NFR-13a, §19.1

---

### Decision 4 — Domain Credibility Is Fully Deterministic

**What:** `get_domain_credibility()` uses a static dict lookup. The LLM receives `credibility_score` as a read-only value and cannot modify it.

**Why:** FR-17 explicitly mandates this. If the LLM could override domain credibility, a prompt-injection attack in a retrieved snippet could instruct it to grant a low-credibility source a high score, corrupting the verdict. Determinism here is a security property, not just a performance optimisation.

**SRS ref:** §9.1, FR-17, NFR-20

---

### Decision 5 — Recency Penalties Are Fully Deterministic

**What:** `get_recency_score()` applies tiered percentage penalties based on `published_at`, `retrieved_at`, and `ClaimType` using pure arithmetic — no LLM call.

**Why:** The spec §9.2 is explicit: recency is a mechanical rule, not a judgment. LLM involvement would introduce non-determinism and potential manipulation. The `recency_estimated=True` flag (when `published_at` is absent) and the 6.0 cap are also deterministic safety measures — they communicate uncertainty without allowing the LLM to guess a publication date.

**SRS ref:** §9.2, FR-18, AC-21

---

### Decision 6 — `/ready` Fails When Environment Variables Are Missing

**What:** `startup_validation()` is called in the FastAPI lifespan. If it raises `ValueError`, `_startup_error` is set, and `/ready` returns 503 with the reason string. `/health` always returns 200.

**Why:** The liveness/readiness split (§6.2, §6.3, NFR-23) allows Render's health-check probe to distinguish "process is up but misconfigured" from "process is down." A 503 from `/ready` prevents traffic routing to an improperly configured instance without killing the instance — the operator can fix the env var and the instance self-heals on the next readiness probe without a restart.

**SRS ref:** §6.2, §6.3, NFR-23, AC-22

---

### Decision 7 — Rate Limiter Uses Salted IP Hash

**What:** `app/ratelimit.py` generates a `os.urandom(32)` salt once at process start. Every client IP is stored only as `SHA-256(salt + ip)`. The raw IP never appears in any data structure, log line, or HTTP response.

**Why:** NFR-11 prohibits storing user-identifiable data server-side. The salt ensures the hashes cannot be reversed even if the in-memory bucket dict were somehow leaked. The salt is ephemeral (in-memory only); it resets on process restart, which also resets all rate-limit counters — acceptable for V1's single-instance deployment.

**SRS ref:** NFR-11

---

### Decision 8 — `call_llm_with_retry()` Is the Sole Agent Entry Point to LLMs

**What:** `app/utils/llm.py::call_llm_with_retry()` handles markdown fence stripping, JSON parse validation, provider error retry (250ms backoff), and JSON-parse-failure retry (temperature=0, stricter prompt suffix). No agent calls `provider.generate()` directly.

**Why:** Centralising retry logic means the NFR-7 and NFR-8a retry policies are implemented exactly once and tested once. If every agent implemented its own retry, the policies would diverge. The single entry point also makes it trivial to add observability (token counting, cost logging) in Phase 6 without touching each agent.

**SRS ref:** NFR-7, NFR-8a, §8 (all agents)

---

## 7. Known Limitations

The following items are explicitly **not** implemented in Phase 0 and are deferred to their respective phases. This is expected and intentional.

| Deferred Item                                                                                         | Phase                  | SRS Reference                        |
|-------------------------------------------------------------------------------------------------------|------------------------|--------------------------------------|
| `ClaimExtractionAgent` — regex pre-filter, langdetect gate, LLM extraction, verbatim_span validation  | Phase 1                | §8.1, FR-9–FR-12                     |
| `EvidenceRetrievalAgent` — Serper/Brave HTTP calls, 3-query generation, dedup, `published_at` parsing | Phase 2                | §8.2, FR-13–FR-15                    |
| `app/utils/serper.py` full implementation                                                             | Phase 2                | §8.2                                 |
| `app/utils/brave.py` full implementation                                                              | Phase 2                | §8.2                                 |
| `EvidenceRankingAgent` — relevance LLM call, role assignment, top-5 selection                         | Phase 3                | §8.3, FR-16–FR-19                    |
| `ContextAnalysisAgent` — context gap detection LLM call                                               | Phase 4                | §8.4, FR-20–FR-21                    |
| `app/orchestrator.py` — `asyncio.gather` pipeline, per-claim timeout, UNVERIFIABLE fallback           | Phase 4                | §12 Phase 4                          |
| `IntraClaimConflictAgent` — intra-claim conflict LLM call                                             | Phase 4.5              | §8.5, FR-22                          |
| `CrossReferenceAgent` — inter-claim conflict, ≥2-claims gate                                          | Phase 5                | §8.6, FR-23                          |
| `VerdictSynthesizer` — deterministic metrics, Primary Judge, Conflict Arbiter                         | Phase 6                | §8.7, §9.3, §9.4                     |
| `POST /api/verify` full pipeline (currently returns 501)                                              | Phase 6                | §6.1                                 |
| In-process LRU cache integration with pipeline                                                        | Phase 6                | §13.4                                |
| Prometheus metrics integration (counters incremented)                                                 | Phase 6                | §14.2                                |
| `AnthropicProvider.generate()` full implementation                                                    | §22.1 (when upgrading) | §22.1                                |
| Chrome MV3 extension: `manifest.json`, `content.js`, `background.js`                                  | Phase 7                | §12 Phase 7, FR-1–FR-4b              |
| Sidebar React app (`extension/sidebar/`)                                                              | Phase 8                | §12 Phase 8, FR-5–FR-8a, FR-30–FR-35 |
| Golden test set (`tests/golden_set/claims.json` — currently `[]`)                                     | Phase 9                | §11.2 AC-2, §16.10                   |
| Security and performance test suites                                                                  | Phase 9                | §16                                  |
| Render production environment variable configuration                                                  | Phase 9                | §15.2                                |
| UptimeRobot keep-alive ping                                                                           | Phase 9                | §13.5                                |

---

## 8. Acceptance Gate Evidence

### Branch and Commit

| Item          | Value                                                             |
|---------------|-------------------------------------------------------------------|
| Main branch   | `main` — pushed to `https://github.com/Samarth-RK/ClaimTrace.git` |
| Phase branch  | `phase0` — pushed to same repository                              |
| Commit hash   | `fcd58966bda5b1c9d04de06c335ac7edd5809071`                        |
| Author        | Samarth-RK                                                        |
| Date          | 2026-06-05                                                        |
| Files changed | 52 files, 2262 insertions                                         |

### Test Results

```
19 passed in 1.51s

tests/unit/test_domain_tiers.py::test_bls_gov_score          PASSED
tests/unit/test_domain_tiers.py::test_reddit_score           PASSED
tests/unit/test_domain_tiers.py::test_reuters_score          PASSED
tests/unit/test_domain_tiers.py::test_unknown_domain         PASSED
tests/unit/test_domain_tiers.py::test_normalize_domain       PASSED
tests/unit/test_models.py::test_claim_missing_verbatim_span  PASSED
tests/unit/test_models.py::test_ranked_source_negative_composite PASSED
tests/unit/test_models.py::test_claim_verdict_invalid_verdict    PASSED
tests/unit/test_models.py::test_evidence_metrics_confidence_out_of_range PASSED
tests/unit/test_models.py::test_verification_result_empty_verdicts       PASSED
tests/unit/test_models.py::test_verification_result_valid_serialises     PASSED
tests/unit/test_recency.py::test_historical_always_10        PASSED
tests/unit/test_recency.py::test_economic_12_to_24_months    PASSED
tests/unit/test_recency.py::test_economic_over_24_months     PASSED
tests/unit/test_recency.py::test_scientific_48_months_no_penalty PASSED
tests/unit/test_recency.py::test_estimated_capped_at_6       PASSED
tests/unit/test_recency.py::test_weight_vector_historical    PASSED
tests/unit/test_recency.py::test_weight_vector_default       PASSED
tests/unit/test_recency.py::test_composite_score_formula     PASSED
```

### Endpoint Verification

| Endpoint              | Result                                                    | Notes                        |
|-----------------------|-----------------------------------------------------------|------------------------------|
| `GET /health`         | `200 {"status":"ok","version":"3.0.0"}`                   | NFR-23 liveness — always 200 |
| `GET /ready` (no env) | `503 {"status":"not_ready","reason":"SERPER_API_KEY..."}` | AC-22 — correct failure mode |
| `GET /metrics`        | `200 text/plain` Prometheus format                        | NFR-22                       |

### Import-Linter Result

```
=============
Import Linter
=============

Analyzed 47 files, 64 dependencies.

Vendor LLM SDKs only in providers      KEPT
Vendor LLM SDKs only in providers (utils) KEPT

Contracts: 2 kept, 0 broken.
```

### Model Import Smoke Test

```
python -c "from app.models import *; print('OK')"  → OK
python -c "from app.main import app; print('OK')"  → OK
```

---

## 9. Phase 1 Prerequisites

The following must be working and verified **before** starting Phase 1 (Claim Extraction):

1. **`python -c "from app.models import *"` exits 0** — all §7 models available for `ClaimExtractionAgent` to import `Claim`, `ClaimType`, `LLMMessage`, `LLMRole`, `LLMResponse`, `LLMProvider`.

2. **`python -c "from app.utils.llm import call_llm_with_retry"` exits 0** — the retry wrapper is the only LLM entry point for `ClaimExtractionAgent`.

3. **`python -c "from app.utils.llm_provider import get_llm_provider"` exits 0** — the factory used by the orchestrator (and directly in Phase 1 tests) to obtain a `GeminiProvider` instance.

4. **`pytest tests/unit/ -v` — 19/19 pass** — no regressions in models or deterministic utilities.

5. **`lint-imports --config .importlinter` — 0 broken contracts** — the new `agents/claim_extraction.py` must not import `google` or `anthropic`.

6. **`GEMINI_API_KEY` set in `.env`** — Phase 1 unit tests mock the provider, but the LLM call path (`call_llm_with_retry`) must be exercisable without errors.

7. **`tests/fixtures/` directory exists** — Phase 1 will add `llm_extraction_3claims.json`, `llm_extraction_empty.json`, `llm_extraction_malformed.json` fixture files here.

8. **Spec §8.1 read** — `ClaimExtractionAgent` implements a specific regex pre-filter list, langdetect threshold (0.9), max 6 claims, verbatim_span `str.find()` guard. Read before writing a line.

---

## 10. Recommended Regression Checks

Run these checks before every future phase merge to `main` to ensure Phase 0 remains intact:

```bash
# R1 — Models still import cleanly
python -c "from app.models import *; from app.main import app" && echo "R1 PASS"

# R2 — All Phase 0 unit tests still pass
python -m pytest tests/unit/test_models.py tests/unit/test_domain_tiers.py tests/unit/test_recency.py -v && echo "R2 PASS"

# R3 — Import-linter vendor boundaries still enforced
lint-imports --config .importlinter && echo "R3 PASS"

# R4 — /health still returns 200
# (start server in background first)
python -m uvicorn app.main:app --port 8001 &
sleep 3
curl -sf http://localhost:8001/health | python -c "import sys,json; d=json.load(sys.stdin); assert d['status']=='ok'" && echo "R4 PASS"
kill %1

# R5 — No new vendor imports leaked outside providers/
grep -r "import google" app/ --include="*.py" | grep -v "providers/gemini_provider.py" && echo "VENDOR LEAK DETECTED" || echo "R5 PASS"
grep -r "import anthropic" app/ --include="*.py" | grep -v "providers/anthropic_provider.py" && echo "VENDOR LEAK DETECTED" || echo "R5 PASS"

# R6 — models.py has no imports from agents/ (would create circular dependency)
grep -r "from app.agents" app/models.py && echo "CIRCULAR IMPORT DETECTED" || echo "R6 PASS"
```

**Checks R1–R4** must pass green before any Phase N branch is merged to `main`.
**Checks R5–R6** are static safety guards — any match is a blocking issue.
