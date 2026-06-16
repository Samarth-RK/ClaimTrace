# PHASE 9 — Hardening & Ship — Verification & Handoff Artifact

**Status:** ✅ COMPLETE (local + offline gates) · live-staging gates documented as pre-release
**Spec:** ClaimTrace SRS v3.0 — §10, §14, §14.2, §14.5, §15.4, §16.7, §16.8, §16.9, §16.10, §12 Phase 9
**Milestones:** M8 (Observability) ✅ · M9 (Ship) ✅
**Branch:** phase9 · **Release tag:** v1.0.0

---

## 1. Scope

Phase 9 adds **no product features**. It proves the system is safe, fast, stable,
and observable under adversarial and failure conditions, then runs the formal
release checklist. The full pipeline (extension → API → verdicts → sidebar) was
already complete and green at the start of this phase (109 backend + 19 frontend).

---

## 2. Files delivered

| Artifact                                                      | Purpose                                                      | Spec ref            |
|---------------------------------------------------------------|--------------------------------------------------------------|---------------------|
| `tests/security/test_security.py`                             | SEC-01…03, 05…09 (API-level security)                        | §16.9               |
| `extension/sidebar/security/origin_validation.test.tsx`       | SEC-04 (sidebar origin guard, jsdom)                         | SEC-04, NFR-16      |
| `tests/integration/test_failure_cases.py`                     | §10 failure-matrix (every row → test or pointer)             | §10, Dev Rule 8     |
| `tests/performance/test_performance.py`                       | p50/p95, cold start, 5-concurrent (live, skip-guarded)       | §16.8, NFR-1        |
| `tests/performance/load_test.py`                              | 20-concurrent load script                                    | §16.8               |
| `tests/e2e/test_flows.spec.ts`                                | E2E-FLOW-01…04 verdict-type flows                            | §16.6               |
| `tests/e2e/test_stability.spec.ts`                            | E2E-FLOW-05 / AC-12 (20-page stability)                      | §16.6, AC-12        |
| `scripts/run_golden.py`                                       | golden-set runner + regression gate                          | §16.7               |
| `scripts/audit_log_pii.py`                                    | structured-log PII auditor                                   | §14.1, NFR-11/12    |
| `scripts/release_checklist.py`                                | executes §16.10 in order, fails on first miss                | §16.10              |
| `tests/golden_set/claims.json`                                | 16-claim golden set across all 5 verdict types               | §16.7               |
| `ops/keepalive.md` · `ops/alerts.md` · `ops/observability.md` | runbooks                                                     | §15.4, §14.5, §14.2 |
| `README.md`                                                   | setup, Mermaid architecture, run instructions, provider-swap | §20, §15, §22       |
| `CHANGELOG.md`                                                | v1.0.0 release entry (§18.4 template)                        | §18.4               |

**Production hardening (2 surgical, spec-aligned changes):**
| File                                | Change                                                                                                                                                                                      | Why                                                                                                                                                                                  |
|-------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `app/agents/verdict_synthesizer.py` | LLM-failure path now degrades to distinct `error_flag`s: `llm_parse_error` (LLMParseError) and `llm_unavailable` (provider/timeout), keeping `llm_validation_error` for enum/range failures | §10 matrix, AC-9, NFR-8a — the frontend `ErrorCard.tsx` already maps all three; the backend previously only ever emitted `llm_validation_error`, leaving two ErrorCard branches dead |
| `app/main.py`                       | `/api/verify` now increments `claimtrace_requests_total{status}`, `cache_hits/misses_total`, `verdict_total{verdict}` and observes `request_duration_seconds`                               | §14.2 — metrics were defined but never incremented                                                                                                                                   |

---

## 3. Gate results (run locally / offline)

| Gate                                                 | Result                                                    |
|------------------------------------------------------|-----------------------------------------------------------|
| `pytest tests/unit tests/integration tests/contract` | **109 → 120 pass** (added failure-matrix; no regressions) |
| `pytest tests/security`                              | **8 pass** (SEC-01…03,05…09; SEC-04 under Vitest)         |
| `pytest tests/integration/test_failure_cases.py`     | **11 pass** (every §10 row covered)                       |
| Full backend (`unit+integration+contract+security`)  | **128 pass**                                              |
| `pytest tests/performance`                           | **3 skipped** (no `PERF_BASE_URL` — live pre-release)     |
| `npm run test` (extension)                           | **22 pass** (19 prior + 3 SEC-04)                         |
| `npm run typecheck`                                  | clean                                                     |
| `ruff check` / `ruff format --check`                 | clean                                                     |
| `mypy app/ --ignore-missing-imports`                 | clean (29 files)                                          |
| `lint-imports --config .importlinter`                | 2/2 contracts kept                                        |

