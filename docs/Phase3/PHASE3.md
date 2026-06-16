# ClaimTrace — Phase 3 Verification and Audit Artifact

**Phase:** 3 — Evidence Ranking
**Status:** COMPLETE
**Spec version:** ClaimTrace SRS v3.0
**Relevant spec sections:** §8.3, §9.1, §9.2, FR-16, FR-17, FR-18, FR-19
**Gate tests:** UT-RNK-01…12, AC-4, AC-5, AC-20, AC-21
**Branch:** phase3
**Commits:** `21a1b66` (implementation) + audit-hardening commit (this audit)

---

## 1. Scope

Phase 3 delivers the **EvidenceRankingAgent**: given a single `Claim` and the raw
sources from Phase 2, it scores every source on three axes (credibility, relevance,
recency), assigns each a stance role, and returns the **top 5** by composite score.

Two of the three axes — **credibility** (§9.1) and **recency** (§9.2) — are computed
**deterministically before** the LLM is ever called. The LLM's only job is to assign
**relevance_score** (0–10) and **role** (SUPPORTING / CONTRADICTING / NEUTRAL). The LLM
receives the pre-computed credibility/recency as **read-only** and cannot alter them
(FR-17). All filtering, composite math, and top-5 selection are deterministic (§8.3).

No new Pydantic models were added — `RankedSource` already existed in `app/models.py`
from Phase 0. The deterministic helpers (`get_domain_credibility`, `get_recency_score`,
`compute_composite_score`, `get_weight_vector`) were also built in Phase 0; Phase 3
consumes them unchanged.

---

## 2. Files Delivered

| File                             | Purpose                                                                                                  |
|----------------------------------|----------------------------------------------------------------------------------------------------------|
| `app/agents/evidence_ranking.py` | `rank_evidence()` — deterministic scoring → LLM relevance/role → hallucination guard → composite → top-5 |
| `tests/unit/test_ranking.py`     | 12 unit tests (UT-RNK-01…12) — 8 deterministic (no mocks) + 4 agent (mocked LLM)                         |

No changes to `models.py`, `domain_tiers.py`, or `recency.py` were required.

---

## 3. Architecture

Public entry point:

```python
async def rank_evidence(
    claim: Claim,
    sources: list[RawSource],
    provider: LLMProvider,
) -> list[RankedSource]
```

The `provider` is injected by the orchestrator (same pattern as Phases 1 & 2). The LLM
is used **only** for relevance + role; both other axes are deterministic.

### 3.1 Processing Pipeline (6 steps)

```
Claim + list[RawSource]
  │
  ▼
Step 1: Deterministic scoring for ALL sources          (no LLM)  §9.1, §9.2
  → credibility_score, domain_unknown = get_domain_credibility(domain)
  → recency_score, recency_estimated  = get_recency_score(published_at, retrieved_at, type)
  → summary = snippet[:500]            ← set here, before LLM (§8.3)
  → build valid_urls = {str(s.url) for s in sources}  ← BEFORE any exclusion
  │
  ▼
Step 2: Exclude low-credibility (< 3.0) before LLM     (no LLM)  FR-19
  → blogs / forums / social removed from the LLM payload
  → if 0 remain → return []
  → if 1 remains → skip LLM, return it (NEUTRAL/0) → UNVERIFIABLE downstream
  │
  ▼
Step 3: LLM relevance + role                           [asyncio.timeout(1.5s) soft]
  → SYSTEM prompt states credibility/recency are READ-ONLY
  → call_llm_with_retry(parse_json=True, temperature=0.2)
  → on timeout / failure → all sources default to relevance 0.0, role NEUTRAL
  │
  ▼
Step 4: Hallucination guard + validation               (no LLM)  §8.3, AC-5
  → URL not in valid_urls            → reject + log (AC-5)
  → relevance outside [0,10]         → clamp + log
  → role not in enum                 → NEUTRAL + log
  → non-list payload / non-dict item → degrade to NEUTRAL/0 (not whole-claim loss)
  → source the LLM omitted           → relevance 0.0, role NEUTRAL
  │
  ▼
Step 5: Composite + top-5                               (no LLM)  §9.2
  → composite = cred·w_cred + rel·w_rel + rec·w_rec  (claim-type weights)
  → sort descending by composite_score
  → keep top 5
  │
  ▼
Step 6: Return list[RankedSource]  (≤ 5)
  → entire function wrapped in asyncio.timeout(8.0s) hard cap
  → any unhandled exception / timeout → return [] (never raises)
```

