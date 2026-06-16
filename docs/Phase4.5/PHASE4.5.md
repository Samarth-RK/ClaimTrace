# ClaimTrace — Phase 4.5 Verification and Audit Artifact

**Phase:** 4.5 — Intra-Claim Conflict Detection
**Status:** COMPLETE
**Spec version:** ClaimTrace SRS v3.0
**Relevant spec sections:** §8.5, §7.4, §13.2, FR-22, FR-24, NFR-6
**Gate tests:** UT-ICA-01…06 (+ UT-ICA-07 added during audit), IT-05, IT-06
**Branch:** phase4-5
**Commit:** `c87ee41` (implementation); UT-ICA-07 + this audit folded into the audit commit

---

## 1. Scope

Phase 4.5 delivers the **IntraClaimConflictAgent**: given a single `Claim` and its
top-5 `RankedSource` list from Phase 3, it determines whether any two **credible**
sources (credibility_score > 6.0) reach conflicting conclusions about that claim. It
emits a structured `IntraConflictResult` — a **signal only**. It does **not** decide a
verdict (FR-24); the DISPUTED threshold (severity ≥ 0.5) is applied later by the
VerdictSynthesizer in Phase 6 (§9.3), never here.

Phase 4.5 also rewires the orchestrator's per-claim block so that context analysis
(Phase 4) and intra-conflict detection (Phase 4.5) run **concurrently** via
`asyncio.gather` — both consume the same `ranked_sources` and neither depends on the
other's output (§13.2: `context ‖ intra-conflict`).

No new Pydantic models were added — `IntraConflictResult` and `SourcePair` already
existed in `app/models.py` from Phase 0 (§7.4).

---

## 2. Files Delivered

| File                                 | Change       | Purpose                                                                                                                                                                        |
|--------------------------------------|--------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `app/agents/intra_claim_conflict.py` | **new**      | `detect_intra_conflict()` — deterministic cred>6.0 pre-filter → LLM conflict detection → URL hallucination guard → conservative default on failure                             |
| `app/orchestrator.py`                | **modified** | `_process_single_claim()` now runs `analyse_context` ‖ `detect_intra_conflict` via `asyncio.gather`; `intra_conflict_result` added to the success path and both fallback dicts |
| `tests/unit/test_intra_conflict.py`  | **new**      | 6 unit tests (UT-ICA-01…06), LLM mocked                                                                                                                                        |
| `tests/integration/test_pipeline.py` | **modified** | IT-05, IT-06 appended (existing IT-01/02/09 untouched)                                                                                                                         |
| `CLAUDE.md`, `docs/CODEMAP.md`       | **modified** | Phase 4.5 marked COMPLETE; status rows + pipeline shape updated                                                                                                                |

No changes to `models.py` were required.

---

## 3. Architecture

Public entry point:

```python
async def detect_intra_conflict(
    claim: Claim,
    ranked_sources: list[RankedSource],
    provider: LLMProvider,
) -> IntraConflictResult
```

The `provider` is injected by the orchestrator (same pattern as all prior agents).

### 3.1 Processing Pipeline (5 steps)

```
Claim + list[RankedSource] (top 5)
  │
  ▼
Step 1: Credibility threshold pre-filter            (no LLM)  §8.5 Deterministic
  → eligible = [s for s in ranked_sources if s.credibility_score > 6.0]
  → 6.0 is a hardcoded constant (_CREDIBILITY_THRESHOLD); never configurable, never LLM-set
  → if len(eligible) < 2 → return conservative default IMMEDIATELY (no LLM call)
  │
  ▼
Step 2: Build eligible-source payload               (no LLM)
  → {url, title, summary, credibility_score, role} per eligible source
  → valid_urls = {item["url"] for item in eligible_sources}
  │
  ▼
Step 3: LLM conflict detection                      [asyncio.timeout(1.5s) soft, §13.2]
  → SYSTEM prompt defines "conflict" + severity rubric (0.5 / 0.7 / 0.8+ / 1.0)
  → call_llm_with_retry(parse_json=True, temperature=0.2, max_tokens=1024)
  │
  ▼
Step 4: Hallucination guard + validation            (no LLM)  §8.5 Hallucination Guard
  → severity outside [0,1]        → clamp + log
  → pair URL (a or b) ∉ valid_urls → reject the whole pair + log
  → all pairs rejected (but LLM returned some) → conservative default
  → SourcePair / IntraConflictResult Pydantic-validated
  → intra_conflict = LLM_flag AND at least one validated pair survives
  │
  ▼
Step 5: Return IntraConflictResult
  → on ANY exception (timeout, LLM failure, parse, Pydantic) → conservative default
  → never raises to caller
```