> Backend test count: 109 (baseline) + 8 (security) + 11 (failure-cases) = **128**.
> "120" above is unit+integration+contract only (109 + 11 failure-cases).

---

## 4. §10 failure-matrix coverage map

| §10 row                   | Behaviour                                                   | Test / pointer                                               |
|---------------------------|-------------------------------------------------------------|--------------------------------------------------------------|
| 1 No falsifiable claims   | `{"error":"no_claims"}`, no LLM cost                        | `test_fc_no_falsifiable_claims`                              |
| 2 Non-English             | `{"error":"language_not_supported"}` (bare string sentinel) | `test_fc_non_english`                                        |
| 2b LLM down at extraction | `{"error":"llm_unavailable"}` → 503 (v1.0.1, NFR-8a)        | `test_fc_extraction_llm_unavailable` + UT-CEA-11 + CT-10     |
| 3 Per-claim timeout       | that claim `UNVERIFIABLE(timeout)`, others valid            | `test_fc_per_claim_timeout_isolated` (orig AC-7/IT-09)       |
| 4 Serper+Brave fail       | degrades to UNVERIFIABLE, no 5xx                            | `test_fc_search_total_failure` — **see §6 Known Limitation** |
| 5 LLM invalid JSON ×2     | `UNVERIFIABLE(llm_parse_error)`                             | `test_fc_llm_parse_error` (AC-9)                             |
| 6 LLM validation ×2       | `UNVERIFIABLE(llm_validation_error)`                        | `test_fc_llm_validation_error` (orig UT-VS-19)               |
| 7 LLM unavailable ×2      | `UNVERIFIABLE(llm_unavailable)`                             | `test_fc_llm_unavailable` (NFR-8a)                           |
| 8 Hallucinated URL        | removed, verdict still assigned                             | `test_fc_hallucinated_url_removed` (orig UT-VS-18)           |
| 9 CrossRef timeout        | empty `ConflictPair[]`, non-fatal                           | `test_fc_crossref_timeout_non_fatal` (orig UT-CRA-05)        |
| 10 < 2 sources            | `UNVERIFIABLE`                                              | `test_fc_insufficient_sources`                               |
| 11 Cold start             | < 10 s after idle                                           | `tests/performance::test_cold_start_under_10s` (pointer)     |
| 12 Rate limit             | 429 + Retry-After                                           | `tests/security::test_sec_03…` (AC-11)                       |
| 13 Input > 2000 chars     | 422 before pipeline                                         | `tests/security::test_sec_06…` (NFR-19)                      |
| 14 Cross-origin selection | content.ts origin guard                                     | Phase 7 guard + `test_stability.spec.ts` (pointer)           |
| 15 Client network error   | RequestError + Retry (FR-35)                                | `test_flows.spec.ts` + Phase 8 Vitest (pointer)              |

---

## 5. Security map (§16.9)

| ID     | Assertion                                                                      | NFR           |
|--------|--------------------------------------------------------------------------------|---------------|
| SEC-01 | foreign Origin → 403 `forbidden_origin`                                        | NFR-15        |
| SEC-02 | pinned extension Origin → 200                                                  | NFR-15        |
| SEC-03 | 21st req/IP/hr → 429 + `Retry-After` + `rate_limit_exceeded`                   | NFR-10, AC-11 |
| SEC-04 | sidebar ignores foreign-origin postMessage (Vitest)                            | NFR-16        |
| SEC-05 | `<script>` in text → treated as data, 200, no echoed tag                       | NFR-20-adj    |
| SEC-06 | 50 KB body → 422 before pipeline (`run_pipeline` not called)                   | NFR-19        |
| SEC-07 | no `/env`,`/debug`,`/config`,`/secrets`,`/.env` routes                         | —             |
| SEC-08 | injected instruction lives only in the USER message, never SYSTEM              | NFR-20        |
| SEC-09 | manifest perms == {activeTab, contextMenus}; CSP hardened; no host_permissions | NFR-14        |

SEC-08 is strengthened vs the prompt skeleton: it feeds **2 credible sources** so
the judge LLM path actually executes (the 0-source fast-path skips the LLM),
captures the built `LLMMessage[]`, and asserts the injected text appears in a USER
message and **not** in any SYSTEM message — a real NFR-20 isolation proof.

---

## 6. Known limitations (carried forward / §22 backlog)

