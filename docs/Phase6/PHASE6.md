# ClaimTrace — Phase 6 Verification and Audit Artifact

**Phase:** 6 — Verdict Synthesis + Full API
**Status:** COMPLETE (with documented open items — see §11)
**Spec version:** ClaimTrace SRS v3.0
**Relevant spec sections:** §6.1–§6.4, §7.6, §7.7, §7.8, §8.7, §9.3, §9.4, §13.2 (latency ladder), §13.4 (cache), FR-24…FR-29, NFR-4, NFR-10, NFR-11, NFR-15
**Gate tests:** UT-VS-01…19, IT-08, IT-11, CT-01…07
**Branch:** phase6
**Commit:** `52b9317` (implementation); `cache_hit` fix + CT-07 + this audit folded into the audit commit

---

## 1. Scope

Phase 6 delivers the **VerdictSynthesizer** — the sixth and final agent — plus the
fully-wired `POST /api/verify` endpoint. This is the first phase where the entire
backend pipeline runs end to end and returns a real `VerificationResult`.

The VerdictSynthesizer is a **three-step hybrid judge** (§8.7):

1. **Deterministic metric computation** (no LLM) — builds `EvidenceMetrics` from the
   top-n ranked sources.
2. **Primary LLM Judge** — advisory verdict + reasoning (temperature 0, 2 s hard cap).
3. **Conflict Arbiter** (2nd LLM, conditional) — fires only when
   `intra_conflict_severity ≥ 0.5` OR any `ConflictPair.severity ≥ 0.6` (1.5 s cap).

