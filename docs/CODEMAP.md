# ClaimTrace — Code Map

> One-line index of every source file: what it is, its spec ref, and current status.
> Read this at session start to know **what exists where** without searching.
> Status legend: ✅ implemented · 🧩 partial (grows in later phases) · 🟡 stub · ⬜ placeholder/empty.
> Keep this in sync when you add, remove, or substantially change a file.

_Last updated: Phase 8 complete (Sidebar UI). Phases 6–8 reflected below._

---

## `app/` — FastAPI backend

| File | Spec | Status | Purpose |
|---|---|---|---|
| `main.py` | §6, §12 | ✅ | FastAPI app: `/health`, `/ready`, `/metrics` live; `/api/verify` **fully wired** (cache → pipeline → sentinel→envelope → cache write) + §14.2 metric increments (requests/cache/verdict + latency histogram). CORS pinned to extension origin, `OriginCheckMiddleware` (403), request-ID + rate-limit middleware, lifespan startup validation. Sentinels emit the §6.1 `{"error","detail","request_id"}` envelope via a single `_ERROR_MAP`: `language_not_supported`/`no_claims`→422, `llm_unavailable`→503 (v1.0.1); body validation via a `RequestValidationError` handler (`error="validation_error"`). The extension keys on `body.error` (PHASE8.md F-1). |
| `models.py` | §7 | ✅ | **Single source of truth** for all Pydantic v2 contracts + LLM abstraction (`Claim`, `RawSource`, `RankedSource`, `IntraConflictResult`, `ConflictPair`, `EvidenceMetrics`, `ClaimVerdict`, `VerificationResult`, `LLMMessage/Response/Provider`, all enums). Written first; agents import types from here only. |
| `orchestrator.py` | §5.1, §12, §13 | ✅ | `run_pipeline()` — extraction → per-claim `asyncio.gather` (retrieval→ranking→context‖intra-conflict), hard 8s/claim timeout, failure isolation → cross_reference (claims ≥ 2) → verdict synthesis. Returns `VerificationResult`, or sentinel dict (`{"error": "language_not_supported"|"no_claims"}`) on early exit. `pipeline_state` is internal only. |
| `config.py` | §15.3 | ✅ | `startup_validation()` (required-env check, raises on missing) + `get_config()` (env→dict for orchestrator). |
| `cache.py` | §13.4 | ✅ | In-process LRU + TTL cache, key = `SHA-256(normalised_text + "\|" + host)`. Wired into `/api/verify` (cache hit → `cache_hit=true`). |
| `ratelimit.py` | NFR-10/11 | ✅ | Token-bucket `RateLimitMiddleware`; IPs stored as salted SHA-256 only. |
| `metrics.py` | §14.2 | ✅ | Prometheus counters/histograms; `get_metrics()` text exposition. |
| `logging_setup.py` | §14 | ✅ | Structured JSON logging to stdout; never logs text/IPs (NFR-12). |

### `app/agents/` — the six pipeline agents (NO vendor SDK imports here)

| File | Spec | Status | Entry point → returns |
|---|---|---|---|
| `claim_extraction.py` | §8.1 | ✅ | `extract_claims(text, provider)` → `list[Claim]` \| `"language_not_supported"` \| `"llm_unavailable"` (v1.0.1 — provider 429/5xx/timeout at extraction; parse failure still → `[]`). Regex opinion pre-filter, langdetect gate, `verbatim_span` `str.find()` guard, ≤6 cap. |
| `evidence_retrieval.py` | §8.2 | ✅ | `retrieve_evidence(claim, provider, serper_key, brave_key)` → `list[RawSource]`. 3 LLM queries, Serper primary + Brave fallback, dedup/clean, no LLM ranking. `_gather_within()` keeps partial query results on soft-budget timeout (v1.1.0 D-3). |
| `evidence_ranking.py` | §8.3 | ✅ | `rank_evidence(claim, sources, provider)` → top-5 `list[RankedSource]`. Deterministic credibility+recency, LLM relevance+role, URL hallucination guard, composite sort. |
| `context_analysis.py` | §8.4 | ✅ | `analyse_context(claim, ranked, provider)` → `str \| None`. 500-char truncation, LLM gap detection, `"Context missing:"` prefix guard, 300-char cap, None on any failure. |
| `intra_claim_conflict.py` | §8.5 | ✅ | `detect_intra_conflict(claim, ranked, provider)` → `IntraConflictResult`. cred > 6.0 pre-filter (deterministic, hardcoded), LLM conflict detection, URL hallucination guard on SourcePair URLs, conservative default on any failure. |
| `cross_reference.py` | §8.6 | ✅ | `cross_reference(claim_sources, provider)` → `list[ConflictPair]`. Runs only when claims_processed ≥ 2; guard skips LLM if < 2 claims have sources. Dedup guard rejects same-URL pairs; severity_final = severity_llm × (mean_cred/10). 2.5s timeout; empty list on any failure. |
| `verdict_synthesizer.py` | §8.7 | ✅ | `synthesise_verdict(claim, ranked, context_gap, intra, cross, provider)` → `ClaimVerdict`. Deterministic metrics → §9.3 rules (authoritative) → Primary Judge (advisory) → conditional Arbiter → all hallucination guards. `build_error_verdict()` for failed claims. |

