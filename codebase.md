# ClaimTrace — Codebase Reference

Chrome MV3 extension + FastAPI backend. User highlights text → backend decomposes into ≤6 claims → retrieves evidence → ranks sources → detects conflicts → synthesises verdict → renders in sidebar.

---

## Architecture at a Glance

```
Chrome Extension                    FastAPI Backend
─────────────────                   ─────────────────────────────────────────
content.ts                          POST /api/verify
  └─ mouseup → validate             │
  └─ inject iframe                  ├─ cache check (SHA256 key)
  └─ postMessage to sidebar         │
background.ts                       orchestrator.run_pipeline()
  └─ context-menu relay             │
sidebar/main.tsx                    ├─ ClaimExtractionAgent ─────────────── LLM
  └─ SIDEBAR_READY handshake        │     extract_claims()
  └─ verify() → api.ts              │
  └─ render ClaimCard list          ├─ per-claim asyncio.gather
                                    │   ├─ EvidenceRetrievalAgent ────────── Serper/Brave
                                    │   ├─ EvidenceRankingAgent ──────────── LLM
                                    │   ├─ ContextAnalysisAgent ──────────── LLM
                                    │   └─ IntraConflictAgent ─────────────── LLM
                                    │
                                    ├─ CrossReferenceAgent ──────────────── LLM  (≥2 claims)
                                    │
                                    └─ VerdictSynthesizer
                                          step 1: deterministic metrics (no LLM)
                                          step 2: Primary Judge ───────────── LLM
                                          step 3: Conflict Arbiter (cond.) ── LLM
                                          → VerificationResult → JSON → sidebar
```

---

## Backend — `app/`

### `app/main.py` — API entrypoint
FastAPI app with lifespan startup validation, middleware, and 3 routes.

| Route | What it does |
|-------|-------------|
| `POST /api/verify` | Main pipeline. Cache check → `run_pipeline()` → map sentinels to HTTP status. |
| `GET /health` | Returns `{"status":"ok","version":"3.0.0"}`. |
| `GET /ready` | Returns 200 if LLM/search keys validated, 503 otherwise. |
| `GET /metrics` | Prometheus text format. |

**Middleware stack** (outermost first): `RequestIDMiddleware` (attaches UUID to every request) → `OriginCheckMiddleware` (rejects non-allowed origins) → `RateLimitMiddleware`.

**Error map** — sentinel dicts from orchestrator → HTTP:
- `language_not_supported` → 422
- `no_claims` → 422
- `llm_unavailable` → 503
- `RequestValidationError` → 422 with `{"error","detail","request_id"}` envelope (§6.1)

---

### `app/models.py` — Pydantic contracts (source of truth)

| Model | Key fields |
|-------|-----------|
| `VerifyRequest` | `highlighted_text` (20–2000 chars), `source_url` |
| `Claim` | `id`, `text`, `type` (ECONOMIC/SCIENTIFIC/HISTORICAL/POLITICAL/MEDICAL/OTHER), `verifiable`, `verbatim_span` |
| `RawSource` | `url`, `title`, `snippet` (20–1000 chars), `domain`, `published_at`, `retrieved_at` |
| `RankedSource` | extends RawSource + `credibility_score`, `relevance_score`, `recency_score`, `composite_score` (0–10), `role` (SUPPORTING/CONTRADICTING/NEUTRAL), `summary`, `domain_unknown` |
| `ClaimVerdict` | `claim_id`, `verdict`, `confidence`, `verdict_rule`, `reasoning_chain`, `sources`, `context_gap`, `error_flag` |
| `VerificationResult` | `request_id`, `claims_processed`, `verdicts[]`, `inter_claim_conflicts[]`, `pipeline_duration_ms`, `cache_hit` |
| `LLMProvider` (Protocol) | `async generate(messages, temperature, max_tokens, json_mode) → LLMResponse` |

---

### `app/orchestrator.py` — Pipeline coordinator

