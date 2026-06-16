# ClaimTrace — Phase 5 Verification and Audit Artifact

**Phase:** 5 — Cross-Reference (Inter-Claim Conflict Detection)
**Status:** COMPLETE
**Spec version:** ClaimTrace SRS v3.0
**Relevant spec sections:** §8.6, §7.5, §13 (latency table), FR-23, FR-24, NFR-6
**Gate tests:** UT-CRA-01…05 (spec gate) + UT-CRA-06…09 (audit-added), IT-12
**Branch:** phase5
**Commit:** `b8f097a` (implementation); guard-4d spec-trace, UT-CRA-06…09, + this audit folded into the audit commit

---

## 1. Scope

Phase 5 delivers the **CrossReferenceAgent**: given **all** claims' top-5
`RankedSource` sets, it finds pairs where one claim's evidence directly contradicts a
*different* claim's evidence — conflicts invisible to the per-claim agents. It emits a
`list[ConflictPair]` — a **signal only**. It does **not** decide a verdict (FR-24); the
DISPUTED threshold (`any ConflictPair.severity ≥ 0.6`) and the Arbiter trigger (FR-27)
are applied later by the VerdictSynthesizer in Phase 6 (§9.3, §8.7), never here.

The agent runs **only when `claims_processed ≥ 2`** (FR-23). The orchestrator enforces
this gate before calling the agent; the agent additionally short-circuits if fewer than
two claims actually have non-empty source sets.

No new Pydantic models were added — `ConflictPair` already existed in `app/models.py`
from Phase 0 (§7.5).

---

## 2. Files Delivered

| File                                 | Change       | Purpose                                                                                                                                                                                                                   |
|--------------------------------------|--------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `app/agents/cross_reference.py`      | **new**      | `cross_reference()` — sparse-input guard → URL dedup tables → LLM cross-claim detection → hallucination/dedup guards → deterministic credibility-weighted severity → conservative `[]` on failure                         |
| `app/orchestrator.py`                | **modified** | After the per-claim `asyncio.gather`, builds `dict[claim_id, list[RankedSource]]` from `claim_results` and calls `cross_reference` when `len(claims) >= 2`; `cross_conflicts` added to every `pipeline_state` return path |
| `tests/unit/test_cross_reference.py` | **new**      | 5 unit tests (UT-CRA-01…05), LLM mocked                                                                                                                                                                                   |
| `tests/integration/test_pipeline.py` | **modified** | IT-12 appended (existing IT-01/02/05/06/09 untouched)                                                                                                                                                                     |
| `CLAUDE.md`, `docs/CODEMAP.md`       | **modified** | Phase 5 marked COMPLETE; status rows + pipeline-state shape updated; active phase advanced to Phase 6                                                                                                                     |

No changes to `models.py` were required.

---

## 3. Architecture

Public entry point:

```python
async def cross_reference(
    claim_sources: dict[str, list[RankedSource]],
    provider: LLMProvider,
) -> list[ConflictPair]
```

The `provider` is injected by the orchestrator (same pattern as all prior agents).

### 3.1 Processing Pipeline (5 steps)

```
dict[claim_id, list[RankedSource]]   (all claims' top-5 sets)
  │
  ▼
Step 1: Sparse-input guard                          (no LLM)
  → claims_with_sources = {cid: srcs for cid, srcs in claim_sources.items() if srcs}
  → if len(claims_with_sources) < 2 → return [] IMMEDIATELY (no LLM call)
  │
  ▼
Step 2: Build URL lookup tables + per-claim payload (no LLM)  §8.6 Deterministic (dedup)
  → url_to_source[url]        = RankedSource         (for severity weighting)
  → url_to_claim_ids[url]     = {claim_id, ...}      (membership, for dedup guard 4d)
  → claims_payload            = [{claim_id, sources:[{url,title,summary,cred,role}]}]
  → valid_urls                = set(url_to_source)
  │
  ▼
Step 3: LLM cross-reference detection               [asyncio.timeout(2.5s), §8.6]
  → SYSTEM prompt defines cross-claim conflict + what NOT to flag + severity rubric
  → call_llm_with_retry(parse_json=True, temperature=0.2, max_tokens=1024)
  │
  ▼
Step 4: Hallucination + dedup guards                (no LLM)  §8.6 Hallucination Guard
  → 4a: source_a_url / source_b_url ∉ valid_urls       → reject pair + log
  → 4b: url_a == url_b (self-conflict)                 → reject pair + log
  → 4c: claim_a_id / claim_b_id ∉ claim_sources        → reject pair + log
  → 4d: identical claim-membership for both URLs       → reject pair + log
  │
  ▼
Step 5: Deterministic severity weighting             (no LLM)  §8.6 Deterministic
  → severity_llm   = clamp(pair.severity, 0..1)
  → mean_cred      = (cred_a + cred_b) / 2
  → severity_final = clamp(round(severity_llm * (mean_cred / 10.0), 4), 0..1)
  → ConflictPair Pydantic-validated; conflict_description truncated to 500 chars
  │
  ▼
Return list[ConflictPair]
  → on ANY exception (timeout, LLM failure, parse, Pydantic) → return []  (never raises)
```

