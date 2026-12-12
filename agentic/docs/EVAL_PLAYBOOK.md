# Eval playbook

How to measure accuracy without fooling yourself. The harness and its rules are specified
in DESIGN §13; the reasons are in LEARNINGS §1. This file is the procedure.

Run every command from `agentic/`. The examples use `python`; on Windows use
`.venv\Scripts\python` (PowerShell) or `.venv/Scripts/python` (Git Bash).

**Windows console encoding.** The eval CLI never crashes on a legacy console code page
(DESIGN §0 wp8.1): stdout/stderr use `errors="replace"`, and characters the console cannot show
are printed as ASCII (`→` becomes `->`, `±` becomes `+/-` where needed). `report.md` and the
other files on disk stay UTF-8. For the exact characters in the console, set UTF-8 mode
(`$env:PYTHONUTF8 = "1"` in PowerShell, `export PYTHONUTF8=1` in Git Bash).

## 1. Why one run is not enough

- v1 saw ±8-12 percentage points of noise between runs of identical code on the 25-claim set
  (LEARNINGS L-01). One claim is 4 pp. Search results change, the LLM changes its mind, and a
  slightly different source mix moves scores across thresholds.
- v1 once reported 74.3% that turned out to come from golden claims leaking into few-shot
  examples. The clean number was 52% (L-03).
- A "fix" bundled with other changes silently broke another class (L-04).

So the harness defaults to `--runs 3`, reports mean ± sample std and a per-claim flip rate,
and `compare` refuses to call a change a win unless it beats the noise band. With N = 1 on
either side, `compare` always answers INCONCLUSIVE.

v1's numbers (52% → 76%) came from a different pipeline and single live runs. Do not treat
them as a v2 baseline. The first v2 baseline is your first complete `--runs 3` run.

## 2. The golden sets

| File | Rows | Use |
|---|---|---|
| `eval_data/golden/claims_v1.json` | 25 (DISPUTED 6, MISLEADING 6, FALSE 5, VERIFIED 4, UNVERIFIABLE 4) | The anchor. Split: 20 `dev`, 5 `holdout` (one per class). |
| `eval_data/golden/claims_extra.json` | 0 | Growth set. Empty on purpose. |
| `eval_data/golden/TODO_candidates.json` | 31 | Unreviewed candidates. **Not ground truth.** The loader refuses it. |
| `eval_data/demo/golden_demo.json` | 5 | Offline demo set (scripted provider). For checking the harness, not accuracy. |

Check a set before running it:

```bash
python -m claimtrace_agent.eval golden stats --set claims_v1
python -m claimtrace_agent.eval golden contamination --set claims_v1
```

Expected: 25 claims, the counts above, and
`checked 25 claims against 16 prompt texts: 0 findings` (exit 0). Exit 1 means a golden claim
leaked into a prompt.

## 3. Snapshot levels

| Level | What is frozen | Flags | Use it for |
|---|---|---|---|
| 0 | nothing | `--snapshot off` | Final confirmation |
| 1 | search results and fetched pages | `--snapshot record\|replay --snapshot-set NAME` | Anything that changes research, retrieval or the whole pipeline |
| 2 | each claim's evidence bundle after research | `--freeze-bundles NAME` / `--use-bundles NAME` | Analyst, conflict auditor and judge changes (MISLEADING and DISPUTED work) |
| 3 | LLM responses too | `--cassette PATH --cassette-mode record\|replay` | Regression tests of orchestration. Zero variance, so it says nothing about accuracy. |

Notes:

- Sets live in `eval_data/snapshots/<NAME>/` (`SNAPSHOT_DIR`). Bundles go in
  `eval_data/snapshots/<NAME>/bundles/`, so one name can hold both levels.
- `record` always calls live and overwrites entries with the same key. Recording three runs
  therefore stores the union of every query the Researcher issued, with the latest result for
  each.
- Strict `replay` never goes live. A miss becomes an empty search or a failed fetch plus a
  `snapshot_miss` degradation. The report prints the miss rate.
- `replay_or_live` fills misses live and records them. The set grows, so runs made before and
  after a fill are not strictly comparable.
- Level 2 skips seed searches, the Researcher, prefetch and re-research for frozen claims. A
  bundle is found by the hash of the **extracted** claim text. If the extractor words a claim
  differently, that claim misses its bundle and is researched live (or against level 1 if you
  also pass `--snapshot replay`). The report shows bundle hits and misses. Always combine
  `--use-bundles` with `--snapshot replay` so a miss cannot go live.
