# ClaimTrace — Phase 4 Verification and Audit Artifact

**Phase:** 4 — Context Analysis + Parallel Orchestrator
**Status:** COMPLETE
**Spec version:** ClaimTrace SRS v3.0
**Relevant spec sections:** §8.4, §5.1, §12 (Phase 4), §13, AC-7, NFR-3, NFR-6
**Gate tests:** UT-CAA-01…06, AC-7, IT-01, IT-02, IT-09; 3-claim parallel block < 4.5 s wall-clock
**Branch:** phase4
**Commits:** `ab695ce` (implementation); context-agent §8.4 hardening folded into the Phase 4.5 audit commit

> This artifact was authored retroactively during the Phase 4.5 audit so Phase 4 has the
> same permanent handoff record as every other phase. It reflects the current state of the
> Phase 4 code, including the one §8.4 hardening applied during that audit (see §11).

---

## 1. Scope

Phase 4 delivers two things:

1. **ContextAnalysisAgent** (`analyse_context`) — given a `Claim` and its top-5
   `RankedSource` list, it detects a **material context gap**: a case where the claim is
   technically accurate but would mislead a reasonable reader through an omitted base
   rate, cherry-picked window, missing baseline, or absent methodology. Output is a single
   `Context missing: …` sentence or `None`. It does **not** judge truth and does **not**
   affect VERIFIED/FALSE — it only enables the MISLEADING_CONTEXT path that the
   VerdictSynthesizer applies in Phase 6 (§8.4, §9.3).

2. **Parallel Orchestrator** (`run_pipeline`) — the pipeline coordinator. Phase 4 wires
   extraction → per-claim `asyncio.gather`(retrieval → ranking → context), with a hard
   `asyncio.timeout(8 s)` per claim and full failure isolation between claims (NFR-6). It
   returns a `pipeline_state` dict; the full `VerificationResult` conversion is Phase 6.

No new Pydantic models were added — `Claim` / `RankedSource` already existed from Phase 0.

---

## 2. Files Delivered

| File                                 | Change       | Purpose                                                                                                                                         |
|--------------------------------------|--------------|-------------------------------------------------------------------------------------------------------------------------------------------------|
| `app/agents/context_analysis.py`     | **new**      | `analyse_context()` — deterministic 500-char truncation → LLM gap detection → `Context missing:` prefix + 300-char guard → None on all failures |
| `app/orchestrator.py`                | **new**      | `run_pipeline()` + `_process_single_claim()` — per-claim `asyncio.gather`, 8 s hard cap, language/no-claims short-circuits, failure isolation   |
| `app/config.py`                      | **modified** | added `get_config()` — env→dict accessor used by the orchestrator                                                                               |
| `tests/unit/test_context.py`         | **new**      | 6 unit tests (UT-CAA-01…06), LLM mocked                                                                                                         |
| `tests/integration/test_pipeline.py` | **new**      | IT-01, IT-02, IT-09 (orchestrator wiring + timeout isolation)                                                                                   |

> The orchestrator was **extended in Phase 4.5** to also run `detect_intra_conflict`
> concurrently with `analyse_context` inside the same gather. This artifact describes the
> Phase 4 responsibilities; see `docs/Phase4.5/PHASE4.5.md` for the concurrency extension.

---

## 3. Architecture

### 3.1 ContextAnalysisAgent

```python
async def analyse_context(
    claim: Claim,
    ranked_sources: list[RankedSource],
    provider: LLMProvider,
) -> str | None
```

```
Claim + list[RankedSource] (top 5)
  │
  ▼
Step 1: Deterministic snippet truncation             (no LLM)  §8.4 Deterministic
  → each source rendered "[{credibility:.1f}] {title} — {summary[:500]}"
  → 500-char cap re-enforced here (belt-and-suspenders over Phase 3's summary)
  │
  ▼
Step 2: LLM gap detection                            [asyncio.timeout(1.5s) soft, §13.2]
  → SYSTEM prompt lists the 4 omission types; demands "Context missing: …" or null
  → call_llm_with_retry(parse_json=False, temperature=0.2)
  │
  ▼
Step 3: Hallucination guard                          (no LLM)  §8.4 Hallucination Guard
  → strip; "" or "null" (case-insensitive)        → None
  → starts with "Context missing:" and ≤ 300 chars → return the string
  → starts with prefix but > 300 chars             → None (coerced; see §11)
  → anything else                                   → None + warning
  │
  ▼
Step 4: Return str | None
  → any exception (timeout, LLM failure, parse)     → None + log; never raises
```

### 3.2 Orchestrator (`run_pipeline` + `_process_single_claim`)