`run_pipeline(text, source_url)` → `VerificationResult | {"error": ...}`

**Steps:**
1. `extract_claims()` — returns list, or sentinel string on language/LLM failure
2. `asyncio.gather` over all claims, each inside `_process_single_claim()` with hard 8 s timeout
3. `_process_single_claim()`: retrieval → ranking → context analysis + intra-conflict (concurrent)
4. `cross_reference()` — only when ≥ 2 claims processed
5. `synthesise_verdict()` per claim
6. Assemble `VerificationResult`

One claim timing out or failing returns UNVERIFIABLE for that claim only; others continue.

---

### `app/config.py` — Environment loading

`startup_validation()` — called at app lifespan start. Raises `ValueError` with helpful message if `SERPER_API_KEY`, `ALLOWED_EXTENSION_ORIGIN`, or the active LLM's API key is missing.

**Defaults:** `LLM_PROVIDER=gemini`, `GEMINI_MODEL=gemini-2.5-flash`, `RATE_LIMIT_PER_HOUR=20`, `CACHE_MAX_ENTRIES=512`, `CACHE_TTL_SECONDS=14400`.

---

### `app/cache.py` — LRU cache with TTL

`LRUCache` — in-process, `asyncio.Lock`-protected. Key = `SHA256(normalised_text + "|" + source_url)`. TTL checked on `get()`; LRU eviction when full. Singleton via `get_cache()`.

---

### `app/ratelimit.py` — Token-bucket rate limiter

`RateLimitMiddleware` — sliding-window per-IP bucket. IP stored as salted SHA256 (never plaintext). Returns 429 + `Retry-After` header when bucket exhausted. Default: 20 req/hour.

---

### `app/metrics.py` — Prometheus metrics

| Counter / Histogram | Labels |
|--------------------|--------|
| `claimtrace_requests_total` | `status` (HTTP code) |
| `claimtrace_request_duration_seconds` | histogram, buckets 0.5–30 s |
| `claimtrace_cache_hits_total` / `_misses_total` | — |
| `claimtrace_verdict_total` | `verdict` |
| `claimtrace_agent_errors_total` | `agent` (stub, unwired) |
| `claimtrace_llm_tokens_total` | `direction`, `provider` (stub, unwired) |

---

### `app/logging_setup.py` — Structured JSON logging

`_JSONFormatter` emits single-line JSON: `{timestamp, level, logger, request_id, message, exception}`. **Never logs `highlighted_text` or raw IPs.** Configured once at startup via `configure_logging(log_level)`.

---

## Agents — `app/agents/`

All agents are **module-level `async def` functions**, not classes. Each takes `provider: LLMProvider`. The orchestrator injects the provider; agents never touch `pipeline_state` directly.

---

### `claim_extraction.py` — `extract_claims(text, provider)`
**Returns:** `list[Claim] | "language_not_supported" | "llm_unavailable"`

1. **Opinion filter** (regex, deterministic) — removes sentences with: *should, ought, believe, feel, think, hope, in my opinion*
2. **Clean Wikipedia noise** — strip IPA pronunciations, `[1]`-style refs, soft-hyphens
3. **Language gate** — langdetect ≥ 0.7 confidence for English (texts ≥ 40 chars); fail → `"language_not_supported"`
4. **LLM extraction** — JSON array, retry once at temp 0 on parse failure
5. **Verbatim span guard** — `str.find()` after Unicode normalisation; fails → claim silently dropped
6. **Quality gate** — ≥ 5 words; hard cap of 6 claims

`LLMParseError` after retry → `[]` (LLM was reachable). Any provider exception (429/5xx/timeout) → `"llm_unavailable"`.

---

### `evidence_retrieval.py` — `retrieve_evidence(claim, provider, serper_key, brave_key)`
**Returns:** `list[RawSource]`