- The service result cache is not used by the eval (it calls `run_verification()` directly).

## 4. First session, step by step

### Step 1: smoke test

Follow [SETUP_KEYS.md](SETUP_KEYS.md) until `scripts/smoke_live.py` exits 0. Note the
`verify` row: its cost and wall time are your first real measurement.

### Step 2: check the golden set

```bash
python -m claimtrace_agent.eval golden stats --set claims_v1
python -m claimtrace_agent.eval golden contamination --set claims_v1
```

### Step 3: pilot (3 claims, 1 run)

Check cost and latency on real traffic before paying for 75 claim-runs:

```bash
python -m claimtrace_agent.eval run --set claims_v1 --split dev --limit 3 --runs 1 \
  --label pilot --snapshot record --snapshot-set pilot
```

PowerShell uses a backtick for line continuation, or put it on one line:

```powershell
python -m claimtrace_agent.eval run --set claims_v1 --split dev --limit 3 --runs 1 --label pilot --snapshot record --snapshot-set pilot
```

Open `eval_runs/<timestamp>_pilot/report.md` and read section 6 (cost and latency) and
section 7 (reliability):

- **USD per claim.** The estimate is ≈ $0.14 on the default stack. If it is several times
  higher, stop and look at the per-agent table before going on.
- **Latency p95.** If it approaches 150 s (`CLAIM_HARD_TIMEOUT_S`), expect `timeout` flags.
- **Error flags.** Any `timeout`, `budget_exhausted` or `llm_validation_error` here will repeat
  at scale. Fix those first.

The pilot snapshot set is a scratch set. You can delete `eval_data/snapshots/pilot/` later.

### Step 4: record the baseline (level 1 and level 2 together)

```bash
python -m claimtrace_agent.eval run --set claims_v1 --split dev --runs 3 \
  --label base-live --snapshot record --snapshot-set v1base --freeze-bundles v1base
```

This is three live runs of the 20 dev claims. It records every search and fetch into
`eval_data/snapshots/v1base/` and the evidence bundles from run 1 into
`eval_data/snapshots/v1base/bundles/`. Its report is also your live (level 0) baseline.

Estimated cost: 60 claim-runs × ≈ $0.14 ≈ $8 (range roughly $5-15). This is an estimate.
Use your pilot's per-claim figure to refine it.

If you hit rate limits, add pacing and lower concurrency:

```bash
  --concurrency 1 --claim-interval-s 20
```

The run aborts after 3 consecutive quota/transport failures (`--max-consecutive-failures`)
and exits with code 2 and `INCOMPLETE: ...`. It prints a `resume with:` line that repeats
every option of the original run plus `--resume RUN_DIR`, so you can paste it as is. A plain
`python -m claimtrace_agent.eval run --resume RUN_DIR` is enough too: the options recorded in
`RUN_DIR/config.json` (set, split, ids, limit, runs, label, snapshot mode and set, bundles,
cassette) are restored, including the `SNAPSHOT_MODE`/`SNAPSHOT_SET` the run started with.
You may change the pacing flags (`--concurrency`, `--claim-interval-s`,
`--max-consecutive-failures`) on a resume; any other flag that differs from the recorded value
is refused with `cannot resume: these flags differ from the original run: ...`. A resume is
also refused when the settings fingerprint changed (models, `AGENT_TIER_*`/`AGENT_MODEL_*`,
prompt version, retrieval settings), so rows from two configurations never mix. Rows with
retryable failures are re-run; completed rows are kept.
An incomplete run is never appended to `eval_runs/results_history.jsonl`.

### Step 5: verify the snapshot set

```bash
python -m claimtrace_agent.eval snapshot verify v1base
```

It prints JSON with entry counts (`search`, `fetch`, `bundles`, `bundle_golden_ids`), a
`problems` list and `ok`. Exit 0 when `ok` is true. Expect `bundle_golden_ids` = 20. If it is
lower, some claims errored in run 1 before judgement and have no bundle.

### Step 6: replay baselines

Level 1 (research still runs, against recorded evidence):

```bash
python -m claimtrace_agent.eval run --set claims_v1 --split dev --runs 3 \
  --label base-l1 --snapshot replay --snapshot-set v1base
```

Level 2 (research frozen; only analyst, auditor and judge run):

```bash
python -m claimtrace_agent.eval run --set claims_v1 --split dev --runs 3 \
  --label base-l2 --snapshot replay --snapshot-set v1base --use-bundles v1base
```