### `app/utils/` — deterministic helpers + LLM seam

| File | Spec | Status | Purpose |
|---|---|---|---|
| `llm.py` | NFR-7/8a | ✅ | `call_llm_with_retry()` — **the only function agents call to reach an LLM.** Strips fences, parses/validates JSON, one retry at temp 0. `LLMParseError` on second failure. |
| `llm_provider.py` | §7.10 | ✅ | `get_llm_provider()` factory — reads `LLM_PROVIDER`, returns the singleton provider. |
| `domain_tiers.py` | §9.1 | ✅ | `get_domain_credibility(domain)` → `(score, domain_unknown)`. O(1) midpoint lookup, deterministic. |
| `recency.py` | §9.2 | ✅ | `get_recency_score()` + `compute_composite_score()`. Claim-type weight vectors + recency penalties, deterministic. |
| `timeouts.py` | §13.2 | ✅ | Env-configurable pipeline timeout budgets (v1.1.0 D-2). 11 `*_TIMEOUT_S` env vars, spec §13.2 values as defaults; agents call `timeouts.<fn>()` instead of hardcoding `asyncio.timeout(n)`. |
| `serper.py` | §8.2 | ✅ | Serper API client + `parse_serper_results()` + tracking-param stripping. tz-aware `published_at`. |
| `brave.py` | §8.2 | ✅ | Brave fallback client + `parse_brave_results()`. Optional (disabled when key blank). |
| `text.py` | FR-4 | ✅ | HTML strip, normalise, SHA-256 hashing, `is_english()` language detection. |

### `app/utils/providers/` — ONLY place vendor SDKs may be imported (import-linter enforced)

| File | Spec | Status | Purpose |
|---|---|---|---|
| `gemini_provider.py` | §7.10 | ✅ | `GeminiProvider.generate()` — default LLM (`gemini-2.5-flash`, v1.1.0). `google.generativeai` imported only here. Client-side RPM token bucket, default 10, override `GEMINI_RPM_LIMIT`. |
| `anthropic_provider.py` | §7.10, §22.1 | 🟡 | `AnthropicProvider` **stub**. Complete `generate()` per §22.1 to switch to Anthropic. `anthropic` imported only here. |

### `app/prompts/`
⬜ Empty (only `__init__.py`). Spec reserves it for `list[LLMMessage]` builders, but agents currently inline their system prompts as module constants. Move prompts here only if/when reuse demands it.

---

## `tests/`

