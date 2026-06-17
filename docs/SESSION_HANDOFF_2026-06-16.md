# Session Handoff — DISPUTED Fix Attempt (2026-06-16)

> ℹ️ **Folded into `plan/ROADMAP.md` §4.2** (the DISPUTED options 1–5 + recommendation live there
> now). Fixes 1–3 are since committed (`3b99665`). Kept as the decision record for the options.

Branch: `spec/layered-credibility`. All changes **uncommitted**. Read this, research a bit, then decide which option below to pursue.

---

## TL;DR

I implemented the 3 cheap DISPUTED fixes from `plan/FIX_DISPUTED_VERDICTS.md` and tested on the 7 disputed claims. **Result: DISPUTED 2/7 (was 1/7). Did NOT hit the ≥4/7 target.** Root cause confirmed: the problem is the **evidence is one-sided**, not the AI judge. Decision needed on which improvement option to pursue (or stop).

---

## The problem in one line

When experts genuinely disagree (e.g. "keto is best for weight loss"), web search returns mostly **one side** (the supporting view), so the judge sees no disagreement and picks MISLEADING_CONTEXT instead of DISPUTED. **The judge can't see a fight that isn't in the evidence.**

---

## What I changed (3 fixes, all still in the code, uncommitted)

| Fix | File | Result |
|-----|------|--------|
| 1. Two-sided retrieval — 3rd search query seeks dissent (`criticism OR conflicting evidence OR debate`) | `app/agents/evidence_retrieval.py` | ⚠️ Largely ineffective — dissent still gets out-ranked out of top-5; `contradiction_score=0.00` for 5/7 |
| 2. Judge prompt — broadened DISPUTED def + tie-breakers + guard | `app/agents/verdict_synthesizer.py` | ⚠️ Near-zero — tie-breakers gated on `intra_conflict_severity≥0.5`, which stays low because retrieval is one-sided |
| 3. Extraction — don't drop "intervention" claims | `app/agents/claim_extraction.py` | ✅ Worked — disputed-07 now extracted (was dropped) |

Also: added `--filter=disputed` flag to `scripts/run_golden_local.py` (runs only matching claim IDs, no history recording). Ruff passes on all edits.

---

## Test result (7 disputed claims, Groq llama-3.3-70b)

| id | claim | got | pass |
|----|-------|-----|------|
| disputed-01 | min wage cuts employment | DISPUTED | ✅ (had a CONTRADICTING source) |
| disputed-02 | alcohol good for heart | MISLEADING_CONTEXT | ❌ |
| disputed-03 | keto best for weight loss | MISLEADING_CONTEXT | ❌ (all 5 SUPPORTING nih.gov) |
| disputed-04 | nuclear safest energy | MISLEADING_CONTEXT | ❌ |
| disputed-05 | coffee lowers heart risk | DISPUTED | ✅ (intra_conflict=0.50 fired) |
| disputed-06 | tax cuts raise revenue | MISLEADING_CONTEXT | ❌ |
| disputed-07 | homework improves achievement | MISLEADING_CONTEXT | ❌ (now extracted, still wrong verdict) |

**DISPUTED: 2/7.** The 2 passes both had a contradiction signal that happened to exist. The 5 fails all show `contradiction_score=0.00, context_risk=1.0` → both deterministic rule and LLM judge → MISLEADING_CONTEXT.

Baseline for comparison: full 35-claim run = **Option 2 74.3% vs deterministic 48.6%** (`groq-baseline-full` in `results_history.json`). DISPUTED is the one weak category.

---

## Options to improve

| # | Option | What it does | Work | Impact |
|---|--------|--------------|------|--------|
| **1** | **Reserve a top-5 slot for the opposing source** (in ranking agent) | Guarantees the judge sees both sides whenever a dissenting source exists | ~1 hr | **Medium-High** — attacks the confirmed root cause directly. Recommended. |
| 2 | **Judge leans DISPUTED on contested topics** (prompt) | For health/economics/energy claims, treat "needs context" as "experts disagree" | ~30 min | Low-Medium — cheap, but risks regressing MISLEADING_CONTEXT (currently 5/5) |
| 3 | **Add a CONTESTED source role** (structural) | New category so one "this is debated" source = dispute signal | ~2 hrs | Medium — bigger change (`models.py` + ranking + sidebar + tests) |
| 4 | **Stronger / extra dissent query** (retrieval) | More aggressive adversarial search, or a 4th dedicated dissent query | ~45 min | Low-Medium — may still get out-ranked; risks pulling junk sources for true myths (FALSE could regress) |
| 5 | **Accept & document as known limitation** | Overall already 74%; DISPUTED is the hardest of 5 categories | 0 | None — but a clean, defensible resume story ("root-caused to one-sided retrieval") |

**My recommendation:** Option 1 first (best impact/effort, hits the real cause), then re-test the 7 disputed claims. If it gets to ≥4/7, consider stacking Option 2. Option 5 is a fully legitimate stopping point.

---

## How to re-test (disputed only — saves quota)

```
.venv/Scripts/python.exe scripts/run_golden_local.py disputed-fix-test --filter=disputed
```
Runs only the 7 disputed claims, prints verdicts, does NOT write to history.

---

## Quota / keys note

- Groq free tier = 100k tokens/day per account; ~6k tokens/claim. One full 35-claim run needs ~3 keys.
- `.env` has 1 active + 3 backup Groq keys (rotated as comments). **Gemini keys untouched — do not modify.**
- I rotated the active key today (original was depleted). All keys preserved.
- `#` in `.env` MUST have a space before it (`KEY=xxx #backup`) or dotenv reads the whole line as the key.

---

## Git state

Uncommitted on `spec/layered-credibility`. Key modified files this session:
```
app/agents/evidence_retrieval.py    ← Fix 1 (dissent query)
app/agents/verdict_synthesizer.py   ← Fix 2 (judge prompt)
app/agents/claim_extraction.py      ← Fix 3 (intervention claims)
scripts/run_golden_local.py         ← added --filter flag
.env                                ← Groq key rotated (keys preserved)
```
Nothing committed yet. Prior full-run results already in `results_history.json` + `docs/verdict_option2_measurement.md`.

---

## Decision needed

Pick an option above (1–5). If 1–4, implement → re-run the `--filter=disputed` test → check DISPUTED ≥4/7 with no FALSE/VERIFIED/MISLEADING regression. If 5, write the limitation into the measurement doc and commit.
