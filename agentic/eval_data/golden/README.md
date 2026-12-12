# Golden sets (DESIGN §13.2)

| File | Status | Rows |
|---|---|---|
| `claims_v1.json` | **Canonical, comparable anchor.** Faithful port of v1 `tests/golden_set/claims.json` (the "v2 focused set", 2026-06-18). | 25 |
| `claims_extra.json` | Growth set. Same schema. Starts empty on purpose. | 0 |
| `TODO_candidates.json` | **NOT ground truth.** Unreviewed candidates for `claims_extra.json` (see below). `load_golden()` refuses it. | 31 |

## Schema

```json
{"id": "false-01", "claim_text": "...", "type": "medical", "expected_verdict": "FALSE",
 "source_of_truth_url": "https://...", "split": "dev", "notes": "optional"}
```

- `type` is a `ClaimType`, `expected_verdict` a `Verdict` (DESIGN §7.1).
- `split` is `holdout` for every 5th id in sorted order, `dev` otherwise. `load_golden()` checks
  this, so adding a claim can move other claims between splits. Re-run
  `python -m claimtrace_agent.eval golden stats --set NAME` after any edit.
- Tune prompts and thresholds on `dev` only. Report `holdout` separately (`--split holdout`).

## claims_v1.json

Counts: DISPUTED 6, MISLEADING_CONTEXT 6, FALSE 5, VERIFIED 4, UNVERIFIABLE 4.
Holdout: `disputed-05`, `false-04`, `misleading-04`, `unverifiable-03`, `verified-04` (one per class).

Ids, texts, types, labels and source URLs are copied unchanged from v1. v1 had no `notes` field.
The only notes added here record v1's contamination history for three claims, quoting v1
`tests/golden_set/README.md`. They are not new labels.

v1 numbers on this set came from a different pipeline: `v2-clean-baseline` 52%, then 60%, 64%,
and `v4-bugfix` 76% (19/25), each a single live run (±8–12 pp, L-01). Do not compare v2 runs
with them as if they were baselines. The first v2 baseline is the first complete `--runs 3` run.

## Growing the set toward 60 claims (12 per verdict)

`TODO_candidates.json` holds the 31 claims from v1's non-canonical sets (`claims_legacy35.json`,
`claims_news.json`) that are not already in `claims_v1.json`. Their v1 label is stored as
`v1_label`, not as `expected_verdict`, and `cautions` flags near-duplicates and claims that v1
used in few-shot examples. The labels by v1 are FALSE 10, VERIFIED 8, DISPUTED 7, UNVERIFIABLE 4
and MISLEADING 2, so MISLEADING_CONTEXT needs new claims from outside this file.

To promote a claim into `claims_extra.json`:

1. **Pick** a claim with stable ground truth: an authoritative source (fact-check outlet,
   official statistics, systematic review or encyclopedic consensus) that will not change soon.
   Skip anything with a near-duplicate caution, and skip claims v1 used in few-shot examples.
2. **Label independently.** Two people label the claim without seeing the system's output.
   If they disagree, drop it or discuss and record the reasoning in `notes`.
3. **Record the source.** Put the supporting URL in `source_of_truth_url`. Put the reasoning
   in `notes`, including why a MISLEADING claim is literally true but misleading.
4. **Give it a fresh id** such as `x-misleading-07`, never reusing an id. Set `split` with
   `assign_splits` over the ids of the whole file.
5. **Guard against contamination.** Run
   `python -m claimtrace_agent.eval golden contamination --set claims_extra` (EV-02 does this in
   CI). Never paste a golden claim into a prompt or a few-shot example (L-03).
6. **Re-baseline.** A new set is a new anchor. Run `--runs 3` on it before comparing anything,
   and never mix its numbers with `claims_v1` numbers.

Target: 12 per verdict across `claims_v1` + `claims_extra`, at least 10 per verdict before
drawing per-class conclusions (L-05).