1. **Query generation** — LLM produces 3 queries (direct + gov-biased + academic-biased), or deterministic fallback
2. **Serper search** — 3 queries concurrent via `_gather_within()` (soft 2 s budget; keeps completed, cancels pending)
3. **Brave fallback** — if ALL Serper queries fail and `BRAVE_API_KEY` set (500 ms delay, soft 2 s budget)
4. **Parse + dedup** — tracking params stripped; duplicate URLs dropped
5. **Page augmentation** — fetches each URL (3 s timeout, parallel), extracts claim-relevant passage via `_extract_relevant_window()`:
   - Scores every sentence by keyword overlap with claim
   - Finds best-matching sentence anywhere in article
   - Expands outward to fill `CONTENT_WINDOW_CHARS` (default 600)
   - Always prepends opening sentence as document context
   - Replaces Serper snippet only if content is useful (≥ 100 chars + ≥ 1 claim keyword)

---

### `evidence_ranking.py` — `rank_evidence(claim, sources, provider)`
**Returns:** `list[RankedSource]` (≤ 5, sorted by composite score)

1. **Deterministic pre-scoring** — credibility (domain tier lookup), recency (claim-type-aware), `summary = snippet[:500]`
2. **Filter** — drop credibility < 3.0; cap at `MAX_SOURCES_RANKED` (default 15) by credibility desc
3. **LLM relevance + role** — soft 1.5 s budget; sends `snippet[:3000]` (vs display `[:500]`)
4. **Hallucination guard** — clamp relevance ∈ [0,10]; validate role; invalid/omitted URLs → NEUTRAL, relevance 0
5. **Composite score** — `cred·w_cred + rel·w_rel + rec·w_rec` (weights vary by claim type)
6. **Top-5 select** — sort by composite desc, take first 5

---

### `context_analysis.py` — `analyse_context(claim, sources, provider)`
**Returns:** `str | None` — `"Context missing: ..."` (≤ 300 chars) or `None`

LLM checks for 4 omission types: absolute numbers without base rates, cherry-picked time windows, comparative claims without baseline, statistics without methodology. Output > 300 chars or wrong prefix → coerced to `None`. Soft 1.5 s timeout; any failure → `None` (never suppresses verdict).

---

### `intra_claim_conflict.py` — `detect_intra_conflict(claim, sources, provider)`
**Returns:** `IntraConflictResult {intra_conflict, severity, conflict_pairs}`

1. Filter eligible sources: `credibility_score > 6.0` (hardcoded, never LLM-determined)
2. If < 2 eligible → conservative default (`intra_conflict=False, severity=0.0`)
3. LLM conflict detection (soft 1.5 s); clamp severity ∈ [0,1]; validate pair URLs against input
4. Any failure → conservative default

**Severity guide:** 0.5 = minor inconsistency, 0.7 = meaningful contradiction, 0.8+ = high-authority direct contradiction.

---

### `cross_reference.py` — `cross_reference(claim_sources, provider)`
**Returns:** `list[ConflictPair]` — empty on failure or < 2 claims

1. Guard: ≥ 2 claims with non-empty sources
2. LLM cross-reference detection (2.5 s timeout)
3. Hallucination guard: validate claim IDs, URLs; reject self-conflicts (`url_a == url_b`); reject same-claim-membership pairs
4. Deterministic severity weighting: `severity_final = severity_llm × (mean_credibility / 10.0)`

---

### `verdict_synthesizer.py` — `synthesise_verdict(claim, sources, context_gap, intra_result, cross_conflicts, provider)`
**Returns:** `ClaimVerdict`

**Step 1 — Deterministic metrics:**
```
n                   = len(top5_sources)
support_score       = support_count / n  if n else 0.0
contradiction_score = contradict_count / n  if n else 0.0
context_risk        = 1.0 if context_gap else 0.0
avg_credibility     = mean(s.composite_score)  if n else 0.0
agreement_factor    = 1.0 (no contradiction) | 0.6 (some) | 0.3 (majority)
confidence          = round((avg_credibility / 10.0) × agreement_factor, 2)
```