**Conservative default** (used everywhere a failure or insufficiency occurs):
```python
IntraConflictResult(claim_id=claim.id, intra_conflict=False, severity=0.0, conflict_pairs=[])
```

### 3.2 Orchestrator wiring (§12 Phase 4.5, §13.2)

Inside `_process_single_claim`, after ranking, context and conflict now run together:

```python
context_gap, intra_conflict_result = await asyncio.gather(
    analyse_context(claim=claim, ranked_sources=ranked_sources, provider=provider),
    detect_intra_conflict(claim=claim, ranked_sources=ranked_sources, provider=provider),
)
```

The per-claim success dict and **both** fallback dicts (timeout + general exception)
carry an `intra_conflict_result` key. On the failure paths it is the conservative
default, so a per-claim failure can never fabricate a conflict.

---

## 4. Deterministic Contract (the part the LLM cannot touch)

| Rule                                          | Value                               | Source                    |
|-----------------------------------------------|-------------------------------------|---------------------------|
| Conflict-eligibility credibility threshold    | `> 6.0`, hardcoded constant         | §8.5 Deterministic        |
| Minimum eligible sources to even call the LLM | `2`                                 | §8.5 (need 2 to conflict) |
| DISPUTED severity threshold (≥ 0.5)           | **NOT applied here** — Phase 6 only | §8.5, §9.3                |
| Soft LLM budget                               | `asyncio.timeout(1.5s)`             | §13.2                     |

The threshold is `>` (strictly greater than) 6.0 — a source at exactly 6.0 is **not**
eligible, matching UT-ICA-03's "cred ≤ 5.9 → not flagged" intent and the spec's
"credibility_score > 6.0" wording.

---

## 5. LLM Contract

- **SYSTEM prompt** defines what counts as a conflict (A supports ∧ B contradicts, or
  directly contradictory facts about the same subject), what **not** to flag (different
  aspects, different time periods, more-vs-less detail), the JSON output shape, and the
  severity rubric: `0.5` minor · `0.7` meaningful (one supports/one contradicts) ·
  `0.8+` two authoritative sources (cred > 8.0) · `1.0` maximal opposition.
- **USER prompt** carries claim text + the JSON array of eligible (cred > 6.0) sources.
- **Temperature 0.2**, `parse_json=True`, `max_tokens=1024`, soft `asyncio.timeout(1.5s)`.
- Provider-agnostic — only `LLMRole.SYSTEM` / `LLMRole.USER` (Rule 12).

---

## 6. Hallucination Guard & Failure Handling

| Condition                                                 | Behaviour                                              |
|-----------------------------------------------------------|--------------------------------------------------------|
| < 2 sources with cred > 6.0                               | Conservative default; **LLM never called** (UT-ICA-03) |
| LLM `severity` outside [0,1]                              | Clamped to [0,1] + logged                              |
| Pair references a URL not in the eligible set             | Whole pair rejected + logged (UT-ICA-06)               |
| LLM returned pairs but **all** are rejected               | Conservative default + logged                          |
| LLM says `intra_conflict=true` but no valid pair survives | Coerced to `intra_conflict=False`, severity 0.0        |
| `conflict_description` > 500 chars                        | Truncated to 500 (Pydantic-bounded field)              |
| LLM soft timeout (1.5 s) / call failure / parse error     | Conservative default (UT-ICA-05)                       |
| Any unhandled exception (incl. Pydantic)                  | Conservative default via outer guard; never raises     |