**Conservative default** (used everywhere a failure or insufficiency occurs): `[]`.

### 3.2 Orchestrator wiring (§12 Phase 5, FR-23)

After the per-claim block completes, cross-reference runs once over all claims:

```python
cross_conflicts: list[ConflictPair] = []
if len(claims) >= 2:
    claim_sources = {cr["claim"].id: cr["ranked_sources"] for cr in claim_results}
    cross_conflicts = await cross_reference(claim_sources, provider)
```

`cross_conflicts` is added to **every** `pipeline_state` return path — including the
`language_not_supported` and no-claims early exits (where it is `[]`) — so the key is
always present for Phase 6 to consume.

---

## 4. Deterministic Contract (the part the LLM cannot touch)

| Rule                                         | Value                               | Source              |
|----------------------------------------------|-------------------------------------|---------------------|
| Agent runs only when claims ≥ 2              | orchestrator `len(claims) >= 2`     | FR-23, §8.6         |
| Minimum claims-with-sources to call the LLM  | `2`                                 | §8.6 (need 2 sides) |
| Dedup before comparison (no self-conflict)   | guards 4b + 4d                      | §8.6 Deterministic  |
| Final severity                               | `severity_llm × (mean_cred / 10.0)` | §8.6 Deterministic  |
| DISPUTED threshold (≥ 0.6) / Arbiter trigger | **NOT applied here** — Phase 6 only | §9.3, FR-27         |
| LLM timeout                                  | `asyncio.timeout(2.5s)`             | §8.6, §13           |

The credibility weighting guarantees `severity_final ≤ severity_llm`: a contradiction
between two weak sources is automatically de-rated, so only high-credibility
contradictions can reach the Phase-6 DISPUTED/Arbiter threshold of 0.6.

---

## 5. LLM Contract

- **SYSTEM prompt** defines a cross-claim conflict (a source from Claim A directly
  contradicting a source from a *different* Claim B on the same fact/figure), what
  **not** to flag (different topics, different time periods, more-vs-less detail, a
  source appearing in multiple sets), the JSON output shape
  `{claim_a_id, claim_b_id, source_a_url, source_b_url, conflict_description, severity}`,
  and the severity rubric: `0.5` minor · `0.7` meaningful · `0.9+` irreconcilable.
- **USER prompt** carries all claims and their evidence sets as a JSON array.
- **Temperature 0.2**, `parse_json=True`, `max_tokens=1024`, `asyncio.timeout(2.5s)`.
- Provider-agnostic — only `LLMRole.SYSTEM` / `LLMRole.USER` (Rule 12).

---

## 6. Hallucination / Dedup Guard & Failure Handling

| Condition                                        | Behaviour                                     | Guard       |
|--------------------------------------------------|-----------------------------------------------|-------------|
| < 2 claims with non-empty source sets            | `[]`; **LLM never called**                    | Step 1      |
| `source_a_url` or `source_b_url` ∉ input set     | Whole pair rejected + logged                  | 4a          |
| `url_a == url_b` (same source on both sides)     | Pair rejected + logged (UT-CRA-03)            | 4b          |
| `claim_a_id` or `claim_b_id` not a known claim   | Pair rejected + logged                        | 4c          |
| Both URLs share identical claim-membership       | Pair rejected + logged (intra-claim mislabel) | 4d          |
| LLM `severity` outside [0,1]                     | Clamped to [0,1] before weighting             | Step 5      |
| `conflict_description` > 500 chars               | Truncated to 500 (Pydantic-bounded field)     | Step 5      |
| LLM timeout (2.5 s) / call failure / parse error | `[]` (UT-CRA-05)                              | outer guard |
| Any unhandled exception (incl. Pydantic)         | `[]` via outer guard; never raises            | outer guard |

The agent **never raises** to the orchestrator. Worst case = empty list, which by design
**cannot fabricate** a DISPUTED verdict — a missed conflict fails safe (FR-24, NFR-6).

---

## 7. Import Boundary Compliance

`cross_reference.py` imports only `app.models` and `app.utils.llm`. No vendor LLM SDK
appears. The import-linter `Vendor LLM SDKs only in providers` contract passes
(2 kept, 0 broken).

---

## 8. Test Coverage Map

