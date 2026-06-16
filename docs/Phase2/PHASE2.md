# ClaimTrace — Phase 2 Verification and Audit Artifact

**Phase:** 2 — Evidence Retrieval
**Status:** COMPLETE
**Spec version:** ClaimTrace SRS v3.0
**Relevant spec sections:** §8.2, FR-13, FR-14, FR-15, NFR-8, NFR-3
**Gate tests:** UT-ERA-01…08, AC-8
**Branch:** phase2
**Commits:** `146b88d` (implementation) + `0ec164b` (audit fixes)

---

## 1. Scope

Phase 2 delivers the **EvidenceRetrievalAgent** plus its two HTTP search wrappers.

Given a single `Claim`, the agent generates 3 targeted search queries (LLM), executes them concurrently against Serper, falls back to Brave if Serper fails entirely, then deduplicates and cleans the results into a list of `RawSource` objects for the ranking stage. It performs **no** evidence scoring — that is Phase 3. Its job is recall: surface 20–30 candidate sources and defer all filtering/judgement downstream.

---

## 2. Files Delivered

| File                               | Purpose                                                                    |
|------------------------------------|----------------------------------------------------------------------------|
| `app/utils/serper.py`              | Serper POST wrapper, error types, tracking-param stripping, result parser  |
| `app/utils/brave.py`               | Brave GET fallback wrapper, error types, result parser                     |
| `app/agents/evidence_retrieval.py` | `retrieve_evidence()` — orchestrates query gen → search → fallback → dedup |
| `tests/unit/test_retrieval.py`     | 8 unit tests (UT-ERA-01…08), all HTTP + LLM mocked                         |
| `requirements.txt`                 | Added `python-dateutil>=2.9.0` for date parsing                            |

No new Pydantic models were added — `RawSource` already existed in `app/models.py` from Phase 0.

---

## 3. Architecture

Public entry point:

```python
async def retrieve_evidence(
    claim: Claim,
    provider: LLMProvider,
    serper_api_key: str,
    brave_api_key: str | None = None,
) -> list[RawSource]
```

The `provider` is injected by the orchestrator (same pattern as Phase 1). The LLM is used **only** for query generation; every HTTP call is deterministic.

### 3.1 Processing Pipeline (6 steps)

```
Claim
  │
  ▼
Step 1: LLM query generation  (the ONLY LLM call)
  → build SYSTEM+USER messages (claim text + type)
  → call_llm_with_retry(parse_json=True, temperature=0.2)
  → parse JSON array of 3 strings
  → on any failure → deterministic fallback queries
  │
  ▼
Step 2: 3 concurrent Serper queries          [asyncio.timeout(2.0s) soft]
  → asyncio.gather(search_serper × 3)
  → each query wrapped in _serper_query_safe (429/5xx → [] for that query)
  → collect all raw organic dicts
  │
  ▼
Step 3: Brave fallback                        [only if Serper yielded 0 results]
  → if serper_failed AND brave_api_key set:
      await asyncio.sleep(0.5)   # 500ms delay (FR-14)
      asyncio.gather(search_brave × 3)         [asyncio.timeout(2.0s) soft]
  │
  ▼
Step 4: Parse to RawSource
  → parse_brave_results(...) if Brave was used, else parse_serper_results(...)
  → retrieved_at = datetime.now(timezone.utc)
  │
  ▼
Step 5: Dedup + clean  (FR-15)
  → dedup by normalised URL (lowercase, strip tracking params, strip trailing /)
  → belt-and-suspenders snippet < 20 char drop
  → cap at 30 sources
  │
  ▼
Step 6: Return list[RawSource]
  → entire body wrapped in asyncio.timeout(8.0s) hard cap (NFR-3)
  → any unhandled exception / timeout → return [] (never raises)
```

---

## 4. Search Wrapper Contracts

### 4.1 Serper (`app/utils/serper.py`)
- **Endpoint:** `POST https://google.serper.dev/search`, header `X-API-KEY`, body `{"q", "num"}`, 5s httpx timeout.
- **Errors:** HTTP 429 → `SerperRateLimitError`; HTTP 5xx or `httpx.TimeoutException` → `SerperServerError`.
- **Returns:** raw `organic` array (tracking params already stripped from each `link`).
- **`parse_serper_results`:** maps to `RawSource`; drops snippets < 20 chars and non-HTTP(S) URLs; parses `date` via `dateutil` → **tz-aware UTC**.

### 4.2 Brave (`app/utils/brave.py`)
- **Endpoint:** `GET https://api.search.brave.com/res/v1/web/search`, headers `Accept` + `X-Subscription-Token`, params `q` + `count`, 5s timeout.
- **Errors:** 429 → `BraveRateLimitError`; 5xx / timeout → `BraveServerError`.
- **Returns:** raw `web.results` array (tracking params stripped from each `url`).
- **`parse_brave_results`:** maps `description`→snippet; parses `page_age`/`age` → **tz-aware UTC**; same drop rules. Reuses `strip_tracking_params` from `serper.py`.

### 4.3 Tracking parameters stripped (FR-15)
`utm_source`, `utm_medium`, `utm_campaign`, `utm_term`, `utm_content`, `fbclid`, `gclid`, `ref`

---

## 5. Failure Modes and Handling

| Failure                                                 | Behaviour                                                                             |
|---------------------------------------------------------|---------------------------------------------------------------------------------------|
| LLM query generation fails (parse error, provider down) | Deterministic fallback queries: claim text + "official statistics" + "research study" |
| One Serper query returns 429/5xx                        | That query yields `[]`; other two proceed (no abort)                                  |
| All 3 Serper queries fail / return nothing              | `serper_failed=True` → Brave fallback (if key set)                                    |
| Serper soft 2s timeout                                  | Treated as Serper failure → Brave fallback path                                       |
| Brave also fails / returns nothing                      | Empty list returned → claim → UNVERIFIABLE downstream                                 |
| `brave_api_key` is `None` and Serper fails              | Empty list returned (no fallback attempted)                                           |
| Hard 8s timeout exceeded                                | `[]` returned, warning logged (NFR-3)                                                 |
| Any unhandled exception                                 | `[]` returned via outer `except`; never raises                                        |