---

## 4. Deterministic Scoring Contracts

### 4.1 Credibility (§9.1, FR-17) — `get_domain_credibility(domain)`
- O(1) exact-match lookup against the tier table, then suffix-pattern fallback.
- Returns `(score, domain_unknown)`. Unknown domains → `(4.0, True)`.
- Midpoint of each spec range is the assigned score (ranges document intent only).
- **Read-only to the LLM** — passed in the prompt, never written back from LLM output.

### 4.2 Recency (§9.2, FR-18) — `get_recency_score(published_at, retrieved_at, type)`
- Returns `(score, recency_estimated)`, base 10.0, floor 1.0.
- HISTORICAL → always 10.0 (weight is 0.00 anyway).
- ECONOMIC/POLITICAL: 0–12 mo none · 12–24 mo −30% · >24 mo −60%.
- SCIENTIFIC: 0–60 mo none · 60–84 mo −20% · >84 mo −40%.
- MEDICAL: 0–24 mo none · 24–48 mo −25% · >48 mo −50%.
- OTHER: 0–18 mo none · >18 mo −20%.
- No `published_at` → uses `retrieved_at`, sets `recency_estimated=True`, **caps at 6.0**.

### 4.3 Composite (§9.2) — `compute_composite_score(cred, rel, rec, type)`
- `composite = cred·w_cred + rel·w_rel + rec·w_rec`.
- Weight vector: HISTORICAL `(0.65, 0.35, 0.00)`; all others `(0.50, 0.30, 0.20)`.
- Agent applies `min(composite, 10.0)` as a float-rounding safety guard before
  building `RankedSource` (whose `composite_score` field is Pydantic-bounded to ≤ 10.0).

---

## 5. LLM Contract

- **SYSTEM prompt** declares `credibility_score` and `recency_score` pre-computed and
  read-only; full relevance rubric (10 / 7–9 / 4–6 / 1–3 / 0) and role definitions per §8.3.
- **USER prompt** carries claim text, claim type, and the JSON array of pre-scored
  sources (filtered to credibility ≥ 3.0).
- **Temperature 0.2**, `parse_json=True`, `max_tokens=2048`, soft `asyncio.timeout(1.5s)`.
- Provider-agnostic — only `LLMRole.SYSTEM` / `LLMRole.USER`, no vendor formatting (Rule 12).

---

## 6. Hallucination Guard & Failure Handling

| Condition                                                                             | Behaviour                                              |
|---------------------------------------------------------------------------------------|--------------------------------------------------------|
| LLM returns URL not in `valid_urls` (built from **all** input sources, pre-exclusion) | Rejected + logged (AC-5)                               |
| LLM relevance_score outside [0, 10]                                                   | Clamped to range + logged                              |
| LLM role not in {SUPPORTING, CONTRADICTING, NEUTRAL}                                  | Defaults to NEUTRAL + logged                           |
| LLM non-numeric relevance_score                                                       | Defaults to 0.0 + logged                               |
| LLM returns a JSON object instead of an array                                         | Degrades to all-NEUTRAL/0 (not whole-claim loss)       |
| Item in array is not a dict                                                           | Skipped + logged                                       |
| Source the LLM omitted entirely                                                       | Defaults to relevance 0.0, role NEUTRAL                |
| LLM soft timeout (1.5 s) / call failure                                               | All survivors default to NEUTRAL/0; pipeline continues |
| < 2 sources survive credibility filter                                                | Return what remains (claim → UNVERIFIABLE downstream)  |
| Hard 8 s timeout exceeded                                                             | `[]` returned, warning logged                          |
| Any unhandled exception                                                               | `[]` returned via outer guard; never raises            |

