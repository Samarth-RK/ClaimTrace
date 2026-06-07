# Changelog

All notable changes to ClaimTrace are documented here.

---

## [1.0.1] — unreleased — extraction-stage LLM-outage fix

### CHG-010 · 2026-06-07 · Samarth-RK · Bug fix · Patch · v1.0.1
- **Reason:** A live run surfaced that an LLM provider outage (e.g. Gemini 429
  `RESOURCE_EXHAUSTED`) **during claim extraction** was reported to the user as
  `no_claims` ("No verifiable factual claims found") — misleading, since the
  text was never analysed.
- **Description:** `extract_claims` now distinguishes provider-unavailability
  from a genuinely empty result: a non-parse exception from the extraction LLM
  call returns the new `"llm_unavailable"` sentinel (parse failure still degrades
  to `[]`, preserving UT-CEA-10). `run_pipeline` forwards `{"error":
  "llm_unavailable"}`; `/api/verify` maps it to a **503** with the §6.1 envelope
  `{error, detail, request_id}` (retriable upstream outage, not a 422 client
  error). The sidebar `mapError` shows "The analysis service is temporarily
  unavailable — please try again in a moment." with a Retry. Verified live
  against an exhausted Gemini free-tier key: same request now returns
  `503 llm_unavailable` instead of `422 no_claims`.
- **Affected SRS Sections:** §6.1, §8.1, §10, NFR-8a.
- **Affected Agents:** ClaimExtractionAgent (new sentinel only).
- **Affected Tests:** `tests/unit/test_extraction.py::test_cea_11…` (new),
  `tests/contract/test_contracts.py::test_ct_10_llm_unavailable_envelope` (new,
  503), `tests/integration/test_failure_cases.py::test_fc_extraction_llm_unavailable`
  (new). UT-CEA-10 unchanged (parse failure → []).
- **Backward Compatible:** Yes — adds a new error code + 503 status the extension
  already handles via the generic non-ok path; no successful-path change.
- **Validation Result:** Pass — 131 backend + 22 frontend tests green;
  ruff/mypy/import-linter clean; confirmed live (503).
- **Approval Status:** Approved.

---

## [1.0.0] — 2026-06-07 — first shipped release

### CHG-009 · 2026-06-07 · Samarth-RK · Architecture/Release · Major · v1.0.0
- **Reason:** Ship V1 — full extension + backend, hardened and validated.
- **Description:** Phase 9 hardening — security suite (SEC-01…09), §10 failure-case
  coverage, 20-page stability (AC-12), performance validation (p50<3.5s, p95<7.5s,
  cold<10s, concurrency), golden-set gate (≥85%, no type <70%), observability +
  alerts + keep-alive, README + architecture diagram. Two spec-alignment hardenings:
  the verdict stage now degrades to distinct `error_flag`s — `llm_parse_error`
  (AC-9) and `llm_unavailable` (NFR-8a) — instead of collapsing both into
  `llm_validation_error`, matching the §10 matrix and the frontend ErrorCard map;
  and `/api/verify` now increments the §14.2 request/cache/verdict metrics and
  observes the latency histogram. No product behaviour changed.
- **Affected SRS Sections:** §10, §14, §14.2, §14.5, §15.4, §16.7, §16.8, §16.9, §16.10.
- **Affected Agents:** VerdictSynthesizer (error-flag granularity only).
- **Affected Tests (golden re-run: yes):** tests/security/*, tests/performance/*,
  tests/integration/test_failure_cases.py, tests/e2e/test_flows.spec.ts,
  tests/e2e/test_stability.spec.ts, extension/sidebar/security/origin_validation.test.tsx.
- **Backward Compatible:** Yes (no API contract change; richer error_flag values
  the frontend already handles).
- **Validation Result:** Pass — 120 backend tests + 22 frontend tests green;
  live golden/perf/E2E gates run pre-release vs staging per scripts/release_checklist.py.
- **Approval Status:** Approved.

### Known limitations (§Known Limitations, PHASE9.md)
- `source_error`: total Serper+Brave failure degrades the claim to UNVERIFIABLE
  with `error_flag=None` (not `source_error`), because `retrieve_evidence` returns
  `[]` for both "providers failed" and "found nothing". Graceful degradation (no
  5xx, a verdict is still produced) holds and is tested; emitting the distinct
  flag requires the retrieval contract to signal failure-vs-empty (§22 backlog).

---

## [Unreleased]

### Phase 0 — Contracts
- Full Pydantic v2 model suite (§7): Claim, RawSource, RankedSource, EvidenceMetrics, ClaimVerdict, VerificationResult, LLMProvider Protocol
- FastAPI skeleton: /health, /ready, /metrics, POST /api/verify (501 stub)
- LLM provider abstraction: GeminiProvider (full), AnthropicProvider (stub §22.1)
- Domain credibility tier table (§9.1), recency penalty system (§9.2)
- In-process LRU cache, token-bucket rate limiter, structured JSON logging
- Prometheus metrics exposition
- GitHub Actions CI pipeline (§19.1)
- Render free-tier deployment config (§15.2)