Check section 7 of each report:

- Level 1 **snapshot miss rate**. The Researcher may ask new queries on replay. Under about 5%
  is usable. If it is higher, the replay is not measuring the same evidence; record more runs
  or accept `replay_or_live` for one fill pass and then re-baseline.
- Level 2 **frozen bundles: hits / misses**. Misses are claims the extractor worded
  differently this time.

### Step 7: measure the noise floor, then compare

Run the same level-2 baseline a second time (label `base-l2b`) and compare it with the first.
This A/A comparison shows how much two identical configurations differ:

```bash
python -m claimtrace_agent.eval compare eval_runs/<ts>_base-l2 eval_runs/<ts>_base-l2b
```

It should say INCONCLUSIVE. If identical configurations differ by more than one or two
claims, your later A/B comparisons need more runs.

From now on, compare every change against the baseline **at the same snapshot level**:

```bash
python -m claimtrace_agent.eval run ... --label my-change --baseline eval_runs/<ts>_base-l2
python -m claimtrace_agent.eval compare eval_runs/<ts>_base-l2 eval_runs/<ts>_my-change
python -m claimtrace_agent.eval compare --json eval_runs/<ts>_base-l2 eval_runs/<ts>_my-change
python -m claimtrace_agent.eval report eval_runs/<ts>_my-change --baseline eval_runs/<ts>_base-l2
```

`--baseline` fills the Decision line of the report's recap. `report` rewrites `report.md` and
`report.json` and prints the markdown.

### Holdout

The 5 holdout claims are for confirmation, not for tuning. Run them only when you want to
check that a kept change generalises:

```bash
python -m claimtrace_agent.eval run --set claims_v1 --split holdout --runs 3 --label holdout-check --snapshot record --snapshot-set v1hold
```

Do not read holdout claims one by one while you are still changing prompts.

## 5. Reading a report

`eval_runs/<UTC-timestamp>_<label>/` contains `config.json` (settings fingerprint, models,
prompt version, git SHA, options, golden ids), `results.jsonl` (one row per run × claim),
`report.md` and `report.json`. Sections of `report.md`:

1. **Header.** Set, split, runs completed, models, prompt version, settings fingerprint,
   snapshot level, git SHA. Check the snapshot level is the one you meant.
2. **Accuracy.** Judge accuracy as mean ± std with min, max and per-run values, then the
   **deterministic advisory** accuracy, then dev and holdout rows.
   - The advisory is a fixed formula over the evidence (DESIGN §12.5). The judge decides the
     verdict (Option 2); the advisory is a second opinion.
   - The **det-tell** (L-02) counts "judge right and advisory wrong" and the reverse. If a
     change moves judge accuracy but not advisory accuracy, it changed judgement, not
     evidence. If both move, the evidence moved. This works only for changes after research
     (analyst, auditor, judge). It is not valid for research or ranking changes.
3. **Per expected verdict.** Correct/total per run, mean, accuracy and the advisory's mean.
   Read counts, not percentages: 4 VERIFIED claims means one flip is 25 pp. It also prints
   **MISLEADING_CONTEXT precision**: of all MISLEADING predictions, how many were right.
   Low precision is v1's over-firing failure.
4. **Confusion.** 5×5 matrix summed over runs, then a basis matrix (expected verdict ×
   `verdict_basis`). A `system_error` basis means the claim failed, not that the judge
   disagreed.
5. **Stability.** Flip rate (share of claims whose verdict differs across runs) and the list
   of unstable claims with their verdict sequence.
6. **Cost and latency.** Total and per-claim USD, tokens (in/out), LLM and tool calls per
   claim, p50/p95/mean latency, and a per-agent table (runs, turns, tool calls, tokens, USD,
   mean ms, defaulted). Models not in `pricing.py` count as $0.
7. **Reliability.** Error-flag counts, request-level errors, degradation counts, snapshot
   miss rate, frozen-bundle hits/misses.
8. **Recap.** Did / Result / Why / Decision / Next (L-07). Decision comes from the
   keep-rule when `--baseline` is given.

### The keep-rule (`compare`)

- **KEEP**: mean_B − mean_A > 0, the gain is at least max(std_A, std_B), and no verdict
  class loses more than 1 claim on average.
- **REVERT**: mean_B < mean_A − max(std_A, std_B).
- **INCONCLUSIVE**: otherwise, or when either side has N = 1. Run more N or move to level 2.

`compare` also lists per-claim changes (fixed, broken, flipped) and every metric delta.