**Step 2 — §9.3 verdict rules (priority order):**
| Priority | Verdict | Condition |
|----------|---------|-----------|
| 1 | DISPUTED | `intra_conflict_severity ≥ 0.5` OR any `ConflictPair.severity ≥ 0.6` |
| 2 | MISLEADING_CONTEXT | `context_risk = 1.0` AND NOT `contradiction_score ≥ 0.6` |
| 3 | FALSE | `contradiction_score ≥ 0.6` AND `support_score < 0.2` AND `avg_credibility ≥ 5.0` |
| 4 | VERIFIED | `support_score ≥ 0.6` AND `contradiction_score < 0.2` AND `intra_conflict_severity < 0.5` AND `context_risk = 0.0` AND `avg_credibility ≥ 6.0` |
| 5 | UNVERIFIABLE | fallback; or if `n < 2` or `avg_credibility < 4.0` (LLM skipped) |

**Step 3 — Primary LLM Judge** (temp=0, 2 s timeout): provides reasoning. **Rule verdict always overrides LLM verdict.**

**Step 4 — Conflict Arbiter** (conditional, 1.5 s): triggered when `intra_conflict_severity ≥ 0.5` or `cross_conflict_severity ≥ 0.6`; adjudicates best-evidence pair.

Hallucination guard strips invalid URLs from reasoning chain before returning.

**LLM error flags (distinct, do not collapse):**
- `LLMParseError` → `llm_parse_error`
- provider 429/5xx/timeout → `llm_unavailable`
- bad JSON structure → `llm_validation_error`

---

## Utilities — `app/utils/`

### `llm.py` — `call_llm_with_retry(provider, messages, temperature, max_tokens, json_mode)`

Provider-agnostic call wrapper. Strips markdown fences before parsing. On failure: 250 ms sleep → retry at temp=0 with stricter suffix `"Return valid JSON only"`. Second failure → raises `LLMParseError`. **All agents call this; none call `provider.generate()` directly.**

---

### `llm_provider.py` — `get_llm_provider()`

Factory returning singleton `LLMProvider`. Reads `LLM_PROVIDER` env var; deferred-imports the correct provider module (enforced by import-linter so vendor SDKs never leak into agents).

---

### `providers/gemini_provider.py` — `GeminiProvider`

Default free-tier provider. Key internals:
- **`_TokenBucket`** — sliding-window client-side rate limiter (default 10 RPM via `GEMINI_RPM_LIMIT`). Queues excess calls rather than failing them.
- `json_mode=True` → sets `response_mime_type="application/json"`
- System instruction sent separately (Gemini format)
- Reads token usage from `response.usage_metadata`

### `providers/anthropic_provider.py` — `AnthropicProvider`

Stub. Raises `NotImplementedError`. Activate via §22.1 when switching to paid Anthropic tier.

---

### `domain_tiers.py` — `get_domain_credibility(domain)` → `(score, domain_unknown)`

Fully deterministic, no LLM. Four-step resolver:

| Step | Method | Example | Score |
|------|--------|---------|-------|
| 1 | Exact lookup (curated 370+ entries + WP:RSP expansion) | `cdc.gov` | 9.0 |
| 2 | Suffix patterns | `*.substack.com` | 2.0 |
| 3 | TLD heuristic (registration-restricted) | any `.gov`, `.edu`, `.mil`, `.int` | 7.5–8.5 |
| 4 | Unknown fallback | anything else | 4.5 |

**Representative tiers:**
- 9.0–9.5: CDC, WHO, World Bank, Nature, official government statistics
- 7.5–9.5: Reuters, BBC, NYT, peer-reviewed journals, `.gov`/`.edu` TLD heuristic
- 6.0: Wikipedia, Britannica, fact-check sites
- 4.5: unknown/uncatalogued domains
- 2.0: blogs, Medium, Substack, GitHub Pages
- 0.75–1.5: Twitter/X, Reddit, forums
- <3.0: deprecated/unreliable outlets (auto-dropped by ranking filter)