| Test ID   | Spec ref           | What it proves                                                                                    | Type           |
|-----------|--------------------|---------------------------------------------------------------------------------------------------|----------------|
| UT-CRA-01 | §8.6               | cross-claim contradiction, both cred > 7 → exactly 1 `ConflictPair` with correct claim/source ids | agent (mocked) |
| UT-CRA-02 | §8.6               | no contradictions → empty list                                                                    | agent (mocked) |
| UT-CRA-03 | §8.6 dedup         | same URL on both sides of a pair → rejected (no self-conflict)                                    | agent (mocked) |
| UT-CRA-04 | §8.6 Deterministic | `0.8 × (7.5/10) = 0.60` severity weighting exact                                                  | agent (mocked) |
| UT-CRA-05 | §8.6, NFR-6        | `asyncio.TimeoutError` → `[]`, no exception escapes                                               | agent (mocked) |
| UT-CRA-06 | §8.6 guard         | pairs citing a URL not in the input set (source_a *and* source_b) → all rejected                  | agent (mocked) |
| UT-CRA-07 | §8.6 guard         | pair citing an unknown `claim_id` → rejected                                                      | agent (mocked) |
| UT-CRA-08 | §8.6 dedup         | two distinct URLs with identical claim-membership (intra-claim mislabel) → rejected (guard 4d)    | agent (mocked) |
| UT-CRA-09 | §8.6, FR-23        | < 2 claims with non-empty sources → LLM **not called**, `[]` returned                             | agent (no LLM) |
| IT-12     | §16.4, FR-23       | single-claim request → `cross_reference` **not called**; `cross_conflicts == []`                  | integration    |

UT-CRA-01…05 are the spec-named gate. UT-CRA-06…09 were **added during the audit** to
close the four defensive branches (URL hallucination 4a, invalid claim id 4c, identical-
membership dedup 4d, sparse-input short-circuit), bringing agent line coverage to **100%**
— the same pattern Phase 4.5 used with UT-ICA-07. All CRA tests mock the LLM at
`app.agents.cross_reference.call_llm_with_retry` returning `MagicMock(content=...)`; local
`make_ranked_source` factory. The suite is network-free and needs no API keys.

---

## 9. Acceptance / Gate Status

| Item         | Requirement                                                        | Result                                           |
|--------------|--------------------------------------------------------------------|--------------------------------------------------|
| UT-CRA-01…05 | All five spec-gate unit tests pass                                 | **PASS** (5/5)                                   |
| UT-CRA-06…09 | Audit-added defensive-guard tests pass                             | **PASS** (4/4)                                   |
| IT-12        | single-claim → cross-reference not called, `cross_conflicts == []` | **PASS**                                         |
| Regressions  | IT-01/02/05/06/09 + all prior unit tests still green               | **PASS** (78/78 total)                           |
| FR-23        | runs only when claims_processed ≥ 2                                | **PASS** (orchestrator gate + IT-12 + UT-CRA-09) |
| FR-24        | agent emits signal only, never decides verdict                     | **PASS** (returns `list[ConflictPair]` only)     |
| Coverage     | `cross_reference.py` line coverage                                 | **100%**                                         |

> **Phase 5 spec-gate caveat.** §12 phrases the Phase 5 gate as "UT-CRA-01…05 pass; full
> `POST /api/verify` returns valid `VerificationResult`." The `/api/verify` half depends
> on `EvidenceMetrics` + `VerdictSynthesizer` + the route wiring, all of which arrive in
> **Phase 6** (the route is a documented `501` stub until then — see CODEMAP). Phase 5
> verifies the half that exists now: cross-reference produces a validated
> `list[ConflictPair]` that flows into `pipeline_state["cross_conflicts"]`. The full-API
> half is a Phase 6 gate, not a Phase 5 gap.

---

## 10. CI / Gate Results (Phase 5)

| Job                | Command                                | Result                                 |
|--------------------|----------------------------------------|----------------------------------------|
| lint               | `ruff check app/ tests/`               | PASS — All checks passed!              |
| format             | `ruff format --check app/ tests/`      | PASS — 46 files already formatted      |
| imports            | `lint-imports --config .importlinter`  | PASS — 2 kept, 0 broken                |
| typecheck          | `mypy app/ --ignore-missing-imports`   | PASS — 0 issues, 28 files              |
| unit + integration | `pytest tests/unit tests/integration`  | PASS — 78/78 (71 unit + 7 integration) |
| smoke              | `import cross_reference, run_pipeline` | PASS                                   |

---

## 11. Audit Findings & Settled Decisions

The post-implementation audit confirmed full alignment with §8.6. The following points
were explicitly reconciled and are **locked** (not open deviations):

### 11.1 URL existence check is performed in-agent, not in the orchestrator
§8.6's Hallucination Guard says "All URLs validated against the full input set." This
check lives **inside** `cross_reference` (guard 4a) for the same reasons as the
IntraClaimConflictAgent (PHASE4.5 §11.1): the agent returns only validated output, so the
orchestrator never post-processes a possibly-hallucinated result. Test-locked by UT-CRA-03
(the `url_a == url_b` rejection runs in-agent).

