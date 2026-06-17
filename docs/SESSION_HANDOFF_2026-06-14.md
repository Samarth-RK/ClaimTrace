> ⛔ **SUPERSEDED (historical) → current state in `docs/SESSION_HANDOFF_2026-06-16.md` and the
> canonical plan `plan/ROADMAP.md`.** Kept for history; do not act on its "next steps."

# Session Handoff — Verdict "Option 2" + Misinformation Golden Set (2026-06-14)

Read this first next session. Everything below is **uncommitted** on branch
`spec/layered-credibility`.

---

## TL;DR

1. **Verdict architecture changed to "Option 2"**: the LLM judge now *decides* the verdict
   (it used to be computed then discarded — the deterministic rule decided everything).
   Implemented, unit-tested, docs updated. ✅
2. **Golden set rebuilt** around real-world misinformation (was textbook trivia an LLM aces
   from memory). 35 claims. ✅
3. **The measured before/after is the only thing NOT done — it's blocked by the Gemini free
   tier (20 requests/day).** Needs billing enabled, then ONE command (below). ⛔

---

## 1. What "Option 2" is (the core change)

File: `app/agents/verdict_synthesizer.py`.

- **Before:** LLM Primary Judge was called, then `final_verdict = deterministic_verdict` always
  (LLM verdict + confidence thrown away). Pure determinism; the "LLM breaks ties" hybrid we
  thought existed was never built.
- **After (Option 2):** the **LLM judge selects the verdict**. The deterministic rule survives
  only as:
  1. **VERIFIED safety floor** — a VERIFIED with `source_count < 2` OR `avg_credibility < 6.0`
     → downgraded to UNVERIFIABLE (`_apply_verified_floor`).
  2. **LLM-failure fallback** — parse/validation/unavailable → UNVERIFIABLE + `error_flag`
     (kept this conservative on purpose: preserves the §10 matrix + FR-35 retry UX; a
     VERIFIED-with-an-error-flag would contradict the UI).
  3. **Advisory audit log** when LLM and rule disagree.
- **Confidence** is now the **calibrated LLM confidence**:
  `llm_conf × min(1, source_count/3) × (0.8 if any domain_unknown)`, capped 0.75 when
  `intra_conflict_severity > 0.2`; deterministic confidence is the fallback on LLM failure.

Why Option 2 (not the tie-break hybrid): the worst verdicts are *confidently wrong* (clean
metrics off a mislabeled source `role`), so a "break ties only when metrics are close" rule
never fires where the errors are. The judge already reads the source summaries, so it can catch
a bad role on every claim. Live proof seen this session: "boiling point of water is 100°C" — LLM
said VERIFIED (correct), old deterministic rule overrode to a wrong MISLEADING_CONTEXT.

**Full per-file diff + how to revert:** `plan/CHANGES_verdict_option2.md`.

## 2. Files changed this session

| File | What |
|---|---|
| `app/agents/verdict_synthesizer.py` | Option 2 (new `_apply_verified_floor`, capture `llm_confidence`, Step 4 selection, Step 4b confidence, arbiter supersede, reasoning string, return confidence) |
| `tests/unit/test_verdict_synthesizer.py` | UT-VS-03/04/05 → calibrated-confidence; UT-VS-15 → "LLM wins"; new UT-VS-15b floor test; UT-VS-19 → unchanged assertions |
| `scripts/run_golden_local.py` | **NEW** in-process golden runner; reconstructs old deterministic verdict so one run prints BOTH before/after + per-claim diffs |
| `tests/golden_set/claims.json` | **Rebuilt** — 35 real misinformation claims (see §4) |
| `tests/golden_set/results_history.json` | reset to `[]` (earlier baselines were quota-contaminated) |
| `docs/ClaimTrace_Final_Engineering_Specification_v3.0.md` | FR-28, §7.6, §8.7, §9.3, §9.4 reworded to Option 2 |
| `CLAUDE.md` | pipeline diagram, "Verdict selection — Option 2" section, Important-Spec-Decisions bullets, Next-action |
| `plan/CHANGES_verdict_option2.md` | **NEW** changelog + revert guide |
| `plan/IMPROVEMENT_STRATEGY.md` | §0/§2/§6/§9/§10 updated (decision recorded) |
| `docs/verdict_option2_measurement.md` | **NEW** measurement report (results section = `_TBD_`) |

## 3. Quality gate (all green)

`pytest tests/unit tests/contract -q` → 117 passed · `mypy app/` → clean · `ruff check app/ tests/`
→ clean · `lint-imports` → 2/2 contracts kept.
(Note: `tests/integration/test_it_09_single_claim_timeout_isolated` is a **pre-existing** concurrency
flake — passes in isolation, unrelated to this change.)

## 4. The rebuilt golden set (`tests/golden_set/claims.json`)

35 real-world claims, stable ground truth, fact-check sourced. FALSE 9 · VERIFIED 8 · DISPUTED 7
· UNVERIFIABLE 6 · MISLEADING_CONTEXT 5. Types: medical 11 · scientific 10 · economic 4 · other 4
· political 3 · historical 3.

**Open review items (your call later):**
- MISLEADING_CONTEXT is the weakest/noisiest category (only 5; depends on the context agent
  firing). Add real cherry-picked-stat examples if you have them.
- A couple of items are politically adjacent (Gates microchips, immigration-and-crime) — realistic
  for misinformation but may pull partisan sources.

## 5. THE BLOCKER + how to finish

**Gemini free tier = ~20 requests/day** (`GenerateRequestsPerDayPerProjectPerModel-FreeTier`,
confirmed for flash and flash-lite). One claim costs ~6–15 requests, so a 35-claim run can't run
free. **Swapping keys doesn't help — every free key has the same cap.** This also means the
product can't serve real free-tier usage (one selection ≈ up to 6 claims ≈ ~90 requests), so
billing is needed regardless.

**To finish (after enabling billing in Google AI Studio / Cloud console):**

```
PYTHONPATH=. GEMINI_MODEL=gemini-2.5-flash-lite GEMINI_RPM_LIMIT=8 \
  .venv/Scripts/python.exe scripts/run_golden_local.py option2
```

Output prints `Option 2 accuracy` vs `Deterministic accuracy` vs delta, flags every claim where
they differ, and writes both to `results_history.json`. Then paste the numbers into §5 of
`docs/verdict_option2_measurement.md`.

## 6. Suggested next steps (in order)

1. Enable billing → run the command above → fill the report. This proves whether Option 2 helped.
2. Review/extend the golden set (§4 open items).
3. Then `plan/IMPROVEMENT_STRATEGY.md` Tier 1 — the deterministic *inputs* still matter (they feed
   both the LLM judge and the floor): fix the ranking 600-char truncation (§4.1), claim
   decontextualization (§4.3), credibility-weighted scores (§4.4).
4. Commit when satisfied (nothing is committed yet).

## 7. Git state

Branch `spec/layered-credibility`. All of the above is **uncommitted**. Suggested commit when ready:
`feat: verdict Option 2 (LLM decides + thin deterministic floor) + misinformation golden set`.