The agent **never raises** to the orchestrator. Total failure = empty list.

---

## 6. Import Boundary Compliance

`evidence_retrieval.py` imports only `app.models`, `app.utils.llm`, `app.utils.serper`, `app.utils.brave`. The HTTP wrappers import `httpx`, `dateutil`, and `app.utils.domain_tiers` (for `normalize_domain`). No vendor LLM SDK appears anywhere in Phase 2. The import-linter `Vendor LLM SDKs only in providers` contract passes.

---

## 7. Test Coverage Map

| Test ID   | Spec reference         | What it proves                                                  |
|-----------|------------------------|-----------------------------------------------------------------|
| UT-ERA-01 | §8.2, FR-14            | 25 Serper results → ≥ 20 sources returned                       |
| UT-ERA-02 | FR-15                  | Duplicate URLs across queries → deduplicated output, no repeats |
| UT-ERA-03 | FR-15                  | Empty/short snippets removed; all survivors ≥ 20 chars          |
| UT-ERA-04 | FR-14, NFR-8, **AC-8** | Serper 429 → Brave fallback invoked                             |
| UT-ERA-05 | FR-14, NFR-8           | Serper 429 + Brave 500 → `[]`, no exception                     |
| UT-ERA-06 | FR-15                  | Tracking params (`utm_*`, `ref`) stripped from output URLs      |
| UT-ERA-07 | FR-13                  | 3 generated queries → `search_serper` called exactly 3×         |
| UT-ERA-08 | §8.2, FR-18            | Result with `date` → `published_at` populated **and tz-aware**  |

All 8 tests mock both the LLM (`call_llm_with_retry`) and HTTP (`search_serper`/`search_brave`). No real network, no real API keys. Suite < 3 s.

---

## 8. Acceptance Criteria Status

| AC   | Requirement                                                                                 | Result                                                                  |
|------|---------------------------------------------------------------------------------------------|-------------------------------------------------------------------------|
| AC-8 | Brave fallback activates within 600ms of a simulated Serper 429; run completes with sources | PASS — UT-ERA-04 verifies fallback invocation; 500ms delay is per FR-14 |

---

## 9. CI Gate Results (Phase 2)

Results at commit `0ec164b`:

| Job         | Command                                            | Result                     |
|-------------|----------------------------------------------------|----------------------------|
| lint        | `ruff check` + `ruff format --check`               | PASS                       |
| imports     | `lint-imports --config .importlinter`              | PASS — 2 kept, 0 broken    |
| typecheck   | `mypy app/ --ignore-missing-imports`               | PASS — 0 errors, 24 files  |
| unit        | `pytest tests/unit/ --cov=app --cov-fail-under=35` | PASS — 37/37, coverage 51% |
| integration | `pytest tests/integration/`                        | PASS (placeholder)         |
| contract    | `pytest tests/contract/`                           | PASS (placeholder)         |
| build       | import `app.models` + `app.main`                   | PASS                       |

---

## 10. Audit Findings & Fixes (commit `0ec164b`)

Two issues were found during the post-implementation audit and fixed before sign-off:

1. **Timezone-naive `published_at` (latent Phase 3 crash).** `dateutil.parser.parse()` returns naive datetimes, but `retrieved_at` is tz-aware UTC. Phase 3 recency math (`retrieved_at - published_at`, §9.2) raises `TypeError` when mixing naive and aware datetimes. No Phase 2 test caught it because Phase 2 never invokes recency. **Fix:** both parse functions now coerce parsed dates to tz-aware UTC; UT-ERA-08 asserts `published_at.tzinfo is not None`.
2. **Dead code / redundancy.** Removed unused `_run_serper_query`; simplified a redundant `except (LLMParseError, JSONDecodeError, Exception)` to `except Exception`.

---

## 11. Known Limitations

- **Recall vs. `num_results=10`:** each query requests 10 results, so 3 queries yield ≤ 30 raw; after dedup the unique count can fall below the 20–30 target on narrow claims. The spec phrases this as a *target*, not a floor, so this is acceptable for V1.
- **No Serper self-retry:** per the phase prompt, the "retry after 500ms" is implemented as a Brave fallback, not a second Serper attempt. Matches the prompt design; the spec wording (FR-14) could also be read as a Serper self-retry.
- **`date` parsing best-effort:** Serper/Brave date strings vary; unparseable dates set `published_at=None` (source still kept, recency falls back to estimated path in Phase 3).
- **Not wired into orchestrator yet:** `retrieve_evidence()` is implemented and tested but not yet in `orchestrator.py`'s `asyncio.gather` — that happens at Phase 4/6.

---

## 12. Regression Checks for Future Phases

```bash
# All 8 ERA tests still pass
python -m pytest tests/unit/test_retrieval.py -v

# tz-aware invariant intact (guards Phase 3 recency)
python -m pytest tests/unit/test_retrieval.py -v -k "era_08"

# Import boundary not violated
lint-imports --config .importlinter

# Wrappers + agent still importable
python -c "from app.agents.evidence_retrieval import retrieve_evidence; print('OK')"
python -c "from app.utils.serper import search_serper; from app.utils.brave import search_brave; print('OK')"

# No ruff / mypy regressions
ruff check app/ tests/ && ruff format --check app/ tests/ && mypy app/ --ignore-missing-imports
```