```
run_pipeline(highlighted_text, source_url, provider)
  │
  ▼
Step 1: extract_claims (sequential, single LLM call)            §5.1
  → "language_not_supported" → short-circuit, no claim work
  → []                        → short-circuit, no-claims state
  │
  ▼
Step 2: per-claim parallel block — asyncio.gather               §13.2, NFR-6
  for each claim: _process_single_claim()
    └─ async with asyncio.timeout(8.0):            ← hard per-claim cap (NFR-3)
         retrieve_evidence (soft 2.0s inside agent)
         rank_evidence     (soft 1.5s inside agent)
         analyse_context   (soft 1.5s inside agent)
       on TimeoutError / Exception → dict with error="timeout"/str(e), empty results
  │
  ▼
Returns pipeline_state dict:
  request_id, source_url, highlighted_text,
  claims, claim_results: list[dict], pipeline_duration_ms
```

Each claim is processed in its own `_process_single_claim` task, so one claim's timeout
or exception **cannot** affect any other claim (NFR-6) — the gather collects independent
result dicts, never propagating an exception.

---

## 4. LLM Contract (ContextAnalysisAgent)

- **SYSTEM prompt** enumerates the four material-omission types (absolute numbers without
  base rate; cherry-picked time windows; comparisons without baseline; stats without
  methodology/sample size), forbids commenting on truth value or source quality, and
  requires exactly `Context missing: …` (≤ 300 chars) or `null`.
- **USER prompt** carries the claim text and the formatted source list.
- **`parse_json=False`** (plain-text response), temperature 0.2, soft `asyncio.timeout(1.5s)`.
- Provider-agnostic — `LLMRole.SYSTEM` / `LLMRole.USER` only (Rule 12).

---

## 5. Failure Handling

| Condition                                      | ContextAnalysisAgent | Orchestrator                                         |
|------------------------------------------------|----------------------|------------------------------------------------------|
| LLM soft timeout (1.5 s)                       | returns `None`       | claim continues; context_gap None                    |
| LLM call/parse failure                         | returns `None`       | unaffected                                           |
| Response not `null` and not `Context missing:` | `None` + warning     | —                                                    |
| Gap string > 300 chars                         | `None` (coerced)     | —                                                    |
| Per-claim hard timeout (8 s)                   | —                    | `error="timeout"`, empty results for that claim only |
| Per-claim unhandled exception                  | (agent never raises) | `error=str(e)`, empty results for that claim only    |
| Non-English input                              | —                    | short-circuit `claims="language_not_supported"`      |
| No verifiable claims                           | —                    | short-circuit `claims=[]`                            |

Neither the agent nor `_process_single_claim` ever raises to `run_pipeline`.

---

## 6. Import Boundary Compliance

`context_analysis.py` imports only `app.models` and `app.utils.llm`; `orchestrator.py`
imports only `app.models`, `app.agents.*`, and `app.config`. No vendor LLM SDK appears.
import-linter passes (2 kept, 0 broken).

---

## 7. Test Coverage Map

| Test ID   | Spec ref        | What it proves                                             | Type           |
|-----------|-----------------|------------------------------------------------------------|----------------|
| UT-CAA-01 | §8.4            | base-rate omission → `Context missing:` string             | agent (mocked) |
| UT-CAA-02 | §8.4            | complete context / `null` → `None`                         | agent (mocked) |
| UT-CAA-03 | §8.4 guard      | string without prefix → coerced to `None`                  | agent (mocked) |
| UT-CAA-04 | §8.4 guard      | > 300-char response → `None` (or ≤ 300)                    | agent (mocked) |
| UT-CAA-05 | §8.4            | source summaries capped ≤ 500 chars in the prompt          | agent (mocked) |
| UT-CAA-06 | §8.4, NFR-6     | timeout → `None`, no exception escapes                     | agent (mocked) |
| IT-01     | §16.4           | 3 claims → retrieval called 3× with distinct ids           | integration    |
| IT-02     | §16.4           | empty claims → retrieval 0×, no-claims state               | integration    |
| IT-09     | §16.4, **AC-7** | claim 2 of 3 times out → isolated; claims 1 & 3 unaffected | integration    |

`context_analysis.py` line coverage: **100%**. All UT-CAA tests mock the LLM at
`app.agents.context_analysis.call_llm_with_retry`; integration tests mock all agents at
the orchestrator boundary. Network-free, no API keys.

---

## 8. Acceptance Criteria Status

| AC   | Requirement                                                 | Result                | Evidence                                                           |
|------|-------------------------------------------------------------|-----------------------|--------------------------------------------------------------------|
| AC-7 | 1 injected-timeout claim → UNVERIFIABLE; other claims valid | **PASS (structural)** | IT-09: timed-out claim gets `error="timeout"`, others `error=None` |