The agent **never raises** to the orchestrator. Worst case = conservative default, which
by design **cannot suppress** a verdict that would otherwise fire (FR-24, NFR-6).

---

## 7. Import Boundary Compliance

`intra_claim_conflict.py` imports only `app.models` and `app.utils.llm`. No vendor LLM
SDK appears. The import-linter `Vendor LLM SDKs only in providers` contract passes
(2 kept, 0 broken).

---

## 8. Test Coverage Map

| Test ID   | Spec ref    | What it proves                                                                                    | Type           |
|-----------|-------------|---------------------------------------------------------------------------------------------------|----------------|
| UT-ICA-01 | §8.5        | two cred > 6.0 sources contradict → `intra_conflict=True`, severity ≥ 0.5, 1 pair                 | agent (mocked) |
| UT-ICA-02 | §8.5        | all sources agree → `intra_conflict=False`, severity 0.0, no pairs                                | agent (mocked) |
| UT-ICA-03 | §8.5        | all sources cred ≤ 6.0 → default; **LLM `assert_not_called()`**                                   | agent (no LLM) |
| UT-ICA-04 | §8.5        | two cred > 8.0 contradict → severity ≥ 0.8 flows through                                          | agent (mocked) |
| UT-ICA-05 | §8.5, NFR-6 | `asyncio.TimeoutError` → conservative default, no exception escapes                               | agent (mocked) |
| UT-ICA-06 | §8.5 guard  | pair with a hallucinated `source_b_url` → pair rejected, 0 pairs in output                        | agent (mocked) |
| UT-ICA-07 | §8.5 guard  | out-of-range severity (1.7) clamped + hallucinated `source_a_url` rejected → conservative default | agent (mocked) |
| IT-05     | §16.4       | context ‖ conflict both called per claim; `intra_conflict_result` stored in `claim_results`       | integration    |
| IT-06     | §16.4       | conflict severity 0.7 flows unchanged into `claim_results`                                        | integration    |

All ICA tests mock the LLM at `app.agents.intra_claim_conflict.call_llm_with_retry`
returning `MagicMock(content=...)`; local `make_ranked_source` / `make_claim` factories.
Suite is network-free and needs no API keys.

Agent line coverage: **100%** (`intra_claim_conflict.py`). UT-ICA-07 was added during the
audit to close the last two defensive branches (severity clamp + `source_a_url`
rejection); UT-ICA-06 already covered the `source_b_url` branch.

---

## 9. Acceptance / Gate Status

| Item         | Requirement                                                             | Result                                        |
|--------------|-------------------------------------------------------------------------|-----------------------------------------------|
| UT-ICA-01…07 | All seven unit tests pass                                               | **PASS** (7/7)                                |
| IT-05        | context + intra-conflict run concurrently; both resolve; results stored | **PASS**                                      |
| IT-06        | intra severity 0.7 flows through to `claim_results`                     | **PASS**                                      |
| Regressions  | IT-01/02/09 + all prior unit tests still green                          | **PASS** (68/68 total)                        |
| FR-24        | agent emits signal only, never decides verdict                          | **PASS** (returns `IntraConflictResult` only) |

> **IT-06 is partial by design.** Spec §16.4 phrases IT-06 as "intra severity 0.7 →
> metrics carry 0.7 → DISPUTED". The `→ metrics → DISPUTED` half depends on
> `EvidenceMetrics` + `VerdictSynthesizer`, which arrive in **Phase 6**. Phase 4.5
> verifies the half that exists now: severity 0.7 reaches `claim_results` intact. The
> verdict half is a Phase 6 gate, not a Phase 4.5 gap.

---

## 10. CI / Gate Results (Phase 4.5)

