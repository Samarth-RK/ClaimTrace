# Change Set — Verdict Architecture "Option 2" (LLM decides; thin deterministic floor)

> **Single source of truth for this change set + revert guide.** Date: 2026-06-14.
> Branch: `spec/layered-credibility`.

## Why

Until now the verdict was decided **entirely by the deterministic rule**: the LLM Primary
Judge was called, then its verdict and confidence were discarded
(`verdict_synthesizer.py` always did `final_verdict = deterministic_verdict`). The "rule
decides, LLM breaks ties" hybrid we thought existed was never built — what shipped was
pure determinism. A live example: the claim *"The boiling point of water at standard
atmospheric pressure is 100°C"* — the LLM judge correctly returned VERIFIED, but the
context agent over-fired `context_risk=1.0`, so the deterministic MISLEADING_CONTEXT rule
overrode the LLM into a **wrong** answer.

**Decision (Option 2):** the LLM Primary Judge now **selects the verdict**. The
deterministic rule is demoted to three narrow roles:
1. **VERIFIED safety floor** — a VERIFIED verdict is downgraded to UNVERIFIABLE when
   `source_count < 2` OR `avg_credibility < 6.0` (the only deterministic veto left).
2. **LLM-failure fallback** — on parse/validation/unavailable failure the result is
   UNVERIFIABLE + `error_flag` (unchanged; preserves the §10 matrix and the FR-35 retry UX).
3. **Advisory audit comparison** — logged when the LLM and rule disagree.

Confidence switched from "always deterministic" to the **calibrated LLM confidence**
(deterministic value kept as the LLM-failure fallback).

> **Deviation from the approved plan:** the plan said "on LLM failure, fall back to the
> *deterministic verdict*." That was changed to "on LLM failure → UNVERIFIABLE +
> error_flag" because falling back to a VERIFIED/FALSE verdict that *also* carries an
> error_flag contradicts the UI and breaks the FR-35 all-claims-failed retry flow (which
> keys off error_flag → UNVERIFIABLE). The deterministic rule is still the *confidence*
> fallback and the floor source.

## Measurement status — DONE (updated 2026-06-17)

The before/after numbers **were captured** — on **Groq** (`llama-3.3-70b-versatile`,
`SKIP_LLM_QUERY_GEN=true`), not Gemini, because Gemini's free tier (20 req/day) can't finish a
35-claim run. Recorded as `groq-baseline-full` in `tests/golden_set/results_history.json`:

> **Option 2 = 74.3% (26/35) vs deterministic-override = 48.6% (17/35), +25.7 pp** on identical
> evidence. Per-type Option 2: FALSE 7/9 · VERIFIED 8/8 · MISLEADING_CONTEXT 5/5 · UNVERIFIABLE
> 5/6 · DISPUTED 1/7 (the sole regression — the known one-sided-retrieval issue).

Full report: `docs/verdict_option2_measurement.md`. Forward plan: `plan/ROADMAP.md`.

```
.venv/Scripts/python.exe scripts/run_golden_local.py <label>   # Groq; reconstructs both numbers
```

---

## Files changed

### 1. `app/agents/verdict_synthesizer.py` — the core change

| # | Edit | Before | After |
|---|------|--------|-------|
| 1a | New helper `_apply_verified_floor(verdict, source_count, avg_credibility)` | — | Returns `(UNVERIFIABLE, note)` if a VERIFIED has `source_count<2` or `avg_credibility<6.0`, else `(verdict, "")`. |
| 1b | Store LLM confidence | `raw_conf` parsed then discarded | added `llm_confidence: float = 0.5`; set `llm_confidence = max(0,min(1,raw_conf))` on parse |
| 1c | **Step 4 verdict selection** | `if error_flag: final=UNVERIFIABLE; else: final=deterministic_verdict` (+ override warning) | `if error_flag: final=UNVERIFIABLE; else: final, floor_note = _apply_verified_floor(llm_verdict, n, avg_credibility)` (+ advisory info log on disagreement) |
| 1d | **Step 4b confidence** (new) | returned deterministic `confidence` | calibrated: `llm_confidence × min(1,n/3) × (0.8 if any domain_unknown) `, capped 0.75 if `intra_conflict_severity>0.2`; deterministic `confidence` on error |
| 1e | **Step 6 arbiter** | arbiter verdict logged but discarded ("deterministic rule wins over arbiter") | arbiter verdict supersedes the primary, subject to `_apply_verified_floor` |
| 1f | **Step 7 reasoning string** | `"Rule: … LLM judge: X. Final: Y [OVERRIDE: LLM was X]"` | `"Deterministic rule (advisory): … LLM judge: X. Final: Y[ FLOOR: …]"` |
| 1g | **Return** | `confidence=confidence` (deterministic) | `confidence=final_confidence` |

Unchanged: Step 1 metrics, the `n<2 / avg_credibility<4.0` UNVERIFIABLE fast-path,
`_apply_verdict_rules` (the rule itself), all hallucination guards, `build_error_verdict`.

