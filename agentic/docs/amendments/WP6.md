# WP6 amendments and requests (eval harness)

Each item says what WP6 needs, who owns the fix, and what WP6 does until it lands.

## A-1: `bundle_sink` seam on `run_verification` (owner: WP3; DESIGN §10.1, §13.3)

DESIGN gives level-2 replay (`frozen_bundles=`) but no way for the eval to capture bundles.
Request an additive keyword:

```python
async def run_verification(..., frozen_bundles: Mapping[str, EvidenceBundle] | None = None,
                           bundle_sink: Callable[[Claim, EvidenceBundle], None] | None = None,
                           ) -> VerificationResult | RequestFailure
```

- Call it once per claim, with the final bundle the Analyst saw: after prefetch, so the fetched
  `page_window`s are in it, and after round 2 if that ran.
- Skip it for claims that errored before research, and when the bundle came from `frozen_bundles`.
- Sink errors must be swallowed, like trace sinks.

**Until it lands:** `eval run --freeze-bundles` stops with an `EvalError` naming this item.
`--use-bundles` already works, and so do level-1 snapshots and level-3 cassettes. The runner
checks the signature (`accepts_kwarg`), so nothing else changes when WP3 adds the keyword.

## A-2: `frozen_bundle_key` length (owner: WP3; DESIGN §13.3)

DESIGN says the bundle key is `sha256(normalize_for_match(claim.text))[:16]`, but
`orchestrator/pipeline.py::frozen_bundle_key` returns the full 64-character hex digest.
**WP6 handles both:** `FrozenBundles` maps a 64-character digest to its 16-character prefix, so
lookups succeed either way (test `test_wp6_frozen_bundles_accept_full_digest_keys`). Either WP3
truncates to `[:16]`, or DESIGN §13.3 is amended to the full digest. If DESIGN changes, WP6
needs only `BUNDLE_KEY_CHARS = 64` in `eval/freeze.py`.

## A-3: keep-rule tie (DESIGN §13.6; clarification, planner)

Read literally, `mean_B - mean_A >= max(std_A, std_B)` gives **KEEP** when both runs are
identical with zero spread (delta 0 >= noise 0). WP6 also requires `delta > 0`. With no
improvement the result is INCONCLUSIVE. Proposed wording for §13.6: "KEEP when
`0 < mean_B - mean_A` and `mean_B - mean_A >= max(std_A, std_B)` and ...".

## A-4: test location (planner; BUILD_PLAN §3 WP6, §4)

BUILD_PLAN owns `tests/eval/**` for WP6. The WP6 assignment asked for
`tests/unit/eval/test_wp6_*.py`, so the tests live there; `wp6_fakes.py` is a helper module in
that folder. The EV-01..EV-08 ids are kept in the test function names. BUILD_PLAN's verify
command `pytest tests/eval -q` becomes `pytest tests/unit/eval -q`. Please update the
ownership index to `tests/unit/eval/**`, or tell WP6 to move the files.

## A-5: additive eval CLI and runner options (DESIGN §13.4; additive only)

New options beyond §13.4, all off by default except as stated:

- `run --resume RUN_DIR`: skips finished (run, claim) rows and retries rows that failed for
  quota/transport reasons (`llm_unavailable`, `service_busy`, runner exceptions).
- `run --max-consecutive-failures N` (default 3): stops the run, which can then be resumed,
  after N quota/transport failures in a row. This is the v1 key-rotation and quota lesson (L-24).
- `run --claim-interval-s S`: the minimum gap between claim starts, for free-tier pacing. LLM
  RPM limiting stays in `ProviderLimiter`.
- `run --out DIR`, `run --baseline RUN_DIR`, `report --baseline RUN_DIR`, `compare --json`.
- `golden stats` and `golden contamination` (the §13.7 guard as a CLI).

A run with any retryable failure row counts as INCOMPLETE until it is resumed (L-07: only clean
runs go into history).

## A-6: the `results.jsonl` row is a superset of §13.4

Every §13.4 field is present. Added fields: `error` (request-failure code or
`exception:<Class>`), `tool_calls`, `input_tokens`, `output_tokens`, `split`, `claim_type`,
`extracted_count`, `matched_claim_id`, `match_jaccard`, `snapshot_lookups`, `bundle_hit`, and
`per_agent` (runs, turns, tool calls, tokens, USD, ms, defaulted, taken from
`TraceSummary.agent_runs`). `tokens` is the total of all four `Usage` counters.

## A-7: golden expansion handled as candidates (DESIGN §13.2)

`claims_extra.json` ships empty, as DESIGN says. `eval_data/golden/TODO_candidates.json` lists
the 31 claims from v1's non-canonical sets with their **v1** labels under `v1_label`, flags
near-duplicates and few-shot reuse, and `load_golden()` cannot load it. The promotion procedure
is in `eval_data/golden/README.md`. No new ground truth was invented.
