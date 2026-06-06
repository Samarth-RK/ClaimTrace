# ClaimTrace — Code Map

> One-line index of every source file: what it is, its spec ref, and current status.
> Read this at session start to know **what exists where** without searching.
> Status legend: ✅ implemented · 🧩 partial (grows in later phases) · 🟡 stub · ⬜ placeholder/empty.
> Keep this in sync when you add, remove, or substantially change a file.

_Last updated: Phase 5 complete (Cross-Reference)._

---

## `app/` — FastAPI backend

| File | Spec | Status | Purpose |
|---|---|---|---|
| `main.py` | §6, §12 | 🧩 | FastAPI app: `/health`, `/ready`, `/metrics` live; `/api/verify` is a **501 stub** until Phase 6. CORS pinned to extension origin, request-ID + rate-limit middleware, lifespan startup validation. |
| `models.py` | §7 | ✅ | **Single source of truth** for all Pydantic v2 contracts + LLM abstraction (`Claim`, `RawSource`, `RankedSource`, `IntraConflictResult`, `ConflictPair`, `EvidenceMetrics`, `ClaimVerdict`, `VerificationResult`, `LLMMessage/Response/Provider`, all enums). Written first; agents import types from here only. |
| `orchestrator.py` | §5.1, §12, §13 | 🧩 | `run_pipeline()` — extraction → per-claim `asyncio.gather` (retrieval→ranking→context‖intra-conflict), hard 8s/claim timeout, failure isolation → cross_reference (when claims ≥ 2). Returns `pipeline_state` dict (`claim_results: list[dict]`, `cross_conflicts: list[ConflictPair]`). Phase 6 adds verdict + returns `VerificationResult`. |
| `config.py` | §15.3 | ✅ | `startup_validation()` (required-env check, raises on missing) + `get_config()` (env→dict for orchestrator). |
| `cache.py` | §13.4 | ✅ | In-process LRU + TTL cache, key = `SHA-256(normalised_text + "\|" + host)`. Not yet wired into the route (Phase 6). |
| `ratelimit.py` | NFR-10/11 | ✅ | Token-bucket `RateLimitMiddleware`; IPs stored as salted SHA-256 only. |
| `metrics.py` | §14.2 | ✅ | Prometheus counters/histograms; `get_metrics()` text exposition. |
| `logging_setup.py` | §14 | ✅ | Structured JSON logging to stdout; never logs text/IPs (NFR-12). |

### `app/agents/` — the six pipeline agents (NO vendor SDK imports here)

| File | Spec | Status | Entry point → returns |
|---|---|---|---|
| `claim_extraction.py` | §8.1 | ✅ | `extract_claims(text, provider)` → `list[Claim]` \| `"language_not_supported"`. Regex opinion pre-filter, langdetect gate, `verbatim_span` `str.find()` guard, ≤6 cap. |
| `evidence_retrieval.py` | §8.2 | ✅ | `retrieve_evidence(claim, provider, serper_key, brave_key)` → `list[RawSource]`. 3 LLM queries, Serper primary + Brave fallback, dedup/clean, no LLM ranking. |
| `evidence_ranking.py` | §8.3 | ✅ | `rank_evidence(claim, sources, provider)` → top-5 `list[RankedSource]`. Deterministic credibility+recency, LLM relevance+role, URL hallucination guard, composite sort. |
| `context_analysis.py` | §8.4 | ✅ | `analyse_context(claim, ranked, provider)` → `str \| None`. 500-char truncation, LLM gap detection, `"Context missing:"` prefix guard, 300-char cap, None on any failure. |
| `intra_claim_conflict.py` | §8.5 | ✅ | `detect_intra_conflict(claim, ranked, provider)` → `IntraConflictResult`. cred > 6.0 pre-filter (deterministic, hardcoded), LLM conflict detection, URL hallucination guard on SourcePair URLs, conservative default on any failure. |
| `cross_reference.py` | §8.6 | ✅ | `cross_reference(claim_sources, provider)` → `list[ConflictPair]`. Runs only when claims_processed ≥ 2; guard skips LLM if < 2 claims have sources. Dedup guard rejects same-URL pairs; severity_final = severity_llm × (mean_cred/10). 2.5s timeout; empty list on any failure. |
| `verdict_synthesizer.py` | §8.7 | ⬜ | **Phase 6** — not yet created. Deterministic metrics → Primary Judge → conditional Arbiter. |