### 2. `tests/unit/test_verdict_synthesizer.py`

| Test | Before | After |
|------|--------|-------|
| UT-VS-03 | asserted deterministic confidence `(7.5/10)*0.6=0.45` | asserts calibrated confidence `0.8` (no penalty) — `test_vs_03_calibrated_confidence_no_penalty` |
| UT-VS-04 | deterministic `(7.5/10)*0.3` | few-source penalty `0.8*min(1,2/3)=0.53` — `test_vs_04_confidence_few_sources_penalty` |
| UT-VS-05 | deterministic `≈0.45` | conflict cap `0.75` — `test_vs_05_confidence_conflict_cap` |
| UT-VS-15 | `verdict != VERIFIED` (override) — `test_vs_15_deterministic_override` | `verdict == VERIFIED` (LLM wins) — `test_vs_15_llm_verdict_wins` |
| UT-VS-15b | — (new) | floor: LLM VERIFIED + avg_cred 5.5 → UNVERIFIABLE — `test_vs_15b_verified_safety_floor` |
| UT-VS-19 | `test_vs_19_double_failure_returns_unverifiable` | renamed `test_vs_19_llm_failure_unverifiable`; same assertions (UNVERIFIABLE + `llm_validation_error`) |

### 3. `scripts/run_golden_local.py` — NEW

Local, in-process golden runner (no deployed `GOLDEN_BASE_URL` needed). Prints per-claim
diff (expected vs got, metrics, top-5 `domain/role/cred/rel/composite`). Upgraded to also
reconstruct the **old deterministic verdict** from `ClaimVerdict.verdict_rule`, so one run
reports both Option-2 and deterministic accuracy + the delta, and records both to
`results_history.json` (`accuracy`, `accuracy_deterministic`).

### 4. `docs/ClaimTrace_Final_Engineering_Specification_v3.0.md`

- **FR-28** (§3.8): rewritten from "rules validate or override the LLM Judge … rule wins"
  → Option-2 contract (LLM decides; VERIFIED floor; advisory comparison; LLM failure → UNVERIFIABLE).
- §7.6 (`confidence` comment): "LLM confidence advisory and discarded" → "calibrated base; deterministic is the fallback".
- §8.7 Step 2 (judge) + Hallucination-Guards table row: "deterministic override / rule wins" → "VERIFIED safety floor".
- §9 intro + §9.3 priority note + §9.4 confidence formula: reframed rule as advisory floor/fallback; confidence formula updated to the calibrated definition with deterministic fallback.

### 5. `CLAUDE.md`

- "Pipeline architecture" VerdictSynthesizer steps annotated (Step 2 DECIDES; Step 3 floor).
- "Verdict rules (deterministic)" section retitled "Verdict selection — Option 2" with the new selection pseudocode; rule block kept as the advisory fallback.
- "Important Spec Decisions": the two bullets (rule overrides / confidence always deterministic) rewritten to the Option-2 + calibrated-confidence contract.
- "Next action" updated with the quota finding + the one-line measurement command.

### 6. `tests/golden_set/results_history.json`

Reset to `[]` (removed quota-contaminated baseline rows).

---

## How to revert

All changes are confined to this branch. Two options:

**A. Git (clean):** revert the implementation commit(s) for this change set:
```
git log --oneline            # find the "feat: verdict Option 2 …" commit hash
git revert <hash>            # or: git checkout <hash>~1 -- app/agents/verdict_synthesizer.py tests/unit/test_verdict_synthesizer.py
```
The doc edits (spec, CLAUDE.md) and the new files (`scripts/run_golden_local.py`,
this changelog) can be reverted the same way or deleted.

**B. Manual (just the behaviour):** in `app/agents/verdict_synthesizer.py` Step 4, restore:
```python
if error_flag:
    final_verdict = Verdict.UNVERIFIABLE
else:
    final_verdict = deterministic_verdict
    if llm_verdict != deterministic_verdict:
        logger.warning("LLM verdict %s overridden by deterministic rule %s — rule: %s",
                       llm_verdict.value, deterministic_verdict.value, rule_string)
```
and change the return to `confidence=confidence`. Remove `_apply_verified_floor`, the
`llm_confidence` capture, Step 4b, and the arbiter supersede block (restore the
"deterministic rule wins over arbiter" log). Then revert the UT-VS-03/04/05/15/15b/19
tests to the deterministic-confidence / override assertions.

## Verification after this change

- `pytest tests/unit tests/contract -q` → all green (117 passed at time of writing).
- `pytest tests/integration -q` → green (note: `test_it_09_single_claim_timeout_isolated`
  is a pre-existing concurrency flake; passes in isolation).
- `mypy app/ --ignore-missing-imports`, `ruff check app/ tests/`,
  `lint-imports --config .importlinter` → clean.
- Empirical golden before/after → **DONE**: Option 2 74.3% vs deterministic 48.6% (`groq-baseline-full`, Groq). See Measurement status above + `docs/verdict_option2_measurement.md`.
