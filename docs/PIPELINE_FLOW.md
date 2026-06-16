# ClaimTrace — Pipeline Flow (Latest)

A single `POST /api/verify` request walks through 7 stages. Stages 2–5 run **in parallel per claim**; stage 6 runs once after all claims finish.

---

## Entry Point — `POST /api/verify`

`main.py` receives `{highlighted_text, source_url}`.

1. Checks the **LRU cache** (SHA256 of text+url). Cache hit → return immediately.
2. Calls `orchestrator.run_pipeline(text, source_url)`.
3. Maps the result to the §6.1 JSON envelope and HTTP status.

---

## Stage 1 — Claim Extraction (`claim_extraction.py`)

**Goal:** Turn raw highlighted text into ≤ 6 clean, falsifiable claims.

**How:**
1. **Opinion filter** (deterministic regex) — removes sentences containing *should, ought, believe, feel, think, hope, in my opinion*. No LLM involved.
2. **Wikipedia noise stripping** — removes IPA pronunciations `(/ˈfoo/)`, reference brackets `[1]`, soft-hyphens.
3. **Language gate** — langdetect must return English with ≥ 0.7 confidence. Fails → return `"language_not_supported"` → caller gets 422.
4. **LLM call** — asks the model to extract falsifiable claims as a JSON array. If JSON parse fails, retries once at temperature 0.
5. **Verbatim span guard** — each claim's `verbatim_span` must be found in the cleaned text via `str.find()` (after Unicode normalisation). Fails → claim silently dropped.
6. **Quality gate** — claim must be ≥ 5 words. Hard cap: 6 claims max.

**Failure modes:**
- `LLMParseError` after retry → returns `[]` → orchestrator returns `{"error": "no_claims"}` → 422
- Provider exception (429/5xx/timeout) → returns `"llm_unavailable"` → 503

---

## Stage 2 — Evidence Retrieval (`evidence_retrieval.py`)

**Goal:** Fetch 20–30 raw sources per claim from the web.

**How:**
1. **Query generation** — LLM generates 3 search queries per claim: direct, gov-biased (`site:gov OR site:edu`), academic-biased. Falls back to deterministic templates if LLM fails.
2. **Serper search** — fires all 3 queries concurrently via `_gather_within()`. Soft 2 s budget: keeps results from queries that finished, cancels the rest.
3. **Brave fallback** — if ALL Serper queries fail and `BRAVE_API_KEY` is set, tries Brave (500 ms delay, soft 2 s budget).
4. **Dedup** — strips tracking params (`utm_*`, `fbclid`), lowercases, removes trailing slash. Duplicate URLs dropped.
5. **Page augmentation** — fetches each URL with httpx (3 s per-page, parallel). Strips HTML. Runs `_extract_relevant_window()`:
   - Scores every sentence in the article by keyword overlap with the claim
   - Finds the best-matching sentence anywhere in the article (not just the first N chars)
   - Expands outward in both directions to fill the char budget (default 600 chars)
   - Always prepends the article's opening sentence for context
   - Replaces the Serper snippet only if the fetched content has ≥ 1 claim keyword and ≥ 100 chars

**Why page augmentation matters:** Serper snippets are the first 160 chars of a page, often title/intro. The LLM relevance scorer in Stage 3 needs to see the actual evidence paragraph, which can be deep in a long article.

---

## Stage 3 — Evidence Ranking (`evidence_ranking.py`)

**Goal:** Score all raw sources and return the top 5 per claim.

**How (two-pass):**

**Pass 1 — Deterministic (no LLM):**
- `get_domain_credibility(domain)` → credibility score 0–10 from a 370+ entry curated table + TLD heuristic (`.gov`→8.5, `.edu`→7.5, unknown→4.5)
- `get_recency_score(published_at, claim_type)` → recency score with claim-type-aware decay (economic news decays faster than scientific literature)
- Drop sources with credibility < 3.0 (deprecated/spam outlets)
- Cap at 15 sources (by credibility desc) before LLM call

**Pass 2 — LLM relevance + role (soft 1.5 s):**
- Sends each source's `snippet[:3000]` (the augmented window from Stage 2) to the LLM
- LLM returns `{url, relevance_score (0–10), role (SUPPORTING/CONTRADICTING/NEUTRAL)}` per source
- **Hallucination guard:** LLM cannot add URLs not in the input; clamped relevance ∈ [0,10]; invalid role → NEUTRAL; omitted source → NEUTRAL, relevance 0

**Composite score:**
```
composite = cred×0.50 + rel×0.30 + rec×0.20   (most claim types)
composite = cred×0.65 + rel×0.35               (HISTORICAL — recency ignored)
```

Sort by composite desc, take top 5. Display summary = `snippet[:500]`.

---

## Stages 4a & 4b — Context Analysis + Intra-Conflict (concurrent per claim)

These two run **at the same time** on the top-5 ranked sources.

### 4a — Context Analysis (`context_analysis.py`)

**Goal:** Detect if the sources are missing material context that would change interpretation.

**How:** LLM checks for 4 omission types:
- Absolute numbers without base rates ("X deaths" without per-capita)
- Cherry-picked time windows
- Comparative claims without a baseline
- Statistics without methodology

Returns `"Context missing: <1 sentence>"` or `None`. Output > 300 chars or wrong prefix → coerced to `None` (hallucination guard). Any failure → `None` (conservative default; never suppresses a verdict).

### 4b — Intra-Conflict Detection (`intra_claim_conflict.py`)

**Goal:** Detect if credible sources for this single claim contradict each other.

