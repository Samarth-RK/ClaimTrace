# Verdict Architecture — Option 2 Measurement Report

**Date:** 2026-06-14 (methodology) · **Measured:** 2026-06-16 · **Branch:** `spec/layered-credibility`
**Change under test:** Option 2 verdict architecture (`app/agents/verdict_synthesizer.py`) —
see `plan/CHANGES_verdict_option2.md` (full diff + revert) and `plan/IMPROVEMENT_STRATEGY.md` §6.

> **Status: MEASURED.** Full 35-claim run complete on Groq `llama-3.3-70b-versatile`
> (`SKIP_LLM_QUERY_GEN=true`), recorded as `groq-baseline-full` in `results_history.json`.
> Headline: **Option 2 = 74.3% vs deterministic = 48.6% (+25.7 pp)** on identical evidence.
> See §5 for the breakdown.

---

## 1. What changed

Previously the verdict was decided **entirely by the deterministic rule** — the LLM Primary
Judge was called, then its verdict and confidence were discarded. **Option 2** flips this: the
LLM judge now **selects the verdict**, and the deterministic rule survives only as

1. a **VERIFIED safety floor** — a VERIFIED with `source_count < 2` or `avg_credibility < 6.0`
   is downgraded to UNVERIFIABLE;
2. the **LLM-failure fallback** — parse/validation/unavailable → UNVERIFIABLE + `error_flag`;
3. an **advisory audit comparison** logged on disagreement.

## 2. Why the old golden set was discarded

The original 16-claim golden set was dominated by textbook facts (water = H₂O, Earth orbits the
Sun, Mount Everest, boiling point of water). A modern LLM answers those from parametric memory
without needing any retrieved evidence, so that set measured *what the model already knows* — not
the product's actual job: **detecting real-world misinformation**, where the verdict depends on
retrieved, credibility-weighted, recency-aware evidence. It barely exercised retrieval, ranking,
the credibility table, or the context/conflict agents.

## 3. The rebuilt golden set (`tests/golden_set/claims.json`)

35 real-world claims drafted from settled, fact-checked cases with **stable** ground truth
(claims whose truth value will not flip as news moves), each tagged with a source-of-truth URL.

| Expected verdict | Count | Examples |
|---|---|---|
| FALSE | 9 | vaccines→autism; 5G spreads COVID; bleach cures COVID; Gates microchips; "10% of brain"; carrots→night vision |
| VERIFIED | 8 | smoking causes lung cancer; Apollo 11 landed on the Moon; CO₂ > 400 ppm; COVID vaccines cut severe illness; ozone hole recovering |
| DISPUTED | 7 | minimum wage always cuts employment; moderate alcohol good for heart; keto best for weight loss; nuclear is safest energy; tax cuts raise revenue |
| UNVERIFIABLE | 6 | global elites secretly run all governments; Bitcoin will hit $1M next year; intelligent alien life exists; unsourced personal/rumour/prediction claims |
| MISLEADING_CONTEXT | 5 | "global warming stopped after 1998"; "solar useless because panels are off at night"; diet-soda correlation→causation; immigrant-arrest base-rate; vaccinated-in-hospital base-rate |

Claim-type spread: medical 11 · scientific 10 · economic 4 · other 4 · political 3 · historical 3.

**Notes / caveats for review:**
- **MISLEADING_CONTEXT is the hardest category to source cleanly** and depends on the context
  agent firing; expect it to be the noisiest. These 5 are "technically anchored but materially
  misleading" framings.
- A few items are **politically adjacent** (Gates microchips, immigration-and-crime) — included
  because misinformation often is, but they may pull partisan sources and are worth a closer look.
- `source_of_truth_url` is provenance metadata (the "page the user was on"); it does **not** drive
  retrieval (which uses LLM-generated queries from the claim) or the grading (which compares the
  produced verdict to `expected_verdict`).

## 4. How the numbers were produced (one command)

The runner reconstructs the **old deterministic verdict** from each `verdict_rule` alongside the
new Option-2 verdict, so a **single pass** yields both the before and after accuracy on identical
evidence:

```
.venv/Scripts/python.exe scripts/run_golden_local.py groq-baseline-full
```

It prints `Option 2 accuracy` vs `Deterministic-override accuracy` vs delta, per-claim diffs
(expected/got/det + metrics + top-5 `domain/role/cred/rel/composite`), and appends both numbers
to `tests/golden_set/results_history.json`.

**Run note:** measured on Groq `llama-3.3-70b-versatile` (the chosen model over Gemini, whose
free tier caps at ~20 req/day). The 100k-token/day free cap meant the 35-claim run (~205k tokens)
was split across keys; the runner **checkpoints every claim** so the split run is seamless and the
recorded numbers are a single coherent 35-claim pass.

## 5. Results — MEASURED (2026-06-16)

Model: Groq `llama-3.3-70b-versatile` · `SKIP_LLM_QUERY_GEN=true` · 35 claims · identical evidence
for both columns (the runner reconstructs the deterministic verdict from the same run).

| Metric | Deterministic-override (before) | Option 2 (after) | Δ |
|---|---|---|---|
| **Overall accuracy** | **17/35 (48.6%)** | **26/35 (74.3%)** | **+25.7 pp** |
| FALSE | 4/9 (44%) | 7/9 (78%) | +34 pp |
| VERIFIED | 7/8 (88%) | 8/8 (100%) | +12 pp |
| DISPUTED | 2/7 (29%) | 1/7 (14%) | **−15 pp** |
| MISLEADING_CONTEXT | 3/5 (60%) | 5/5 (100%) | +40 pp |
| UNVERIFIABLE | 1/6 (17%) | 5/6 (83%) | +66 pp |

### Reading the result

- **Option 2 wins decisively overall (+25.7 pp)** and improves four of five categories, with the
  largest gains where the deterministic rule was weakest: UNVERIFIABLE (+66), MISLEADING_CONTEXT
  (+40), FALSE (+34). The LLM judge correctly returns UNVERIFIABLE for rumour/prediction/conspiracy
  claims that the deterministic rule mislabelled MISLEADING_CONTEXT (it fires on `context_risk=1.0`
  regardless of whether the claim is checkable at all).
- **DISPUTED is the sole regression (−15 pp, now 1/7).** This is a *known, characterised* failure,
  not a mystery: the judge's DISPUTED definition requires sources to "contradict each other," but
  for genuinely-contested claims retrieval returns one-sided sources, so the judge falls to
  MISLEADING_CONTEXT. Full root cause + fix plan in **`plan/FIX_DISPUTED_VERDICTS.md`**.
- Net: Option 2 trades a 7-claim deterministic DISPUTED accuracy of 2 for +11 correct elsewhere.
  The DISPUTED fix (two-sided retrieval + judge prompt) targets recovering that one category
  without giving back the gains.

### Next measurement

After implementing `plan/FIX_DISPUTED_VERDICTS.md` Fixes 1–3, re-run with label
`groq-after-disputed-fix` and compare. Pass criteria: DISPUTED ≥ 4/7, FALSE ≥ 7/9, VERIFIED 8/8.