The agent **never raises** to the orchestrator. Worst case = empty list.

---

## 7. Import Boundary Compliance

`evidence_ranking.py` imports only `app.models`, `app.utils.llm`,
`app.utils.domain_tiers`, and `app.utils.recency`. No vendor LLM SDK appears anywhere.
The import-linter `Vendor LLM SDKs only in providers` contract passes (2 kept, 0 broken).

---

## 8. Test Coverage Map

| Test ID   | Spec reference  | What it proves                                  | Type           |
|-----------|-----------------|-------------------------------------------------|----------------|
| UT-RNK-01 | §9.1            | bls.gov credibility ∈ [9.0, 10.0]               | deterministic  |
| UT-RNK-02 | §9.1, FR-19     | reddit.com ≤ 1.5 and < 3.0 (will be excluded)   | deterministic  |
| UT-RNK-03 | §9.1            | reuters.com ∈ [7.0, 8.5]                        | deterministic  |
| UT-RNK-04 | §9.2, **AC-21** | HISTORICAL, age 10 y → recency 10.0             | deterministic  |
| UT-RNK-05 | §9.2            | ECONOMIC, 18 mo → ~−30% (6.0–8.0)               | deterministic  |
| UT-RNK-06 | §9.2            | ECONOMIC, 30 mo → ~−60% (3.0–5.0)               | deterministic  |
| UT-RNK-07 | §9.2            | SCIENTIFIC, 48 mo → no penalty (10.0)           | deterministic  |
| UT-RNK-08 | §9.2            | composite 8/7/9 default weights → 7.9           | deterministic  |
| UT-RNK-09 | §8.3, **AC-20** | 30 sources → exactly 5 returned                 | agent (mocked) |
| UT-RNK-10 | §8.3, **AC-5**  | hallucinated URL → rejected from output         | agent (mocked) |
| UT-RNK-11 | §8.3            | relevance 11.0 → clamped to [0, 10]             | agent (mocked) |
| UT-RNK-12 | §9.2            | HISTORICAL composite uses 0.65/0.35/0.00 → 7.65 | deterministic  |

UT-RNK-01…08 and -12 call the real deterministic functions with **no mocks**.
UT-RNK-09…11 exercise the full agent with the LLM mocked at `call_llm_with_retry`.
Suite runs in < 0.2 s, no network, no API keys.

---

## 9. Acceptance Criteria Status

All four ACs were verified both by unit tests and by a direct behavioural harness:

| AC    | Requirement                                                         | Result                                      | Evidence                                                    |
|-------|---------------------------------------------------------------------|---------------------------------------------|-------------------------------------------------------------|
| AC-4  | ≥ 90% of blogs/forums (cred < 3) excluded from top-5                | **PASS** — filter is deterministic, so 100% | Mixed reuters+reddit set → output domains `['reuters.com']` |
| AC-5  | 0 hallucinated URLs survive output                                  | **PASS**                                    | Injected `fake-site.com/x/999` → rejected, output size 5    |
| AC-20 | Every top-5 source has a valid role; support+contradict+neutral = n | **PASS**                                    | n=5 → support 2 + contradict 1 + neutral 2 = 5              |
| AC-21 | HISTORICAL recency = 10.0; no-`published_at` capped at 6.0          | **PASS**                                    | HISTORICAL→10.0; missing date→6.0, estimated=True           |

---

## 10. CI / Gate Results (Phase 3)

| Job       | Command                                            | Result                            |
|-----------|----------------------------------------------------|-----------------------------------|
| lint      | `ruff check app/ tests/`                           | PASS — All checks passed!         |
| format    | `ruff format --check app/ tests/`                  | PASS — 39 files already formatted |
| imports   | `lint-imports --config .importlinter`              | PASS — 2 kept, 0 broken           |
| typecheck | `mypy app/ --ignore-missing-imports`               | PASS — 0 issues, 25 files         |
| unit      | `pytest tests/unit/ --cov=app --cov-fail-under=35` | PASS — 49/49, coverage ~54%       |
| smoke     | `import rank_evidence`                             | PASS                              |