`normalize_domain()` strips scheme, `www`, subdomains; handles compound TLDs (`.co.uk`, `.com.au`).

---

### `recency.py` — `get_recency_score(published_at, retrieved_at, claim_type)` → `(score, estimated)`

Claim-type-aware penalty. Returns estimated=True when `published_at=None` (score capped at 6.0).

| Claim type | 0–threshold | threshold–2× | >2× | Rec weight |
|-----------|------------|--------------|-----|------------|
| HISTORICAL | 10.0 (always) | — | — | 0.00 |
| ECONOMIC/POLITICAL | 10.0 (0–12 mo) | 7.0 (12–24 mo) | 4.0 | 0.20 |
| SCIENTIFIC | 10.0 (0–60 mo) | 8.0 (60–84 mo) | 6.0 | 0.20 |
| MEDICAL | 10.0 (0–24 mo) | 7.5 (24–48 mo) | 5.0 | 0.20 |
| OTHER | 10.0 (0–18 mo) | 8.0 (>18 mo) | — | 0.20 |

Composite: `cred×0.50 + rel×0.30 + rec×0.20` (non-historical); `cred×0.65 + rel×0.35` (historical).

---

### `serper.py` / `brave.py` — Search wrappers

`serper.py`: POST to `google.serper.dev`. `SerperRateLimitError` (429), `SerperServerError` (5xx/timeout). Strips tracking params (`utm_*`, `fbclid`, `gclid`, `ref`) for dedup key. Normalises dates to UTC.

`brave.py`: GET Brave Search API. Same dedup/date logic. Brave's "description" field → snippet.

---

### `text.py` — Text utilities

| Function | Purpose |
|----------|---------|
| `strip_html(text)` | Remove HTML tags, normalise whitespace |
| `clean_for_llm(text)` | Strip IPA pronunciations, `[n]` refs, soft-hyphens, invisible chars |
| `compute_sha256(text)` | Hex SHA-256 (used for log safe-hashing) |
| `is_english(text, threshold)` | langdetect ≥ threshold for "en" |
| `normalize_text(text)` | Collapse internal whitespace |

---

### `timeouts.py` — Env-configurable timeout budgets

All `asyncio.timeout()` calls in agents use these functions, never hardcoded numbers. Reads env on each call so tests and slow environments can adjust without code changes.

| Function | Default (§13.2) | Env var |
|----------|----------------|---------|
| `per_claim_hard()` | 8.0 s | `PER_CLAIM_HARD_TIMEOUT_S` |
| `serper_soft()` | 2.0 s | `SERPER_SOFT_TIMEOUT_S` |
| `ranking_soft()` | 1.5 s | `RANKING_SOFT_TIMEOUT_S` |
| `context_soft()` | 1.5 s | `CONTEXT_SOFT_TIMEOUT_S` |
| `intra_soft()` | 1.5 s | `INTRA_SOFT_TIMEOUT_S` |
| `crossref()` | 2.5 s | `CROSSREF_TIMEOUT_S` |
| `verdict_judge()` | 2.0 s | `VERDICT_JUDGE_TIMEOUT_S` |
| `verdict_arbiter()` | 1.5 s | `VERDICT_ARBITER_TIMEOUT_S` |
| `content_window_chars()` | 600 | `CONTENT_WINDOW_CHARS` |
| `max_sources_ranked()` | 15 | `MAX_SOURCES_RANKED` |

---

## Extension — `extension/`

### `manifest.json`
MV3 manifest. Permissions: `activeTab`, `contextMenus`. Service worker: `background.js`. Content script: `content.js` (all_urls, document_idle). CSP: `script-src 'self'; object-src 'none'`. Sidebar (`sidebar/index.html`) listed as web-accessible resource.