| Path | Status | Covers |
|---|---|---|
| `conftest.py` | ✅ | Provides `load_fixture(filename)` only. (No shared `sample_*` fixtures — each test file has its own factories.) |
| `unit/test_models.py` | ✅ | UT-MDL-01…06 — Pydantic validation. |
| `unit/test_domain_tiers.py` | ✅ | Credibility tier lookups. |
| `unit/test_recency.py` | ✅ | Recency penalties + weight vectors. |
| `unit/test_extraction.py` | ✅ | UT-CEA-01…10. |
| `unit/test_retrieval.py` | ✅ | UT-ERA-01…08. |
| `unit/test_ranking.py` | ✅ | UT-RNK-01…12. |
| `unit/test_context.py` | ✅ | UT-CAA-01…06 (Phase 4). |
| `unit/test_intra_conflict.py` | ✅ | UT-ICA-01…07 (Phase 4.5). |
| `unit/test_cross_reference.py` | ✅ | UT-CRA-01…05 + 06…09 audit-added (Phase 5); 100% agent coverage. |
| `unit/test_verdict_synthesizer.py` | ✅ | UT-VS-01…19 (Phase 6). |
| `integration/test_pipeline.py` | ✅ | IT-01, IT-02, IT-09 (Phase 4); IT-05, IT-06 (Phase 4.5); IT-12 (Phase 5); IT-08, IT-11 (Phase 6). |
| `contract/test_contracts.py` | ✅ | CT-01…10 — `/api/verify` 200/422/429/403/503 shapes, `/health`/`/ready`, cache_hit; CT-08/09 assert the §6.1 422 envelope (language_not_supported / no_claims); CT-10 (v1.0.1) asserts the 503 `llm_unavailable` envelope. |
| `integration/test_failure_cases.py` | ✅ | §10 failure-matrix (Phase 9) — 11 tests: no-claims, non-English, per-claim timeout, search failure (graceful), the 3 distinct LLM flags, hallucinated-URL removal, crossref non-fatality, <2-source UNVERIFIABLE + rows-11–15 pointers. |
| `security/test_security.py` | ✅ | SEC-01…03,05…09 (Phase 9). Async cache mocks; autouse rate-limiter bucket reset; SEC-08 feeds 2 sources so the judge LLM path runs and asserts USER/SYSTEM isolation (NFR-20). |
| `golden_set/claims.json` | ✅ | 16-claim golden set across all 5 verdict types (Phase 9, §16.7). Run via `scripts/run_golden.py` vs staging. |
| `performance/test_performance.py` | 🧩 | p50/p95, cold start, 5-concurrent (Phase 9). Live-staging; skipped unless `PERF_BASE_URL` set. |
| `performance/load_test.py` | 🧩 | 20-concurrent load script (§16.8). Manual pre-release. |
| `e2e/test_extension_core.spec.ts` | 🧩 | E2E-EXT-01…06 + E2E-API-01/05 (Puppeteer). Pre-release/manual: needs headful Chrome + loaded extension + live backend; not in per-commit CI (§16.6). |
| `e2e/test_sidebar_ui.spec.ts` | 🧩 | E2E-EXT-02, AC-15, AC-16, AC-17(live), AC-23 (Puppeteer + axe-core). Pre-release/manual. |
| `e2e/test_flows.spec.ts` | 🧩 | E2E-FLOW-01…04 verdict-type flows (Phase 9, Puppeteer, live). |
| `e2e/test_stability.spec.ts` | 🧩 | E2E-FLOW-05 / AC-12 — 20-page stability, 0 unhandled exceptions (Phase 9, live). |

**Test pattern:** patch `app.agents.<module>.call_llm_with_retry` with `AsyncMock` returning `MagicMock(content=...)`; use local `make_*` factories. See CLAUDE.md → Testing conventions.

---