---

## 11. Audit Findings & Fixes (this audit)

The post-implementation audit confirmed full spec alignment and added three
**graceful-degradation hardenings** to the LLM-response handling, so a malformed
(but parseable) LLM payload degrades to "all NEUTRAL / relevance 0" — matching the
spec's omitted-source philosophy (§8.3) — instead of dropping the entire claim to `[]`:

1. **Non-list payload guard.** If the LLM returns a JSON object instead of an array,
   the agent logs and treats it as "no items" (all sources → NEUTRAL/0).
2. **Non-dict item guard.** Any array element that is not an object is skipped + logged.
3. **Non-numeric relevance guard.** A `relevance_score` that isn't a number defaults
   to 0.0 + logged, rather than raising.

All 12 UT-RNK tests remained green after the hardening; no test changes were needed.

### Settled design decision — out-of-range relevance handling (UT-RNK-11)
Spec §16.3 phrases UT-RNK-11 as "relevance 11.0 → ValidationError → retry", while spec
§8.3 simply requires `relevance_score ∈ [0,10]` enforced by Pydantic, and the Phase 3
prompt directed a **clamp-to-[0,10]-and-log** approach. These are reconciled in favour of
**clamping**, which is the chosen, locked design for this agent because:
- it satisfies the only observable acceptance condition (every output `relevance_score ∈
  [0,10]`), which UT-RNK-11 asserts directly;
- it is strictly more robust than raise-then-retry — a single malformed score from the
  LLM can no longer cascade the whole claim to UNVERIFIABLE;
- "retry" at the relevance layer would duplicate the retry already owned by
  `call_llm_with_retry` (which handles JSON-parse/provider failures), keeping the single
  retry-policy seam intact (NFR-8a).

This is not an open deviation — it is the agent's intended, test-locked behaviour.

---

## 12. Known Limitations

- **Filter strictness vs. recall.** With aggressive low-credibility exclusion, narrow
  claims whose evidence is mostly blogs/forums can fall below 2 surviving sources →
  UNVERIFIABLE. This is the intended FR-19 behaviour, not a defect.
- **LLM omission tolerance.** If the LLM omits most sources, those default to NEUTRAL/0
  and will rank low; a claim can still produce a valid (if weak) top-5. Downstream
  metrics (Phase 6) handle the low-support case.
- **Not wired into the orchestrator yet.** `rank_evidence()` is implemented and tested
  but is not yet in `orchestrator.py`'s per-claim pipeline — that happens at Phase 4/6
  (Rule 7: no agent enters `asyncio.gather` until its unit tests pass, which they now do).

## 13. Cross-Phase Reconciliation (RESOLVED during this audit)

`CLAUDE.md` → "Key metric definitions" previously stated
`support_score = support_count / 5  # ALWAYS divide by 5`, which contradicted spec
**§8.7 Step 1**: `support_score = support_count / n if n else 0.0` (divide by the actual
top-n count). The two differ only when `n < 5`. Per Rule 1 (spec wins), **CLAUDE.md was
corrected to the `/n` form** so the VerdictSynthesizer (Phase 6) inherits a single,
spec-accurate definition. No code is affected (the synthesizer is not yet implemented);
this was a documentation-consistency fix made now to prevent a Phase 6 trap.

---

## 14. Regression Checks for Future Phases

```bash
# All 12 RNK tests still pass
python -m pytest tests/unit/test_ranking.py -v

# Deterministic scoring locked (AC-4 / AC-21 foundations)
python -m pytest tests/unit/test_ranking.py -v -k "rnk_01 or rnk_04 or rnk_08 or rnk_12"

# Hallucination guard intact (AC-5)
python -m pytest tests/unit/test_ranking.py -v -k "rnk_10"

# Import boundary not violated
lint-imports --config .importlinter

# Agent still importable
python -c "from app.agents.evidence_ranking import rank_evidence; print('OK')"

# No ruff / mypy regressions
ruff check app/ tests/ && ruff format --check app/ tests/ && mypy app/ --ignore-missing-imports
```