### Useful columns in `results.jsonl`

`expected`, `verdict`, `advisory_verdict`, `verdict_basis`, `confidence`, `correct`,
`det_correct`, `error_flag`, `error`, `degradations`, `llm_calls`, `tool_calls`, `tokens`,
`cost_usd`, `latency_ms`, `snapshot_misses`, `split`, `extracted_count`, `matched_claim_id`,
`match_jaccard`, `bundle_hit`, `per_agent`. When the extractor returns several claims, the
scored one is the claim with the best word-overlap with the golden text (`match_jaccard`).
A low `match_jaccard` means the extractor rewrote or split the claim.

## 6. Contamination rules

1. Never put a golden claim, or a paraphrase of one, in a prompt or a few-shot example.
   Examples use invented entities (Town Y, Country Z, Goalkeeper G).
2. Never copy the structure of a golden claim into an example ("more X than any other",
   base-rate "most patients", zero-emissions, forecast-doubling, secret-society templates;
   DESIGN §8.0).
3. Tune on `dev` only. Look at `holdout` only to confirm.
4. Run `golden contamination` after every prompt change. CI runs the same check (EV-02).
   The checker looks for 8-word shingles, source URLs and entity-masked template twins
   (Jaccard ≥ 0.5). It does not catch every paraphrase, so also review examples by hand.
5. Any prompt change bumps `PROMPT_VERSION` (`src/claimtrace_agent/prompts/versions.py`).
   The version appears in every report, so runs with different prompts are never confused.

## 7. Growing the golden set

The anchor set is too small for per-class conclusions (L-05). The target is 12 claims per
verdict across `claims_v1` + `claims_extra`, at least 10 before trusting a per-class number.
The full procedure is in `eval_data/golden/README.md`. In short:

1. Pick a candidate from `TODO_candidates.json` with a stable, authoritative source of truth.
   Skip any with a `cautions` entry about near-duplicates or v1 few-shot use.
2. Two people label it without seeing the system's output. Disagreement: drop it or record
   the reasoning in `notes`.
3. Put the source in `source_of_truth_url` and the reasoning in `notes`. For MISLEADING, say
   why the claim is literally true but misleading.
4. Give it a fresh id (for example `x-misleading-07`). Never reuse an id. Assign `split` with
   the same rule as the loader (every 5th id in sorted order is `holdout`); adding a claim can
   move other claims between splits.
5. Run `golden stats --set claims_extra` and `golden contamination --set claims_extra`.
6. A grown set is a new anchor. Re-baseline it with `--runs 3` and never mix its numbers with
   `claims_v1` numbers.

`TODO_candidates.json` has only 2 MISLEADING candidates, so MISLEADING needs new claims from
outside that file.

## 8. Hypotheses to test first

Change one thing at a time. Record each run in the log (section 9).

### H1: the MISLEADING_CONTEXT fixes work (audit F-02, F-03, F-04)

The remediation pass (PROMPT_VERSION `p2.1.0`) changed the MISLEADING path: the conflict gate
and judge rule C3 use `core_stance`, the extractor decomposes overstated and cherry-picked
claims, the judge's topic-based DISPUTED tie-breaker was removed, and soft checks C5/C6 were
added (DESIGN §0 AUDIT-AGT-F-02/F-03/F-04, §9). None of this has been measured live.

- These fixes are in the baseline. There is no switch to turn them off, so H1 is read from the
  baseline itself, not from an A/B.
- Look at: MISLEADING correct/6 (v1 reached 2/6 on a different pipeline, single runs),
  MISLEADING precision, and whether FALSE and DISPUTED stayed intact (the P1b lesson, L-09).
- For each MISLEADING claim, open its verdict in `results.jsonl` and the trace: did the
  extractor produce a sensible `literal_core` and `implied_conclusion`? Did the analyst mark
  `core_stance` SUPPORTING? Was the conflict audit skipped? Count `consistency_warning`
  degradations (C5/C6 firing on the final turn).
- Also check that plain FALSE claims were **not** turned into MISLEADING (the extractor must not
  invent a narrower true reading; DESIGN §9.2).
- Further MISLEADING prompt changes are tested on level 2 (`--use-bundles v1base`) first, then
  confirmed on ≥ 3 level-1 runs (DESIGN §9.5).

### H2: Sonnet vs Opus on the smart tier