## `extension/` — Chrome MV3 (Phase 7 core + Phase 8 sidebar UI done)
| Path | Status | Purpose |
|---|---|---|
| `manifest.json` | ✅ | MV3 manifest: `permissions: ["activeTab","contextMenus"]` only (**never add `host_permissions`**), CSP `script-src 'self'; object-src 'none';`, sidebar in `web_accessible_resources`. |
| `background.ts` | ✅ | Service worker: registers the "Verify with ClaimTrace" context menu on install + relays clicks to the active tab (`chrome.tabs.sendMessage`). Compiles to `dist/background.js`. |
| `content.ts` | ✅ | Content script: `mouseup` (150 ms debounce) + context-menu capture → `stripHtmlAndNormalise()` → 20–2000 char gate w/ toasts → synchronous iframe injection (≤300 ms) → origin-validated `postMessage` bridge (SIDEBAR_READY handshake) → outside-click/Escape close. Compiles to `dist/content.js`. |
| `sidebar/index.html` | ✅ | React 18 mount shell; external `type=module` script only (CSP-safe). |
| `sidebar/main.tsx` | ✅ | Phase 8 full render tree: SIDEBAR_READY announce, VERIFY_REQUEST listener, AbortController lifecycle, `lastPayload` ref for Retry (FR-35), `mapError()` (429/network/422 language+no_claims/generic), `renderSuccess()` shows a top-level Retry when all claims failed (F-3), idle/loading/success/error → LoadingState / ClaimCard[] / RequestError / InterConflictBanner. 422 `errorCode` now arrives from the backend §6.1 envelope (F-1 resolved). |
| `sidebar/api.ts` | ✅ | **Frozen (Phase 7).** `verify()` typed fetch wrapper + `VerifyError` (status/retry-after/code from `body.error`); Idempotency-Key, signal propagation, no PII logging. |
| `sidebar/types.ts` | ✅ | Frontend mirror of `VerificationResult` + nested types + postMessage contract types (no backend import). |
| `sidebar/styles.css` | ✅ | Design tokens + all component CSS; verdict colours keyed on `data-verdict` (FR-33), AA-contrast (AC-23). Linked CSS (CSP-safe), system font stack. |
| `sidebar/lib/verdictSummary.ts` | ✅ | Client-side FR-30 one-sentence summary derivation + `VERDICT_LABEL` map. |
| `sidebar/lib/resultState.ts` | ✅ | `allClaimsFailedMessage()` — FR-35 / §5.2 all-claims-failed top-level retry detection (timeout vs mixed). |
| `sidebar/components/` | ✅ | `VerdictBadge` (FR-33), `ConfidenceMeter` (FR-30), `SourceList` (FR-31/32), `ReasoningPanel` (FR-31/AC-16), `ClaimCard` (FR-30/34), `ErrorCard` (FR-34/AC-18; `role=alert` nested in `<article>`), `LoadingState` (FR-7, 5 stages), `RequestError` (FR-35/AC-19), `InterConflictBanner` (FR-29). |
| `sidebar/components/__tests__/components.test.tsx` | ✅ | 15 Vitest tests: AC-15…19 (jsdom). |
| `sidebar/lib/__tests__/resultState.test.ts` | ✅ | 4 Vitest tests: FR-35 all-claims-failed message. |
| `sidebar/security/origin_validation.test.tsx` | ✅ | SEC-04 (Phase 9) — 3 Vitest tests: sidebar ignores foreign-origin postMessages (NFR-16). |
| `sidebar/fixtures.ts` | ✅ | Sample `VerificationResult`s (all 5 verdicts + 1 error claim) for component + E2E tests. |
| `sidebar/test/setup.ts` · `vitest.config.ts` | ✅ | Testing-Library + jsdom setup; Vitest config (`include: sidebar/**/*.test.{ts,tsx}`). |
| `vite.config.ts` | ✅ | **Frozen (Phase 7).** MV3 multi-entry build: content/background flat outputs, sidebar HTML SPA; `VITE_BACKEND_URL` define. |
| `tsconfig.json` / `tsconfig.node.json` | ✅ | Strict TS (`chrome`+`vite/client` types); app tsconfig excludes vitest config + test dirs; node-typed config for `vite.config.ts`. |
| `package.json` | ✅ | React 18 deps + `dev`/`build`/`typecheck`/`test`/`test:watch` scripts; vitest/jsdom/@testing-library/@axe-core/puppeteer devDeps. |

---

## `scripts/` · `ops/` (Phase 9)
| File | Purpose |
|---|---|
| `scripts/run_golden.py` | §16.7 golden runner + regression gate vs staging; appends to `results_history.json`. |
| `scripts/audit_log_pii.py` | §14.1 structured-log PII auditor (sentinel + stdin logs). |
| `scripts/release_checklist.py` | §16.10 single certifying command — runs every gate in order, fails on first miss. |
| `ops/keepalive.md` | §15.4 UptimeRobot `/health` keep-alive setup. |
| `ops/observability.md` | §14.2 `/metrics` families + which are wired vs deferred. |
| `ops/alerts.md` | §14.5 alert thresholds + wiring. |

## Root & ops
| File | Purpose |
|---|---|
| `.importlinter` | Enforces "vendor SDKs only in `providers/`". CI-blocking. |
| `.github/workflows/ci.yml` | 7 jobs: lint, imports, typecheck, unit (cov≥35), integration, contract, build. |
| `requirements.txt` · `render.yaml` · `Dockerfile` | Deps · Render free-tier config · local-parity image. |
| `.env.example` | Env template (copy to `.env`, never commit `.env`). |
| `README.md` | Phase 9 full rewrite — Mermaid architecture, setup, env table, test matrix, deploy, provider-swap. |
| `CHANGELOG.md` | v1.0.0 release entry (§18.4 template) + known-limitations note. |
| `docs/ClaimTrace_Final_Engineering_Specification_v3.0.md` | **Authoritative spec.** Wins over CLAUDE.md. |
| `docs/Phase{0..9}/PHASE*.md` | Permanent per-phase audit + handoff artifacts. |