> **AC-7 is structurally satisfied at Phase 4.** The *isolation* behaviour — one claim's
> 8 s timeout never affecting siblings — is fully implemented and gated by IT-09. The
> literal "→ UNVERIFIABLE" **verdict** is assigned by the VerdictSynthesizer (Phase 6),
> which maps a claim_result carrying `error` to an UNVERIFIABLE `ClaimVerdict` per §9.3
> (`UNVERIFIABLE … OR failure`). No verdict layer exists yet, so Phase 4 represents the
> failure as the `error` flag; the verdict materialises in Phase 6. This is a
> partial-by-design boundary, not a gap.

---

## 9. CI / Gate Results (Phase 4, re-verified at the 4.5 audit)

| Job                | Command                                | Result                           |
|--------------------|----------------------------------------|----------------------------------|
| lint               | `ruff check app/ tests/`               | PASS — All checks passed!        |
| format             | `ruff format --check app/ tests/`      | PASS — 44 files formatted        |
| imports            | `lint-imports --config .importlinter`  | PASS — 2 kept, 0 broken          |
| typecheck          | `mypy app/ --ignore-missing-imports`   | PASS — 0 issues, 27 files        |
| unit + integration | `pytest tests/unit tests/integration`  | PASS — 68/68, coverage ~59%      |
| wall-clock         | 3-claim parallel block, instant mocks  | PASS — < 0.01 s (budget < 4.5 s) |
| smoke              | `import analyse_context, run_pipeline` | PASS                             |

---

## 10. §7.9 Pipeline-State Shape (decision recorded)

The orchestrator returns a `pipeline_state` dict whose per-claim data lives under
`claim_results: list[dict]` (each `{claim, ranked_sources, context_gap,
intra_conflict_result, error}`), **not** the flat `dict[claim_id, …]` layout drawn in
spec §7.9. This is the build-prompt's prescribed staging shape and the gate tests assert
it. Phase 5 derives the CrossReference input (`dict[claim_id, list[RankedSource]]`) from
`claim_results`; Phase 6 converts `claim_results` → `VerificationResult`. Do not silently
rename these keys. (Also recorded in CLAUDE.md → Important Spec Decisions.)

---

## 11. Audit Findings & Settled Decisions

### 11.1 Over-budget context gap → coerce to None (aligned to literal §8.4)
The original Phase 4 implementation **truncated** an over-300-char `Context missing:`
string to 300 chars (`raw[:300]`). Spec §8.4 states a valid gap string must "start with
`Context missing:` **and be < 300 chars, else coerced to `None`**." UT-CAA-04 was written
to accept **either** behaviour. During the 4.5 audit this was aligned to the **literal
spec**: an over-budget gap string is now **coerced to `None`** (the LLM ignored the
"Maximum 300 characters" instruction → distrust the whole output rather than emit a
truncated fragment). UT-CAA-04 stays green; this is the chosen, test-locked behaviour.

### 11.2 No standalone Phase 4 artifact existed until now
Phase 4 originally shipped without a `PHASE4.md` or manual guide (the build prompt did not
request them). Both were created during the 4.5 audit for parity with every other phase.

---

## 12. Known Limitations

- **No verdict effect yet.** A detected `context_gap` sets `context_risk = 1.0` only once
  the VerdictSynthesizer consumes it (Phase 6) to enable MISLEADING_CONTEXT; until then it
  is observable only in `claim_results[i]["context_gap"]`.
- **LLM-dependent recall.** A genuine omission the LLM misses yields `None` (no gap) — the
  fail-safe direction (never fabricates a gap), but it can under-flag.
- **`error` is the Phase 4 stand-in for UNVERIFIABLE.** Downstream code must treat any
  `claim_result` with a non-None `error` as UNVERIFIABLE when the verdict layer lands.

---

## 13. Regression Checks for Future Phases

```bash
# All 6 CAA unit tests still pass
python -m pytest tests/unit/test_context.py -v

# Orchestrator wiring + failure isolation (AC-7)
python -m pytest tests/integration/test_pipeline.py -v -k "it_01 or it_02 or it_09"

# Context guard intact (prefix + 300-char coercion)
python -m pytest tests/unit/test_context.py -v -k "caa_03 or caa_04"

# Import boundary not violated
lint-imports --config .importlinter

# Agents still importable
python -c "from app.agents.context_analysis import analyse_context; from app.orchestrator import run_pipeline; print('OK')"

# No ruff / mypy regressions
ruff check app/ tests/ && ruff format --check app/ tests/ && mypy app/ --ignore-missing-imports
```