**The deterministic verdict rules (§9.3) are authoritative.** The Primary Judge's
verdict and confidence are advisory — logged in `step_verdict`, but the emitted verdict
is always the one produced by the deterministic rules. This is the project's settled
stance (Rule 4, §9.3 "Authoritative for all verdict assignment", §9.4 "LLM confidence
advisory only"). See §10 Decision Record.

The API layer wires `POST /api/verify` with the in-process LRU cache (§13.4), the
token-bucket rate limiter (NFR-10), and an origin guard (NFR-15).

---

## 2. Files Delivered

| File                                     | Change       | Purpose                                                                                                                                                                 |
|------------------------------------------|--------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `app/agents/verdict_synthesizer.py`      | **new**      | `synthesise_verdict()` + `build_error_verdict()` — deterministic metrics → §9.3 rules → Primary Judge → conditional Arbiter → all hallucination guards → `ClaimVerdict` |
| `app/orchestrator.py`                    | **modified** | Step 4 verdict synthesis via `asyncio.gather`; `build_error_verdict` for failed claims; `run_pipeline()` now returns `VerificationResult` or a sentinel dict            |
| `app/main.py`                            | **modified** | `POST /api/verify` fully wired (cache → pipeline → sentinel→422 → cache write); `OriginCheckMiddleware`; `cache_hit=true` on cache hits                                 |
| `tests/unit/test_verdict_synthesizer.py` | **new**      | UT-VS-01…19, LLM mocked at agent module path                                                                                                                            |
| `tests/integration/test_pipeline.py`     | **modified** | IT-08, IT-11 added; existing IT cases adapted to the `VerificationResult` / sentinel-dict return shape                                                                  |
| `tests/contract/test_contracts.py`       | **new**      | CT-01…07 (httpx `ASGITransport`)                                                                                                                                        |
| `.importlinter`                          | **modified** | `app.main` removed from the vendor-forbidden source set (the API entry point legitimately calls `get_llm_provider()`)                                                   |
| `CLAUDE.md`                              | **modified** | Phase 6 marked COMPLETE; orchestrator return-shape note; active phase → Phase 7                                                                                         |

No changes to `models.py` were required — `EvidenceMetrics`, `ReasoningChain`,
`ClaimVerdict`, `VerificationResult`, `Verdict` all existed from Phase 0 (§7.6–§7.8).

---

## 3. Architecture

Public entry points:

```python
async def synthesise_verdict(
    claim: Claim,
    ranked_sources: list[RankedSource],
    context_gap: str | None,
    intra_conflict_result: IntraConflictResult,
    cross_conflicts: list[ConflictPair],
    provider: LLMProvider,
) -> ClaimVerdict

def build_error_verdict(claim: Claim, error_flag: str) -> ClaimVerdict
```

`provider` is injected by the orchestrator (same pattern as every prior agent). The
agent never touches `pipeline_state` (Rule 10).

### 3.1 Processing Pipeline (7 internal steps)

```
(claim, ranked_sources, context_gap, intra_conflict_result, cross_conflicts)
  │
  ▼
Step 1: Deterministic metrics (no LLM)                         §8.7 Step 1, §9.4
  n = len(top5);  support/contradiction = count / n if n else 0.0
  context_risk = 1.0 if context_gap else 0.0
  avg_credibility = mean(composite_score)        ← composite, NOT credibility_score
  agreement_factor ∈ {1.0, 0.6, 0.3};  confidence = round(avg_cred/10 × factor, 2)
  → EvidenceMetrics (incl. source_count = n)
  │
  ▼
Step 2: Deterministic verdict rules in priority order (no LLM)        §9.3
  DISPUTED > MISLEADING_CONTEXT > FALSE > VERIFIED > UNVERIFIABLE
  → (deterministic_verdict, rule_string)
  │
  ▼
UNVERIFIABLE fast-path: if n < 2 OR avg_credibility < 4.0 → return now (skip LLM)
  │
  ▼
Step 3: Primary LLM Judge (temp 0, asyncio.timeout(2.0), parse_json)  §8.7 Step 2
  2 attempts: parse → validate Verdict enum → on 2nd failure error_flag set
  │
  ▼
Step 4: Deterministic override                                  §8.7 guard, FR-28
  error_flag → UNVERIFIABLE;  else final = deterministic_verdict (LLM logged if differs)
  │
  ▼
Step 5: Strip hallucinated URLs from reasoning (any URL ∉ top-5)      §8.7 guard
  │
  ▼
Step 6: Conflict Arbiter (conditional, temp 0, asyncio.timeout(1.5))  §8.7 Step 3, FR-27
  trigger: intra ≥ 0.5 OR any cross.severity ≥ 0.6;  arbiter verdict also rule-bound
  → arbiter_note (URL-guarded)
  │
  ▼
Step 7: Build ReasoningChain (8 fields) + ClaimVerdict                §7.7
```

### 3.2 Orchestrator wiring (Step 4 of `run_pipeline`)

After the per-claim `asyncio.gather` and the cross-reference step, the orchestrator
launches one verdict task per claim in parallel:

- failed claim (`error is not None`) → `build_error_verdict()` (UNVERIFIABLE + flag)
- healthy claim → `synthesise_verdict(...)` with the shared `cross_conflicts`

`run_pipeline()` returns `VerificationResult` on success, or a sentinel dict
(`{"error": "language_not_supported"}` / `{"error": "no_claims"}`) on early exit. The
API route converts sentinels to 422.

---

## 4. Deterministic Verdict Rules (§9.3) — implementation trace

| Verdict            | Spec condition                                                                                            | Code (`_apply_verdict_rules`)                         |
|--------------------|-----------------------------------------------------------------------------------------------------------|-------------------------------------------------------|
| DISPUTED           | `intra ≥ 0.5` OR any `ConflictPair.severity ≥ 0.6`                                                        | line 52 ✓                                             |
| MISLEADING_CONTEXT | `context_risk = 1.0` AND NOT(`contradiction ≥ 0.6`)                                                       | `context_risk == 1.0 and contradiction_score < 0.6` ✓ |
| FALSE              | `contradiction ≥ 0.6` AND `support < 0.2` AND `avg_cred ≥ 5.0`                                            | ✓                                                     |
| VERIFIED           | `support ≥ 0.6` AND `contradiction < 0.2` AND `intra < 0.5` AND `context_risk = 0.0` AND `avg_cred ≥ 6.0` | ✓                                                     |
| UNVERIFIABLE       | `source_count < 2` OR `avg_cred < 4.0` OR timeout/error OR LLM validation fail                            | default branch + fast-path + `build_error_verdict` ✓  |

Priority is enforced by evaluation order (DISPUTED checked first, UNVERIFIABLE last).

---

## 5. Hallucination Guards (§8.7) — implementation trace

| Guard                  | Spec                                                       | Implementation                                                                                                   |
|------------------------|------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------|
| Verdict enum           | invalid → retry                                            | `Verdict(data["verdict"])` in 2-attempt loop; 2nd fail → `error_flag="llm_validation_error"`                     |
| Confidence range       | advisory; out-of-range logged                              | LLM confidence parsed, range-checked, **discarded**; `EvidenceMetrics.confidence` is authoritative               |
| Source citation        | URL in reasoning must be in top-5                          | `_remove_hallucinated_urls()` on Primary reasoning **and** arbiter note → `"[source removed]"` + log             |
| Deterministic override | rule wins on conflict, logged                              | Step 4 always emits deterministic verdict; mismatch logged + flagged in `step_verdict` (`[OVERRIDE: LLM was X]`) |
| Retry policy           | 1 retry @ temp 0, stricter prompt; 2nd fail → UNVERIFIABLE | `for attempt in range(2)`; attempt 1 appends a stricter enum directive                                           |

---

## 6. API Contract (§6.1) — implementation trace

| Item                    | Spec §6.1                                                                                                                   | Status                                                             |
|-------------------------|-----------------------------------------------------------------------------------------------------------------------------|--------------------------------------------------------------------|
| 200 body                | `request_id, source_url, claims_processed, verdicts[], inter_claim_conflicts[], pipeline_duration_ms, cache_hit, timestamp` | ✓ matches `VerificationResult`                                     |
| `cache_hit=true` on hit | required                                                                                                                    | ✓ (fixed in this audit — `model_copy(update={"cache_hit": True})`) |
| 422 validation          | sentinel → 422                                                                                                              | ✓ status; **body shape deviates** — see §11.1                      |
| 429 rate limit          | `error, retry_after_seconds, request_id` + `Retry-After` header                                                             | ✓ exact shape (`ratelimit.py`)                                     |
| 403 forbidden origin    | `error, request_id`                                                                                                         | ⚠ `request_id` omitted — see §11.3                                 |
| 500 internal            | `error, detail, request_id`                                                                                                 | ⚠ no custom handler — see §11.2                                    |
| `X-Request-ID` header   | every response                                                                                                              | ✓ via `RequestIDMiddleware` (except 403 — see §11.3)               |
| Origin guard            | reject non-extension origins                                                                                                | ✓ `OriginCheckMiddleware` (dynamic env read)                       |
| Idempotency-Key         | optional secondary cache key                                                                                                | ✗ not implemented — see §11.4                                      |

---

## 7. Test Coverage Map

| Test        | What it proves                                                          | File                          |
|-------------|-------------------------------------------------------------------------|-------------------------------|
| UT-VS-01    | 3 support / 0 contra → support 0.6, contradiction 0.0                   | `test_verdict_synthesizer.py` |
| UT-VS-02    | all agree → agreement_factor 1.0                                        | "                             |
| UT-VS-03    | 1 contra of 5 (0.2 ≤ 0.5) → factor 0.6                                  | "                             |
| UT-VS-04    | majority contra (> 0.5) → factor 0.3                                    | "                             |
| UT-VS-05    | cred 7.5 × 0.6 / 10 → confidence 0.45                                   | "                             |
| UT-VS-06    | context gap → context_risk 1.0                                          | "                             |
| UT-VS-07    | no gap → context_risk 0.0                                               | "                             |
| UT-VS-08…12 | §9.3 rule firing per verdict + priority order                           | "                             |
| UT-VS-13…15 | deterministic override of disagreeing LLM verdict                       | "                             |
| UT-VS-16    | hallucinated URL stripped from reasoning                                | "                             |
| UT-VS-17    | double LLM failure → UNVERIFIABLE(`llm_validation_error`)               | "                             |
| UT-VS-18    | Arbiter triggered on intra ≥ 0.5 / cross ≥ 0.6                          | "                             |
| UT-VS-19    | `build_error_verdict` → UNVERIFIABLE + error_flag                       | "                             |
| IT-08       | full pipeline → `VerificationResult` with verdicts                      | `test_pipeline.py`            |
| IT-11       | per-claim failure isolated as UNVERIFIABLE inside verdicts[]            | "                             |
| CT-01       | `/api/verify` 200 schema matches §6.1                                   | `test_contracts.py`           |
| CT-02       | < 20 char text → 422                                                    | "                             |
| CT-03       | rate limit → 429 + `Retry-After`                                        | "                             |
| CT-04       | non-extension origin → 403                                              | "                             |
| CT-05       | `/health` + `/ready` shapes                                             | "                             |
| CT-06       | OpenAPI schema generated, `/api/verify` present                         | "                             |
| CT-07       | cache hit returns stored result with `cache_hit=true`, pipeline not run | "                             |

> Note: UT-VS test counts per sub-area are illustrative groupings; the file contains
> exactly UT-VS-01…19. Exact assertions live in `tests/unit/test_verdict_synthesizer.py`.

---

## 8. CI / Gate Results (this audit)

```
pytest tests/                       106 passed (then 107 with CT-07)
ruff check app/ tests/              All checks passed!
ruff format --check app/ tests/     49 files already formatted
mypy app/ --ignore-missing-imports  Success: no issues found in 29 source files
lint-imports --config .importlinter Contracts: 2 kept, 0 broken
```

---

## 9. Architecture Decisions (this phase)

1. **`run_pipeline` return shape.** Returns `VerificationResult` on success, sentinel
   dicts on early exit. The route translates sentinels → 422. `pipeline_state` is now
   internal-only. (Recorded in CLAUDE.md.)
2. **`app.main` exempted from the no-vendor import contract.** The API entry point must
   call `get_llm_provider()`; agents/utils/orchestrator/prompts remain enforced.
3. **Verdict synthesis parallelised** across claims with `asyncio.gather` (cross-ref
   runs concurrently with Primary Judges per §13.2).

---

## 10. Decision Record — "LLM verdict is advisory only"

The deterministic §9.3 rules always produce a verdict (including UNVERIFIABLE as the
catch-all default), and that verdict is always the one emitted. Consequently the Primary
Judge's verdict **never** becomes the final verdict on its own — it is logged in
`step_verdict` and used only to detect/record disagreement (`[OVERRIDE: ...]`).

This is consistent with:
- Rule 4 (Deterministic before LLM),
- §9.3 ("Authoritative for all verdict assignment. Where the LLM conflicts, the
  deterministic rule wins"),
- §9.4 ("The LLM confidence field is advisory only"),
- the CLAUDE.md settled decision "Deterministic rule always overrides LLM verdict".

**Implication to be aware of:** the Primary Judge LLM call costs latency/quota but does
not change the verdict. It is retained because (a) the spec mandates the hybrid flow and
the reasoning text, and (b) the override-logging is part of the audit trail. No change
recommended without a spec update.

---

## 11. Open Items / Known Limitations (spec deviations)

These were found during the audit. None blocks Phase 7, but each should be closed in
**Phase 9 (Hardening & Ship)** for full §6.1 conformance. Priority noted.

### 11.1 — 422 body shape (MEDIUM)
Spec §6.1 wants `{ "error": "validation_error", "detail": "...", "request_id": "uuid" }`.
Both Pydantic body-validation errors and the explicit `HTTPException(422, ...)` currently
emit FastAPI's default envelope (`{"detail": ...}`). CT-02 only asserts status 422, so it
passes, but the body is non-conformant. **Fix:** add a `RequestValidationError` handler +
`HTTPException` handler that emit the spec envelope.

### 11.2 — 500 internal_error handler (MEDIUM)
No global exception handler emits `{ "error": "internal_error", "detail": "...",
"request_id": "uuid" }`. The orchestrator isolates per-claim failures, but
`extract_claims` runs **outside** any try/except in `run_pipeline`, so an extraction-layer
exception would surface as FastAPI's default 500. **Fix:** add an `Exception` handler.

### 11.3 — 403 body + header (LOW)
403 returns `{"error": "forbidden_origin"}` with no `request_id`, and no `X-Request-ID`
header. Cause: middleware order — `OriginCheckMiddleware` is outermost and runs **before**
`RequestIDMiddleware` assigns the id. **Fix:** generate/lift the request id earlier (or
fold the origin check into the request-id middleware).

### 11.4 — Idempotency-Key (LOW / deferred)
The optional `Idempotency-Key` secondary cache key (§6.1, §13.4) is not implemented; only
the content-hash key is used. Acceptable for V1; document as deferred.

### 11.5 — `/ready` checks object (LOW)
§6.3 specifies `checks: { env, search, llm }`; the current `/ready` returns only
`status` + `version`. **Fix:** populate the per-dependency checks block.

### 11.6 — ReasoningChain detail (LOW / cosmetic)
`step_retrieval` does not name the provider used (serper|brave) and `step_ranking` does
not list per-source scores/roles, as §7.7 prescribes. The orchestrator does not currently
thread the provider name into `synthesise_verdict`. Cosmetic; audit-trail completeness.

### 11.7 — `error_flag` granularity (LOW)
All Primary-Judge LLM failures map to `llm_validation_error`. §10 distinguishes
`llm_parse_error`, `llm_validation_error`, and `llm_unavailable`. Functionally equivalent
(all → UNVERIFIABLE) but less precise in the audit trail.

### 11.8 — Deprecated Gemini SDK (INFO)
`google.generativeai` emits a `FutureWarning` (package deprecated in favour of
`google.genai`). Confined to `gemini_provider.py`; migration is a future provider-layer
task, invisible to agents thanks to the abstraction.

---

## 12. Regression Checks (must stay green going into Phase 7)

- `pytest tests/` → all green (107).
- Deterministic rule still overrides any disagreeing LLM verdict (UT-VS-13…15).
- `cache_hit=true` only on a hit; `false` on a fresh result (CT-01, CT-07).
- Per-claim failure never produces a non-200 (IT-11, §6.1).
- `synthesise_verdict` never raises to the orchestrator (wrapped in try/except →
  UNVERIFIABLE).
- import-linter: 2 contracts kept, 0 broken.

---

## 13. Readiness Verdict

Phase 6 is **functionally complete and gate-green**: the full pipeline runs end to end,
the six agents are wired, and `POST /api/verify` returns a valid `VerificationResult`.
The open items in §11 are response-envelope/edge-case refinements explicitly in scope for
Phase 9 hardening; none blocks Phase 7 (Chrome Extension Core), which consumes the 200
success body (already conformant). **Cleared to proceed to Phase 7.**