| Job                | Command                                                             | Result                            |
|--------------------|---------------------------------------------------------------------|-----------------------------------|
| lint               | `ruff check app/ tests/`                                            | PASS — All checks passed!         |
| format             | `ruff format --check app/ tests/`                                   | PASS — 44 files already formatted |
| imports            | `lint-imports --config .importlinter`                               | PASS — 2 kept, 0 broken           |
| typecheck          | `mypy app/ --ignore-missing-imports`                                | PASS — 0 issues, 27 files         |
| unit + integration | `pytest tests/unit tests/integration --cov=app --cov-fail-under=35` | PASS — 68/68, coverage 58.8%      |
| smoke              | `import detect_intra_conflict, run_pipeline`                        | PASS                              |

---

## 11. Audit Findings & Settled Decisions

The post-implementation audit confirmed full alignment with §8.5. Two points were
explicitly reconciled and are **locked** (not open deviations):

### 11.1 URL existence check is performed in-agent, not in the orchestrator
Spec §8.5's Hallucination Guard says each `SourcePair` URL "must exist in the input set
(**orchestrator-checked**)". The Phase 4.5 prompt instead places this check **inside**
`detect_intra_conflict` (Step 4). We keep it in-agent because:
- it makes the agent self-contained — it returns only validated output, so the
  orchestrator never has to post-process a possibly-hallucinated result;
- it matches the pattern used by the CrossReferenceAgent (§8.6: "All URLs validated
  against the full input set") and by EvidenceRankingAgent (§8.3, AC-5);
- the orchestrator merely stores the result, so a redundant re-check would add no safety.
This is the chosen, test-locked behaviour (UT-ICA-06 asserts the in-agent rejection).

### 11.2 `SourcePair` URLs are `str`, not `HttpUrl`
Spec §7.4 types `source_a_url` / `source_b_url` as `HttpUrl`; `app/models.py` uses `str`
(with HTTP(S) validated upstream). This is a **project-wide Phase 0 decision** applied
uniformly to all URL fields (`RawSource.url`, `ConflictPair`, `SourcePair`) for
Pydantic-serialisation flexibility — not introduced by Phase 4.5 and not a Phase 4.5
defect. Flagged here only for completeness; no action needed.

---

## 12. Known Limitations

- **No verdict effect yet.** The emitted `severity` does not influence any verdict until
  the VerdictSynthesizer consumes it (Phase 6). Until then it is observable only in
  `pipeline_state["claim_results"][i]["intra_conflict_result"]`.
- **LLM-dependent recall.** Genuine but subtly-worded contradictions can be missed if the
  LLM does not flag them; the conservative default means a missed conflict never blocks a
  verdict but also never raises DISPUTED. This is the intended fail-safe direction.
- **Eligibility is credibility-gated.** Two contradicting sources both at cred ≤ 6.0 are
  invisible to this agent by design (§8.5) — low-credibility noise should not drive
  DISPUTED.

---

## 13. Regression Checks for Future Phases

```bash
# All 6 ICA unit tests still pass
python -m pytest tests/unit/test_intra_conflict.py -v

# Low-credibility short-circuit (no LLM) intact
python -m pytest tests/unit/test_intra_conflict.py -v -k "ica_03"

# URL hallucination guard intact
python -m pytest tests/unit/test_intra_conflict.py -v -k "ica_06"

# Conservative default on timeout intact (NFR-6)
python -m pytest tests/unit/test_intra_conflict.py -v -k "ica_05"

# Concurrency + flow-through intact
python -m pytest tests/integration/test_pipeline.py -v -k "it_05 or it_06"

# No regressions on prior integration tests
python -m pytest tests/integration/test_pipeline.py -v -k "it_01 or it_02 or it_09"

# Import boundary not violated
lint-imports --config .importlinter

# Agents still importable
python -c "from app.agents.intra_claim_conflict import detect_intra_conflict; from app.orchestrator import run_pipeline; print('OK')"

# No ruff / mypy regressions
ruff check app/ tests/ && ruff format --check app/ tests/ && mypy app/ --ignore-missing-imports
```