---

### `content.ts` — Content script (injected into every page)

Listens for `mouseup`. On text selection:
1. Validates: ≥ 20 chars, ≤ 2000 chars, not inside extension iframe
2. Strips HTML from selection
3. Injects sidebar iframe into page (if not already present)
4. Posts `{type:"VERIFY", text, sourceUrl}` via `postMessage` to iframe
5. Debounced — ignores rapid re-selections
6. Handles close/abort messages from sidebar

---

### `background.ts` — Service worker

Context-menu relay. Listens for Chrome context-menu click → relays selected text to sidebar via `chrome.tabs.sendMessage`.

---

### `sidebar/api.ts` — Typed fetch wrapper

`verify(highlighted_text, source_url, signal)` → `Promise<VerificationResult>`. Reads `VITE_BACKEND_URL` from build env. Sends `POST /api/verify` with `Idempotency-Key` (UUID). Returns typed `VerifyError` with `status`, `retryAfterSeconds`, `errorCode` on non-2xx. Never logs `highlighted_text`.

---

### `sidebar/main.tsx` — Root React component

State machine: `idle → loading → success | error`.

**`runVerification()`**: aborts prior request, creates `AbortController`, calls `api.verify()`.

**`mapError(err)`** → user-facing message:
| errorCode / status | Message | Retryable? |
|--------------------|---------|-----------|
| `language_not_supported` | "ClaimTrace supports English text only" | No |
| `no_claims` | "No verifiable factual claims found" | No |
| `llm_unavailable` | "Analysis service temporarily unavailable" | Yes |
| 429 | "Too many requests" + retry-after | Yes (timed) |
| other | "Verification failed" | Yes |

**Trust score**: avg confidence of verdicts without `error_flag`, 0–100%. Colour: ≥65% green, ≥40% amber, <40% red.

**All-claims-failed** (FR-35): if every ClaimVerdict has `error_flag`, renders single top-level Retry button via `resultState.ts allClaimsFailedMessage()` instead of N error cards.

Message listener validates `source === window.parent` only (origin trust boundary).

---

### `sidebar/components/`

| Component | Purpose |
|-----------|---------|
| `ClaimCard.tsx` | Per-claim layout: verdict badge, claim text, context gap, confidence bar, sources count, reasoning panel. Renders `ErrorCard` if `error_flag` set. |
| `VerdictBadge.tsx` | 5-colour pill (`data-verdict` attribute), `role=status`, accessible label. |
| `ConfidenceMeter.tsx` | ARIA meter bar (`aria-valuenow/min/max`). |
| `SourceList.tsx` | List of ranked sources, `rel=noopener noreferrer`, credibility scores. |
| `ReasoningPanel.tsx` | Collapsible reasoning chain — all steps, context gap, conflict info. |
| `LoadingState.tsx` | 5-stage progress indicator (FR-7). |
| `ErrorCard.tsx` | Per-claim error display, mapped from `error_flag`. |
| `StatusPill.tsx` | Pill variant used outside ClaimCard. |

---

### `extension/vite.config.ts` — Build config

Multi-entry Vite build (MV3 compatible): `content.ts`, `background.ts`, `sidebar/index.html`. Outputs to `dist/`. Copies `manifest.json` post-build.

---

## Tests — `tests/`

### `tests/unit/`