### 11.2 Dedup guard 4d is a documented superset of the literal spec
§8.6 names dedup as "Sources appearing in multiple claims' sets are deduplicated before
comparison (no self-conflict)." Guard 4b implements the literal self-conflict case
(`url_a == url_b`). Guard **4d** additionally rejects two *distinct* URLs that share
identical claim-membership — which is exactly the "deduplicated before comparison"
intent: such a pair is either an intra-claim conflict the LLM mislabeled (belongs to §8.5)
or the same logical evidence position on both sides. In the normal no-overlap case every
source belongs to exactly one claim, so distinct sources from different claims always have
different membership sets and **legitimate cross-claim pairs are never rejected by 4d**.
This is a conservative filter, fully commented with its §8.6 trace (Rule 8), and kept.

### 11.3 `ConflictPair` URLs are `str`, not `HttpUrl`
§7.5 types `source_a_url` / `source_b_url` as `HttpUrl`; `app/models.py` uses `str`
(HTTP(S) validated upstream). This is the project-wide Phase 0 decision applied uniformly
to all URL fields — not introduced by Phase 5. Flagged for completeness; no action needed.

---

## 12. Known Limitations

- **No verdict effect yet.** The emitted `ConflictPair.severity` does not influence any
  verdict until the VerdictSynthesizer consumes it (Phase 6). Until then it is observable
  only in `pipeline_state["cross_conflicts"]`.
- **Runs sequentially after the per-claim block in Phase 5.** §5.1 step 8 specifies
  cross-reference running **concurrently with the per-claim Primary Judges**. Those judges
  do not exist until Phase 6, so sequential execution is correct now. **Phase 6 must wire
  `cross_reference` into an `asyncio.gather` alongside the Primary Judges** to meet the §13
  latency budget — see §14 below.
- **LLM-dependent recall.** Genuine but subtly-worded cross-claim contradictions can be
  missed if the LLM does not flag them; the conservative default means a missed conflict
  never blocks a verdict but also never raises DISPUTED. Intended fail-safe direction.
- **Credibility-gated severity.** A contradiction between two low-credibility sources is
  automatically de-rated below the 0.6 threshold by the `mean_cred/10` factor — by design
  (§8.6), low-credibility noise should not drive DISPUTED.

---

## 13. Regression Checks for Future Phases

```bash
# All 9 CRA unit tests still pass (5 spec-gate + 4 audit-added)
python -m pytest tests/unit/test_cross_reference.py -v

# Severity weighting formula intact (0.8 × 7.5/10 = 0.60)
python -m pytest tests/unit/test_cross_reference.py -v -k "cra_04"

# Self-conflict dedup intact
python -m pytest tests/unit/test_cross_reference.py -v -k "cra_03"

# Conservative empty list on timeout intact (NFR-6)
python -m pytest tests/unit/test_cross_reference.py -v -k "cra_05"

# FR-23 gate intact (single claim → not called)
python -m pytest tests/integration/test_pipeline.py -v -k "it_12"

# No regressions on prior integration tests
python -m pytest tests/integration/test_pipeline.py -v -k "it_01 or it_02 or it_05 or it_06 or it_09"

# Import boundary not violated
lint-imports --config .importlinter

# Agents still importable
python -c "from app.agents.cross_reference import cross_reference; from app.orchestrator import run_pipeline; print('OK')"

# No ruff / mypy regressions
ruff check app/ tests/ && ruff format --check app/ tests/ && mypy app/ --ignore-missing-imports
```

---

## 14. Handoff to Phase 6

Phase 6 (VerdictSynthesizer + full `/api/verify`) consumes Phase 5 output as follows:

- **Input shape:** `pipeline_state["cross_conflicts"]: list[ConflictPair]` (always present,
  possibly empty) plus `pipeline_state["claim_results"]` (per-claim `ranked_sources`,
  `context_gap`, `intra_conflict_result`, `error`).
- **DISPUTED rule (§9.3):** `intra_conflict_severity ≥ 0.5 OR any ConflictPair.severity ≥ 0.6`.
  Phase 6 iterates `cross_conflicts` for the `≥ 0.6` test.
- **Arbiter trigger (FR-27, §8.7 Step 3):** same condition; the two conflicting source
  summaries to hand the Arbiter come from the `ConflictPair`'s `source_a_url` / `source_b_url`.
- **Concurrency (§5.1 step 8, §13):** wire `cross_reference` to run **concurrently** with
  the per-claim Primary Judges (`asyncio.gather`), not sequentially as in Phase 5, to stay
  inside the p95 latency budget.
- **`VerificationResult.inter_claim_conflicts`** (§7.8) is populated directly from
  `cross_conflicts`.