```bash
LLM_MODEL_SMART=claude-opus-5-5 python -m claimtrace_agent.eval run --set claims_v1 --split dev --runs 3 \
  --label opus-l2 --snapshot replay --snapshot-set v1base --use-bundles v1base \
  --baseline eval_runs/<ts>_base-l2
```

PowerShell:

```powershell
$env:LLM_MODEL_SMART = "claude-opus-5-5"
python -m claimtrace_agent.eval run --set claims_v1 --split dev --runs 3 --label opus-l2 --snapshot replay --snapshot-set v1base --use-bundles v1base --baseline eval_runs/<ts>_base-l2
Remove-Item Env:LLM_MODEL_SMART
```

- `LLM_MODEL_SMART` swaps the extractor, analyst, conflict auditor **and** judge to Opus.
  Because the extractor also changes, some claims may miss their frozen bundle. Check
  "Frozen bundles: hits / misses" in section 7. Treat claims that missed as level-1 results.

**Judge only (H2b).** `AGENT_MODEL_VERDICT_JUDGE` (DESIGN §0 wp8.3) moves only the judge.
Extractor, analyst and auditor are unchanged, so frozen bundles keep hitting and level 2 is
a clean judge-only comparison:

```bash
AGENT_MODEL_VERDICT_JUDGE=claude-opus-5-5 python -m claimtrace_agent.eval run --set claims_v1 --split dev \
  --runs 3 --label judge-opus-l2 --snapshot replay --snapshot-set v1base --use-bundles v1base \
  --baseline eval_runs/<ts>_base-l2
```

PowerShell:

```powershell
$env:AGENT_MODEL_VERDICT_JUDGE = "claude-opus-5-5"
python -m claimtrace_agent.eval run --set claims_v1 --split dev --runs 3 --label judge-opus-l2 --snapshot replay --snapshot-set v1base --use-bundles v1base --baseline eval_runs/<ts>_base-l2
Remove-Item Env:AGENT_MODEL_VERDICT_JUDGE
```

The override is part of `settings_fingerprint` in `config.json`, so the two runs are
distinguishable afterwards. The same pattern works for the analyst
(`AGENT_MODEL_EVIDENCE_ANALYST`) and the conflict auditor.
- Compare accuracy, MISLEADING and DISPUTED counts, USD per claim (expect about 2×) and p95
  latency. Keep Opus only if the gain clears the keep-rule and is worth the cost.

### H3: re-research on vs off

Re-research is skipped for frozen bundles, so test it at level 1:

```bash
MAX_RERESEARCH_PER_CLAIM=0 python -m claimtrace_agent.eval run --set claims_v1 --split dev --runs 3 \
  --label noreresearch-l1 --snapshot replay --snapshot-set v1base --baseline eval_runs/<ts>_base-l1
```

- Look at accuracy on DISPUTED and UNVERIFIABLE (re-research targets missing counter-evidence
  and too few sources), LLM calls and USD per claim, and latency.
- `MAX_RERESEARCH_PER_CLAIM=0` uses a subset of the queries the baseline recorded, so the miss
  rate should stay low. The reverse direction (recording with re-research off, replaying with
  it on) would miss the round-2 queries.

### Other questions worth a run later

- Researcher on Haiku vs Sonnet: `AGENT_TIER_RESEARCHER=smart`, level 1 (audit §3, R3).
- Analyst effort: `ANTHROPIC_EFFORT_SMART=low` (affects every smart-tier agent).
- Real latency per agent: the per-agent table in section 6 (audit F-06 was never measured).

## 9. Results log template

Keep this log in a file outside `eval_runs/` (which is git-ignored), for example a notes file
of your own. One block per run:

```markdown
### <date> <label>
- Command: `python -m claimtrace_agent.eval run ...`
- Run dir: eval_runs/<ts>_<label>
- Git SHA / prompt version / settings fingerprint: <sha> / p2.1.0 / <fp>
- Models: fast=<...> smart=<...>; other env overrides: <...>
- Set / split / N / snapshot level: claims_v1 / dev / 3 / L2 (set v1base)
- Accuracy: <mean> ± <std> (det <mean>); per class: VER x/4 FALSE x/5 DISP x/6 MISL x/6 UNVER x/4
- MISLEADING precision: <...>; flip rate: <...>
- Cost: $<per claim> ($<total>); latency p50/p95: <...>/<...> s
- Reliability: error flags <...>; snapshot miss rate <...>; bundle hits/misses <...>
- Compared with: <baseline label> → KEEP / REVERT / INCONCLUSIVE (delta <...>, noise <...>)
- Did / Why / Next: <one line each>
```