**How:**
1. Filter to sources with `credibility_score > 6.0` (hardcoded — deterministic, never LLM-set)
2. If < 2 eligible sources → conservative default (`intra_conflict=False, severity=0.0`)
3. LLM conflict detection (soft 1.5 s) → `{intra_conflict, severity ∈ [0,1], conflict_pairs}`
4. Validate pair URLs against input; clamp severity; reject hallucinated URLs
5. Any failure → conservative default

**Severity guide:** 0.5 = minor inconsistency, 0.7 = meaningful contradiction, 0.9+ = direct high-authority opposition.

---

## Stage 5 — Cross-Reference (`cross_reference.py`)

**Goal:** Detect conflicts *across* different claims' evidence (e.g. source A supports claim 1 but contradicts claim 2).

**Only runs when ≥ 2 claims were processed.**

**How:**
1. Builds a URL lookup + per-claim source payload
2. LLM cross-reference detection (soft 2.5 s)
3. Hallucination guard: validate claim IDs, reject `url_a == url_b` (self-conflict), reject same-claim pairs
4. **Deterministic severity weighting:** `severity_final = severity_llm × (mean_credibility / 10.0)` — high-credibility source conflicts are amplified, low-credibility ones dampened

Returns `list[ConflictPair]`; empty on failure or guard rejection.

---

## Stage 6 — Verdict Synthesis (`verdict_synthesizer.py`)

**Goal:** Produce a final `ClaimVerdict` per claim using hybrid deterministic + LLM logic.

### Step 1 — Compute deterministic metrics (no LLM)
```
n                   = number of top-5 sources actually available
support_score       = (sources with role SUPPORTING) / n
contradiction_score = (sources with role CONTRADICTING) / n
context_risk        = 1.0 if context_gap else 0.0
avg_credibility     = mean(composite_score of top-5)
agreement_factor    = 1.0 (no contradiction) | 0.6 (some) | 0.3 (majority contradiction)
confidence          = round((avg_credibility / 10.0) × agreement_factor, 2)
```

### Step 2 — Apply §9.3 verdict rules (deterministic, priority order)

| Priority | Verdict | Condition |
|----------|---------|-----------|
| 1st | **DISPUTED** | `intra_conflict_severity ≥ 0.5` OR any `ConflictPair.severity ≥ 0.6` |
| 2nd | **MISLEADING_CONTEXT** | `context_risk = 1.0` AND NOT majority contradiction |
| 3rd | **FALSE** | `contradiction_score ≥ 0.6` AND `support_score < 0.2` AND `avg_cred ≥ 5.0` |
| 4th | **VERIFIED** | `support_score ≥ 0.6` AND `contradiction_score < 0.2` AND `intra_conflict_severity < 0.5` AND `context_risk = 0.0` AND `avg_cred ≥ 6.0` |
| 5th | **UNVERIFIABLE** | Fallback; or if `n < 2` or `avg_cred < 4.0` (LLM skipped entirely) |

**The rule verdict is final. LLM cannot override it.**

### Step 3 — Primary LLM Judge (temp=0, soft 2 s)

LLM is given the claim, sources, and metrics. Returns `{verdict, confidence, reasoning}`. The reasoning is used for the `reasoning_chain` shown in the UI. The LLM's verdict is **discarded** if the deterministic rule already decided.

### Step 4 — Conflict Arbiter (conditional, soft 1.5 s)

Only triggered when `intra_conflict_severity ≥ 0.5` or a cross-conflict has `severity ≥ 0.6`. LLM adjudicates the best-evidence pair to produce an explanation. Adds to reasoning chain.

### Step 5 — Hallucination guard on reasoning

`_remove_hallucinated_urls()` strips any URLs in the reasoning chain that weren't in the input sources.

---

## Response Assembly

Orchestrator collects all `ClaimVerdict`s and builds `VerificationResult`:

```json
{
  "request_id": "...",
  "claims_processed": 3,
  "verdicts": [ ClaimVerdict, ... ],
  "inter_claim_conflicts": [ ConflictPair, ... ],
  "pipeline_duration_ms": 4821,
  "cache_hit": false
}
```

`main.py` stores this in the cache, increments Prometheus metrics, and returns it.

---

## Failure Handling Summary

| What fails | What happens |
|-----------|-------------|
| Extraction LLM parse error | Returns `[]` → 422 `no_claims` |
| Extraction provider down | Returns `"llm_unavailable"` → 503 |
| Language not English | Returns `"language_not_supported"` → 422 |
| Single claim times out (> 8 s) | That claim → UNVERIFIABLE; others continue |
| Retrieval returns 0 sources | Verdict fast-paths to UNVERIFIABLE |
| Context analysis fails | Returns `None`; no context_gap in verdict |
| Intra-conflict fails | Conservative default (no conflict) |
| Cross-reference fails | Empty list; no inter_claim_conflicts |
| Verdict LLM fails | `error_flag` set on ClaimVerdict; deterministic rule still applied |
| All claims fail | Sidebar shows single top-level Retry button (not N error cards) |

---

## One-Line Summary per Stage

```
Stage 1 — extract_claims:       text → ≤6 falsifiable Claim objects          [deterministic + LLM]
Stage 2 — retrieve_evidence:    claim → 20–30 RawSource objects               [Serper/Brave + page fetch]
Stage 3 — rank_evidence:        sources → top-5 RankedSource with scores      [deterministic + LLM]
Stage 4a — analyse_context:     sources → context gap string or None          [LLM]
Stage 4b — detect_intra_conflict: sources → conflict severity 0–1             [deterministic threshold + LLM]
Stage 5 — cross_reference:      all claims' sources → inter-claim conflicts   [LLM, ≥2 claims only]
Stage 6 — synthesise_verdict:   everything → ClaimVerdict with rule + reason  [deterministic rules + LLM]
```
