# Golden set — files & history

## Files
- **`claims.json`** — the canonical golden set (currently the **v2 focused set, 25 claims**).
  The runner records to `results_history.json` only when this default path is used.
- **`claims_legacy35.json`** — the original 35-claim set (archived 2026-06-18). Still runnable
  via `scripts/run_golden_local.py <label> --golden=tests/golden_set/claims_legacy35.json`
  (a non-default path is forced to `--no-record`).
- **`claims_news.json`** — 13-claim news iteration set (Step 7). Non-canonical.
- **`results_history.json`** — labelled run rows (per-type accuracy + per-claim diffs).

## v2 focused set (canonical, 2026-06-18) — 25 claims
Weighted to the hard/contested types, news-first, with **stable ground truth**:
FALSE 5 · VERIFIED 4 · DISPUTED 6 · MISLEADING_CONTEXT 6 · UNVERIFIABLE 4.

### Why it was rebuilt
1. **Few-shot contamination.** Several legacy claims were baked verbatim into the prompts as
   few-shot examples — the model was shown the answer for claims it was then scored on. Worst:
   `verdict_synthesizer.py` worked examples leaked `news-disputed-01` (rent control → DISPUTED)
   and `news-misleading-02` (US COVID deaths → MISLEADING); extraction examples reused
   `false-01`, `disputed-07`, `news-verified-01`, and a paraphrase of `disputed-06`. The
   prompts were rewritten to invented, out-of-set examples (zero overlap verified).
2. **Focus.** The product targets news / contested public claims; the v2 set reflects that.

## Historic numbers (NOT comparable to the v2 set — different claims + contamination removed)
Recorded for the record only. Do **not** compute "improvement vs these" from a v2 run.

| Label | Overall | FALSE | VERIFIED | DISPUTED | MISLEADING | UNVERIFIABLE |
|-------|---------|-------|----------|----------|------------|--------------|
| `groq-baseline-full` (2026-06-16, 35-claim set) | 74.3% | 7/9 | 8/8 | 1/7 | 5/5 | 5/6 |
| DISPUTED slice after Step-2 fix (filtered) | — | — | — | 5/7 | — | — |

Pre-v2 deterministic-override baseline was 48.6%; Option 2 (LLM judge) = +25.7 pp.

## Running
```
.venv/Scripts/python.exe scripts/run_golden_local.py <label>            # canonical, records
.venv/Scripts/python.exe scripts/run_golden_local.py <label> --filter=disputed   # subset, no record
.venv/Scripts/python.exe scripts/run_golden_local.py <label> --golden=<path>     # alt set, no record
```
Cost ≈ $0.01/claim on paid Groq + Serper (~$0.25 per 25-claim run). Checkpointing resumes a
quota-interrupted run if you re-use the same label.