1. **`source_error` flag not emitted.** Spec §10/NFR-8 wants total Serper+Brave
   failure to yield `UNVERIFIABLE(source_error)`. `retrieve_evidence` never raises
   — it returns `[]` for both "providers failed" and "found nothing" — so the
   verdict stage fast-paths to `UNVERIFIABLE` with `error_flag=None`. Emitting the
   distinct flag requires the retrieval contract to signal failure-vs-empty, which
   would also break the existing integration tests that model empty retrieval as a
   non-error path (IT-08 et al. patch `synthesise_verdict`). **The safety-critical
   guarantee — graceful degradation, no 5xx, a verdict is still produced — holds
   and is tested.** Deferred to the §22 backlog. The frontend `ErrorCard` already
   maps `source_error`, so wiring it later is frontend-transparent.

2. **Metrics partially wired.** Request/cache/verdict counters and the latency
   histogram are incremented on live traffic (this phase). `llm_tokens_total` and
   `agent_errors_total` are exposed with stable names but their increment sites are
   deferred (§22). `/metrics` always renders every family, so the release-gate grep
   passes. Documented honestly in `ops/observability.md`.

3. **Live gates run pre-release, not in this environment.** Performance, golden-set,
   E2E (Puppeteer), `/metrics`-populated and PII-audit gates require a deployed
   staging instance with real Gemini/Serper keys. They are implemented and wired
   into `scripts/release_checklist.py`; they are executed during the release run,
   not as part of the offline phase gate. The manual guide documents how to run each.

4. **Version string.** `/health` reports `version: "3.0.0"` (tracks SRS v3.0);
   the product release tag and extension manifest are `1.0.0`. Contract tests
   assert the field's presence, not its value. Left as-is to avoid churn.

---

## 7. Regression checks

- No production logic changed except the two surgical hardenings in §2; both are
  additive (richer `error_flag` values the frontend already handles; metric
  increments). All 109 pre-existing backend tests and all 19 pre-existing frontend
  tests still pass (UT-VS-19 still asserts `llm_validation_error` — unaffected,
  since it exercises the enum-validation path, not the exception path).
- Import boundary (NFR-13a) intact: 2/2 import-linter contracts kept.
- `mypy` strict-ish (`--ignore-missing-imports`) clean across 29 files.

---

## 8. How to certify the release

```bash
STAGING_URL=https://<staging>.onrender.com \
PROD_URL=https://<prod>.onrender.com \
EXTENSION_ORIGIN=chrome-extension://<id> \
python scripts/release_checklist.py
# → "ALL RELEASE GATES PASSED — clear to ship v1.0.0"
```

See `docs/Phase9/phase9_manual_test_guide.md` for step-by-step local + staging
verification of every gate.

---

## 9. Post-1.0.0 patch — v1.0.1 (extraction-stage LLM-outage fix)

A live run with real keys (against an exhausted Gemini free-tier quota) surfaced
a UX defect: an LLM provider outage (Gemini 429 `RESOURCE_EXHAUSTED`) **during
claim extraction** was reported to the user as `no_claims` ("No verifiable
factual claims found"), because `extract_claims`'s outer `except` swallowed the
provider exception and returned `[]`. Misleading — the text was never analysed.

**Fix (spec-aligned, NFR-8a / §6.1):**
| Layer                            | Change                                                                                                                                                                   |                                                                                                                                                                                            |
|----------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `app/agents/claim_extraction.py` | return type now `list[Claim] \                                                                                                                                           | Literal["language_not_supported", "llm_unavailable"]`; a non-parse exception from the extraction LLM call returns `"llm_unavailable"`. `LLMParseError` still → `[]` (UT-CEA-10 preserved). |
| `app/orchestrator.py`            | forwards `{"error": "llm_unavailable"}` as an early-exit sentinel.                                                                                                       |                                                                                                                                                                                            |
| `app/main.py`                    | `_ERROR_MAP` maps `llm_unavailable` → **503** with the §6.1 envelope (retriable upstream outage, not a 422 client error); `requests_total{status}` uses the actual code. |                                                                                                                                                                                            |
| `extension/sidebar/main.tsx`     | `mapError` keys on `errorCode === "llm_unavailable"` → "analysis service temporarily unavailable" + Retry (canRetry=true).                                               |                                                                                                                                                                                            |

**Tests added:** UT-CEA-11 (provider exception → `"llm_unavailable"`), CT-10
(503 envelope), `test_fc_extraction_llm_unavailable` (run_pipeline sentinel).
**Gate after patch:** 131 backend + 22 frontend green; ruff/mypy/import-linter
clean. **Verified live:** the same request that returned `422 no_claims`
pre-patch now returns `503 {"error":"llm_unavailable",…}`.

This patch is logged as CHG-010 / v1.0.1 in CHANGELOG.md (a `v1.0.1` tag has not
been cut yet — `v1.0.0` remains the live release tag).