### `app/utils/` — deterministic helpers + LLM seam

| File | Spec | Status | Purpose |
|---|---|---|---|
| `llm.py` | NFR-7/8a | ✅ | `call_llm_with_retry()` — **the only function agents call to reach an LLM.** Strips fences, parses/validates JSON, one retry at temp 0. `LLMParseError` on second failure. |
| `llm_provider.py` | §7.10 | ✅ | `get_llm_provider()` factory — reads `LLM_PROVIDER`, returns the singleton provider. |
| `domain_tiers.py` | §9.1 | ✅ | `get_domain_credibility(domain)` → `(score, domain_unknown)`. O(1) midpoint lookup, deterministic. |
| `recency.py` | §9.2 | ✅ | `get_recency_score()` + `compute_composite_score()`. Claim-type weight vectors + recency penalties, deterministic. |
| `serper.py` | §8.2 | ✅ | Serper API client + `parse_serper_results()` + tracking-param stripping. tz-aware `published_at`. |
| `brave.py` | §8.2 | ✅ | Brave fallback client + `parse_brave_results()`. Optional (disabled when key blank). |
| `text.py` | FR-4 | ✅ | HTML strip, normalise, SHA-256 hashing, `is_english()` language detection. |

### `app/utils/providers/` — ONLY place vendor SDKs may be imported (import-linter enforced)

| File | Spec | Status | Purpose |
|---|---|---|---|
| `gemini_provider.py` | §7.10 | ✅ | `GeminiProvider.generate()` — default LLM. `google.generativeai` imported only here. Built-in 14 RPM token bucket. |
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
| `integration/test_pipeline.py` | ✅ | IT-01, IT-02, IT-09 (Phase 4); IT-05, IT-06 (Phase 4.5); IT-12 (Phase 5 — single-claim → cross_reference not called). |
| `contract/test_placeholder.py` | ⬜ | Placeholder until contract tests land. |
| `golden_set/claims.json` | 🧩 | Golden dataset for §16.7 validation (Phase 9). |
| `e2e/ · performance/ · security/ · fixtures/` | ⬜ | `.gitkeep` placeholders — populated in later phases. |

**Test pattern:** patch `app.agents.<module>.call_llm_with_retry` with `AsyncMock` returning `MagicMock(content=...)`; use local `make_*` factories. See CLAUDE.md → Testing conventions.

---

## `extension/` — Chrome MV3 (Phases 7–8)
| Path | Status | Purpose |
|---|---|---|
| `manifest.json` | 🧩 | MV3 manifest. **Never add `host_permissions`.** |
| `content.js` / `background.js` | 🧩 | Vanilla-JS content + service worker scaffolding. |
| `sidebar/` | ⬜ | React 18 + Vite sidebar app (Phase 8). |

---

## Root & ops
| File | Purpose |
|---|---|
| `.importlinter` | Enforces "vendor SDKs only in `providers/`". CI-blocking. |
| `.github/workflows/ci.yml` | 7 jobs: lint, imports, typecheck, unit (cov≥35), integration, contract, build. |
| `requirements.txt` · `render.yaml` · `Dockerfile` | Deps · Render free-tier config · local-parity image. |
| `.env.example` | Env template (copy to `.env`, never commit `.env`). |
| `docs/ClaimTrace_Final_Engineering_Specification_v3.0.md` | **Authoritative spec.** Wins over CLAUDE.md. |
| `docs/Phase{0..4}/PHASE*.md` | Permanent per-phase audit + handoff artifacts. |