| File | What it covers |
|------|---------------|
| `test_extraction.py` | UT-CEA-01…11: opinion filter, verbatim_span guard, language gate, 6-claim cap, `llm_unavailable` path |
| `test_retrieval.py` | UT-ERA-01…09: Serper/Brave queries, dedup, partial-results gather, page augmentation |
| `test_ranking.py` | UT-RNK-01…12: credibility filter, LLM relevance clamping, composite score, top-5 |
| `test_context.py` | UT-CAA-01…06: context gap detection, 300-char guard, timeout conservative default |
| `test_intra_conflict.py` | UT-ICA-01…07: credibility threshold, URL hallucination guard, severity clamping |
| `test_cross_reference.py` | UT-CRA-01…05: self-conflict rejection, URL guard, severity weighting |
| `test_verdict_synthesizer.py` | UT-VS-01…19: all verdict rules, LLM judge, arbiter, distinct error flags |
| `test_models.py` | UT-MDL-01…06: Pydantic schema validation |
| `test_domain_tiers.py` | Tier structure, TLD heuristic, WP:RSP expansion, unknown fallback |
| `test_recency.py` | Claim-type penalties, weight vectors, composite scoring |
| `test_timeouts.py` | Env override, bad-value fallback to defaults |

**Mocking convention:** patch `call_llm_with_retry` at the **agent module path** (e.g. `"app.agents.context_analysis.call_llm_with_retry"`), return `MagicMock(content="...")`. Never call real APIs in unit tests.

### `tests/integration/`
Full pipeline with all external calls mocked. Tests: pipeline happy path (IT-01/02), timeout isolation (IT-09), context gap wiring (IT-05/06), cross-reference gate (IT-12), empty retrieval path (IT-08), verdict rule scenarios (IT-11).

### `tests/contract/`
HTTP-level contract tests (CT-01…CT-10). Assert §6.1 envelope shape, error codes, caching headers, rate-limit 429, CORS, `llm_unavailable` 503.

### `tests/security/`
SEC-01…09: CORS origin validation, hashed-IP rate limit, input sanitisation, no PII in logs, idempotency key handling.

### `tests/golden_set/`
Accuracy baseline: 35-claim real-world misinformation set (`claims.json`); baseline `groq-baseline-full` = Option 2 74.3%. Runner (`scripts/run_golden_local.py`, Groq) compares verdicts against expected outcomes; target ≥ 85%. Canonical plan: `plan/ROADMAP.md`.

---

## Key Numbers Quick Reference

| Parameter | Value |
|-----------|-------|
| Max claims extracted | 6 |
| Min claim length | 5 words |
| Credibility filter threshold (ranking) | 3.0 |
| Intra-conflict eligible threshold | 6.0 (credibility) |
| Max sources ranked per claim | 15 (configurable) |
| Top-N sources to verdict stage | 5 |
| VERIFIED avg_credibility floor | 6.0 |
| UNVERIFIABLE avg_credibility ceiling | < 4.0 |
| Wikipedia / Britannica credibility | 6.0 |
| Unknown domain credibility | 4.5 |
| Deprecated outlet credibility | < 3.0 (auto-dropped) |
| Rate limit (default) | 20 req/hour/IP |
| Cache TTL | 4 hours |
| Cache size | 512 entries |
| Per-claim hard timeout | 8 s |
| Gemini free-tier RPM | 10 (client-side bucket) |

---

## Data Flow Summary

```
VerifyRequest.highlighted_text
        │
        ▼
extract_claims() → list[Claim]           ← LLM + deterministic guards
        │
        ▼ (per claim, parallel)
retrieve_evidence() → list[RawSource]    ← Serper (+ Brave fallback)
        │                                   + page content augmentation
        ▼
rank_evidence() → list[RankedSource]     ← deterministic cred/recency + LLM relevance/role
        │
        ├─ analyse_context() → str|None  ← LLM
        └─ detect_intra_conflict() → IntraConflictResult  ← LLM (cred > 6.0 sources only)
        │
        ▼ (after all claims)
cross_reference() → list[ConflictPair]  ← LLM (≥ 2 claims only)
        │
        ▼
synthesise_verdict() → ClaimVerdict
  deterministic metrics
  → §9.3 rule verdict         ← no LLM
  → Primary Judge reasoning   ← LLM (rule verdict wins)
  → Conflict Arbiter          ← LLM (conditional)
        │
        ▼
VerificationResult → JSON → sidebar
```
