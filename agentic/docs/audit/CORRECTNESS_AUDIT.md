# ClaimTrace Agentic: correctness and design-conformance audit

- **Scope:** `agentic/` on branch `agentic-v2` (HEAD `d83222c`), measured against `docs/DESIGN.md`, including the §0 amendments. v1 reference: `C:\Claude\ClaimTrace\app\`.
- **Method:** this was a read-only audit.
  - Full suite run: **671 passed** (`pytest -q`, 95 s).
  - `pytest --co -q`: 673 collected lines.
  - Probe scripts lived outside the repo, in the session scratchpad: `probe_det.py`, `probe_dom.py`, `probe_enums.py`, `probe_null.py`, `probe_fetchsnap.py`, `probes/test_probe_orc.py` and `probes/test_probe_rt.py`. No code or tests were changed.
- **Inclusion rule:** a finding is listed only if a probe or a direct code read reproduced it.

## Summary

| ID | Severity | Title | Location |
|---|---|---|---|
| H-1 | **High** | The per-claim hard deadline also counts time spent waiting at the T3 barrier and the semaphore. One slow claim therefore makes every healthy claim time out at judgement, which violates L-19 / F21. | `orchestrator/pipeline.py:344-348, 262-273, 366-376` |
| M-1 | Medium | The fetch snapshot key ignores the claim, but the stored window is claim-specific. Replay serves claim B's window to claim A, and record mode is nondeterministic under concurrency. | `search/fetch.py:181-193`, `search/snapshot.py:31-34` (DESIGN §13.3 key definition) |
| M-2 | Medium | The trace is incomplete on timeouts. An `agent_started` can have no `agent_finished` (per-claim timeout or cross-claim `wait_for`), and a `tool_call` can have no `tool_result` (agent timeout). The in-flight LLM call and its usage are not accounted, and the UI shows timed-out agents as "done". | `runtime/loop.py:324,349-359,593-600`; `orchestrator/pipeline.py:317-326`; `extension/src/sidebar/traceReducer.ts:562-571` |
| M-3 | Medium | Six failure-matrix rows have no orchestrator-level test: F14, F15, F19 (`judge_forced`), F20 (judge refusal end-to-end), F23 and F25. F22 is asserted too weakly to fail on the wrong flag. | `tests/integration/orchestrator/test_wp3_pipeline.py` |
| M-4 | Medium | `ScriptedProvider` steps with `delay_s=0` never yield, so `asyncio.timeout` can never fire inside them. This hid H-1 in IT-ORC-08. | `providers/scripted.py:159-160, 266-267`; `test_wp3_pipeline.py:219-226` |
| L-1 | Low | Recency uses fractional days, while DESIGN §12.2 says `.days`. A date 365 d 10 h old scores 7.0; the spec gives 10.0. | `deterministic/recency.py:22-24` |
| L-2 | Low | Rule strings use `.2f`, so a clause that is true can print as false-looking text: `avg_credibility(4.00) < 4.0`. | `deterministic/verdict_rules.py:147-152` |
| L-3 | Low | When the cross-claim audit times out, no `degradation` event is emitted and no `AgentRunSummary` is recorded. `TraceSummary.degradations` then misses `cross_claim_failed`, although the verdicts carry it. | `orchestrator/pipeline.py:322-324` |
| L-4 | Low | Some tests assert too little: IT-ORC-10, the failure half of UT-CA-03, and CT-13 (which checks names only). | see the finding |
| L-5 | Low | `TraceSummary.degradations` and the `degradation` trace events mix in `ErrorFlag` values such as `timeout` and `source_error`. | `orchestrator/claim_flow.py:127-131`, `assemble.py:174-177` |
| L-6 | Low | The token budget is soft. `try_reserve_llm_call` ignores tokens, so agents that are already over `MAX_TOKENS_PER_REQUEST` still get forced calls. | `runtime/budget.py:42-46` |

**Counts:** Critical 0 · High 1 · Medium 4 · Low 6.

---

## Findings

### H-1 (High): a slow claim makes every other claim time out at judgement

**Evidence.** `_Run.run` computes one absolute deadline per claim before T3 (`pipeline.py:344-348`):
`loop.time() + min(claim_hard_timeout_s, budget.seconds_left())`. It reuses that deadline for T5 (`pipeline.py:366-376`).

T3 ends with a `TaskGroup` barrier, so the judgement of every claim starts only after the slowest claim's research has finished or timed out. A claim that finished research in 1 s has therefore spent its whole budget waiting at the barrier, and its T5 `timeout_at` fires immediately.

The same thing happens for claims queued behind `Semaphore(CLAIM_CONCURRENCY=3)`. The semaphore wait sits outside `timeout_at` (`pipeline.py:270-271`) but inside the deadline's wall-clock window.

With the defaults (research 40 + analyst 30 + conflict 30 = 100 = `CLAIM_HARD_TIMEOUT_S`), one claim that runs to its hard timeout costs every other claim its verdict. This happens even though the request still has 20 s of budget. It contradicts §10.2 ("other claims unaffected", L-19) and F21. The judge LLM call has already been paid for when its result is discarded.

**Repro** (`probes/test_probe_orc.py::test_probe_barrier_starves_fast_claim`):
```python
v1j = verdict("c1"); v1j.delay_s = 0.01          # any real I/O in the judge
provider = ScriptedProvider([extract("c1","c2"), research("c1"), analyse("c1"), v1j,
                             research("c2", delay_s=3.0)])
# claim_hard_timeout_s=1.0
# -> BARRIER [('c1','UNVERIFIABLE',TIMEOUT), ('c2','UNVERIFIABLE',TIMEOUT)]; judge requests c1: 1
```
c1's research completed in milliseconds, but it was still marked `timeout`.

**Fix.** Do not carry the T3 absolute deadline into T5. Either of these works:
- **(a)** Start each claim's clock when it acquires the semaphore. Give T5 a fresh deadline of `min(now + judge_stage_budget, request_deadline)`.
- **(b)** Measure the claim deadline only over the claim's own active time.

Then add a regression test with a yielding judge step, such as the repro above.

### M-1 (Medium): fetch snapshots collide across claims

**Evidence.** `PageFetcher.fetch_window(url, claim_text)` extracts a **claim-specific** window and usefulness verdict (`fetch.py:210-211`). The snapshot key, however, is `sha256("fetch|" + canonicalize_url(url))` (`snapshot.py:31-34`, as DESIGN §13.3 specifies).

When two claims fetch the same URL, which is common because claims extracted from one highlight share sources:
- In record mode the last writer wins, and claims run concurrently, so which window is stored is nondeterministic.
- In replay mode, the other claim gets a window chosen for a different claim, or a `NOT_USEFUL` status that applied to the other claim.

Level-1 reproducibility (§13.3) is therefore weaker than claimed, and replay results can differ from the live run.

**Repro** (`probe_fetchsnap.py`):
```
record A: (ok, 'window-for:claim A about tariffs')
record B: (ok, 'window-for:claim B about ports')
replay A: (ok, 'window-for:claim B about ports')      <- wrong claim's window
```

**Fix.** This needs an amendment, because the design itself is wrong here. Choose one:
- Key fetch snapshots on `fetch|canonical_url|sha256(normalize_for_match(claim_text))[:16]`.
- Or store the stripped page text, not the window, and re-run `extract_relevant_window` and `content_is_useful` on replay.

The second option also lets window-size changes take effect without re-recording.

### M-2 (Medium): incomplete trace and accounting on timeouts and cancellation

**Evidence.**
- `run_agent` re-raises `CancelledError` without emitting `agent_finished` (`loop.py:599-600`). Per-claim timeouts (`asyncio.timeout_at` in `_guarded`) and the cross-claim `asyncio.wait_for` (`pipeline.py:318-321`) both work by cancelling the agent from outside. Every agent caught in flight therefore leaves an `agent_started` with no end.
  - Its in-flight LLM call has already been reserved in the budget (`loop.py:393`), but it never appears as an `llm_call` event.
  - `TraceSummary.llm_calls`, its usage and its cost therefore undercount.
  - No `AgentRunSummary` is recorded for that agent either.
- On an agent's own timeout, the in-flight non-terminal tools have already emitted `tool_call` (`loop.py:324`) but never get a `tool_result`, because the result is emitted inside the cancelled task (`loop.py:349-354`).
- `stage_started` for the claim's research stage also has no `stage_finished`.
- The sidebar's `closeRunningAgents` marks every still-running agent as `"done"` (`traceReducer.ts:562-571`). Timed-out agents therefore look as if they succeeded.

**Repro.**
- `test_probe_timeout_trace`, the IT-ORC-08 scenario: `UNMATCHED AGENTS {(researcher,'c2'): (1 started, 0 finished)}`.
- `test_probe_rt_timeout_unanswered`, the UT-RT-09 scenario: events are `['agent_started','llm_call','tool_call','agent_finished']`, with no `tool_result`.

**Fix.** Have the runner emit the closing events when it is cancelled:
- In `run_agent`, wrap with `except CancelledError: finish(DEFAULTED, None, AgentFailure(TIMEOUT|CANCELLED)); raise`. Note: `TraceEmitter.emit` is synchronous, so it is safe to call here.
- In `_run_non_terminal`, emit a `tool_result(ok=False, summary="cancelled")` for unanswered calls in a `finally`.
- Map unfinished agents in the reducer to `"failed"`, not `"done"`.

Then add an "every start has an end" invariant to IT-ORC-08 and E2E-02.

### M-3 (Medium): failure-matrix rows with no orchestrator-level test

**Evidence.** These degradation and flag strings appear in no test under `tests/`: `cross_claim_failed`, `re_research_skipped`, `judge_forced`, `conflict_audit_defaulted`, `llm_refusal` (as an orchestrator outcome) and `budget_exhausted` (as a verdict flag).

Coverage of the §10.5 matrix:

| Row | Code | Test | Probe result |
|---|---|---|---|
| F1 empty text | `pipeline.py:203-206` | CT-05 (service level) | — |
| F2 non-English | `pipeline.py:207-209` | IT-ORC-12 | — |
| F3/F4 extractor | `pipeline.py:98-110` | IT-ORC-11 | — |
| F5/F6 search fallback/partial | tools, `claim_flow.py:197-198` | UT-TL-02/05 (tool level only) | — |
| F7 source_error | `claim_flow.py:203-204` | IT-ORC-05 | — |
| F8 research_defaulted | `claim_flow.py:199-202` | UT-RES-07 (agent level) | — |
| F9/F10 fetch_partial | `claim_flow.py:229-241` | E2E-01 (c3) | — |
| F11 auto re-research | `claim_flow.py:330-339` | IT-ORC-04 | — |
| F12 analysis_defaulted | `claim_flow.py:270-276` | IT-ORC-09 | — |
| F13 quote not found | analyst | UT-ANA-02 | — |
| F14 conflict_audit_defaulted | `claim_flow.py:306-312` | **none** at orchestrator level (UT-CA-03 checks only the agent's default) | not probed |
| F15 cross_claim_failed (all verdicts) | `pipeline.py:327-334`, `assemble.py:153` | **none** | **correct**: both verdicts carry `cross_claim_failed` |
| F16 judge provider failure | `assemble.py:85-94` | IT-ORC-06 | — |
| F17/F18 parse vs validation | runtime | IT-ORC-07 | — |
| F19 judge_forced / consistency_warning | `claim_flow.py:405-407` | agent-level only | not probed |
| F20 refusal → UNVERIFIABLE | `assemble.py:85-94` | UT-RT-15 (runtime only) | **correct**: `UNVERIFIABLE system_error llm_refusal`, deterministic confidence |
| F21 per-claim timeout | `pipeline.py:273-274` | IT-ORC-08 (masked, see M-4) | **broken for healthy claims (H-1)** |
| F22 budget | runtime | IT-ORC-10 (weak, see L-4) | **correct**: judge `defaulted/budget_exhausted` → `error_flag=budget_exhausted` |
| F23 deadline before judgement | `claim_flow.py:425-427` | **none** | not probed |
| F24 hallucinated ids | agent validation | UT-JDG-02, UT-XC-01 | — |
| F25 re-research denied | `claim_flow.py:449-452` | **none** | **correct**: `granted=False`, `re_research_skipped`, rerun judge offered only `submit_verdict`, note present |
| F26 snapshot_miss | tools/fetch | UT-SRCH-05, UT-TL-*, UT-FET-03 | — |
| F27 internal error | `pipeline.py:450-455` | CT-04 / contract | — |
| F28 SSE disconnect | `sse.py:152-163` | UT-SVC-03 | — |
| F29 service gates | middleware | CT-03/08/09/10 | — |

**Fix.** Promote the F15, F20, F22 and F25 probes in `probes/test_probe_orc.py` to IT-ORC tests, and add F14, F19 and F23 cases.

### M-4 (Medium): a mock loose enough to hide timeout bugs

**Evidence.** `ScriptedProvider.complete` only awaits when `step.delay_s > 0` (`scripted.py:159-160`). Otherwise the whole agent turn runs synchronously inside one task step.

`asyncio.timeout_at` with a deadline that has already passed raises only at the next suspension point, so a judge step with no delay always "beats" an expired deadline. IT-ORC-08 asserts that c1 is VERIFIED, and that holds only because of this. Adding `delay_s=0.01` (the repro for H-1) makes c1 time out.

**Fix.** Make `ScriptedProvider.complete` always `await asyncio.sleep(step.delay_s)`; `sleep(0)` still yields. Then re-run the suite. IT-ORC-08 should fail until H-1 is fixed.

### L-1 (Low): recency month arithmetic differs from the spec

- **Spec:** DESIGN §12.2 says `months = (now - published_at).days / 30.44`.
- **Code:** `age_months` uses `total_seconds()/86400/30.44` (`recency.py:22-24`). v1 also used `total_seconds()`, but with 30-day months.
- **Probe:** for a date published 365 d 10 h before `now`, the code returns `(7.0, False)`; the spec formula gives 11.99 months, which scores 10.0.
- **Fix:** align one of the two. Changing the spec text to "total days, fractional" is the cheaper option.

### L-2 (Low): rule strings can contradict their own booleans

`_clause` formats values with `.2f` (`verdict_rules.py:147-152`).
- **Probe:** `avg_credibility=3.999` gives `"UNVERIFIABLE: avg_credibility(4.00) < 4.0"`.
- **Reachability:** reachable from real metrics, because `avg_credibility` is a 3-dp mean of 2-dp composites. For example, (4,3.99,4,4,4)/5 = 3.998.
- **Fix:** use `.3f`, or the raw `repr`, for any value within 0.005 of its threshold.

### L-3 (Low): the cross-claim timeout path is silent in the trace

`pipeline.py:322-324` returns `[Degradation.CROSS_CLAIM_FAILED]` without emitting a `degradation` event and without appending an `AgentRunSummary`. The DEFAULTED path at lines 327-334 does both.
- **Effect:** `TraceSummary.degradations` and the SSE stream miss `cross_claim_failed`, although every verdict lists it.
- **How likely:** the race matters only when `wait_for`'s deadline (the request deadline) fires before the agent's own `min(25 s, seconds_left)`. Both target the same instant.
- **Fix:** emit the degradation event in the timeout branch too.

### L-4 (Low): tests that assert too little

- **IT-ORC-10** (`test_wp3_pipeline.py:251-256`) asserts only `verdict == UNVERIFIABLE` and `<= 3 requests`. It would also pass on a fast path or a `source_error`.
  - **Fix:** assert `error_flag == budget_exhausted`, `confidence_source == "deterministic"`, and that the judge run is `defaulted`.
- **UT-CA-03**, failure half (`test_wp3_auditors.py:67-70`): `result.output == default_conflict(make_claim())` compares the code with itself.
  - **Fix:** assert the §18 values directly (`audited is True`, `severity == 0.0`, `intra_conflict is False`), plus the orchestrator degradation (see M-3).
- **CT-13** (`test_wp4_contract_models.py:46-62`) compares interface field **names** only.
  - The probes (`probe_enums.py`, `probe_null.py`) found **no** current drift: every wire enum matches its TS union exactly, and every nullable field is `| null` in TS.
  - Nothing locks this, though. **Fix:** fold the enum-set and nullability comparison into CT-13.

### L-5 (Low): error flags are reported as degradations

`set_error` emits `TraceEventType.DEGRADATION` with an `ErrorFlag` (`claim_flow.py:127-131`). `DegradationData.flag` allows this, as `Degradation | ErrorFlag`. `build_trace_summary` then collects these into `TraceSummary.degradations` (`assemble.py:174-177`).
- **Example:** the IT-ORC-08 probe shows `degradations=['fetch_partial','timeout']`.
- **Effect:** `ClaimVerdict.degradations` excludes the flag, so the two lists disagree.
- **Fix:** filter to `Degradation` values in the summary, or document the mixed list in §7.3.

### L-6 (Low): the token budget is advisory only

- **Code:** `try_reserve_llm_call` checks only calls and the deadline (`budget.py:42-46`). This conforms to the §6.4 text. Tokens act only through `near_exhaustion`, which forces final turns.
- **Effect:** each later agent still gets up to `max_forced_attempts` (2) calls after the token ceiling is passed. `RequestBudget.exhausted` is never read anywhere.
- **Fix:** refuse reservations when `tokens >= max_total_tokens`, or record that the cap is soft in §6.4.

---

## Verified correct

Each point was checked by a probe or a direct read, with boundary cases where relevant.

### Deterministic logic

- **Composite score** (`scoring.py:272-277`): the default is 0.5/0.3/0.2 and HISTORICAL is 0.65/0.35; values are rounded to 2 dp and clamped to [0, 10]. Probes: (8,7,6) econ = 7.3; (8,7,·) hist = 7.65; (10,10,10) = 10.0.
- **Support and contradiction** (`metrics.py:24-31`):
  - Both are composite-weighted shares of W.
  - If W == 0, they fall back to count/**n**.
  - If n == 0, they are 0.0.
  - This matches v1 `verdict_synthesizer.py:214-228` and L-12.
- **Agreement factor and confidence** (`metrics.py:84-86`): identical to v1 lines 230-235.
- **Calibrated confidence** (`verdict_rules.py:241-247`):
  - 0.9 with n = 2 gives 0.6.
  - An unknown domain gives 0.8.
  - Intra = 0.2 is not capped (strict `>`); intra = 0.21 caps at 0.75.
  - llm 1.5 clamps to 1.0; n = 0 gives 0.0.
  - One deliberate, spec-conformant difference from v1: the cap uses `metrics.intra_conflict_severity`, which is 0 when `intra_conflict=False`. v1 used the raw `severity`.
- **Advisory rule** (`verdict_rules.py:163-226`):
  - The gate is checked first, then DISPUTED > MISLEADING > FALSE > VERIFIED > UNVERIFIABLE.
  - Boundary probes all fired as specified: support 0.6 gives VERIFIED; contradiction 0.2 blocks VERIFIED; context 0.3 blocks VERIFIED and 0.29 passes; avg 6.0 passes and 5.999 does not.
  - FALSE fires at 0.6/0.19/5.0, and support 0.2 blocks it.
  - DISPUTED fires at intra 0.5 and at cross 0.6.
  - MISLEADING fires at 0.6 with contradiction 0.59. With contradiction 0.6 the result falls through to FALSE.
  - The gate fires at n = 1 and at avg 3.999. At avg 4.0 the gate does not fire.
  - The 20-case v1 table (UT-VR-03) passes.
  - v1 differs in that it fired DISPUTED on *any* cross pair. v2 restricts this to pairs involving the claim, as §12.4 requires.
- **VERIFIED floor:** avg 6.0 passes; 5.99 and n = 1 floor to UNVERIFIABLE; non-VERIFIED verdicts are untouched. The note format matches §12.5. Rounding cannot move avg across 6.0, because a mean of ≤ 5 two-dp values is at least 0.002 away from it.
- **Domain resolver:**
  - All **235/235** v1 table keys (curated plus `_WPRSP_EXTRA`) resolve to v1's score in v2.
  - The intended changes behave as specified: suffix walk (`x.substack.com` 2.0, where v1 gave 4.5 unknown), wp2-2 (`dept.gov.uk` 9.0), and wp2-3 (`cdc.gov.evil.com` and `stanford.edu.evil.com` are unknown at 4.5).
  - The TLD heuristic (`.edu` 7.5, `.mil` 8.5, `.gob.`/`.gov.au` 8.5), the 4.5 unknown flag, `www.`/`m.`/`amp.`/userinfo/port stripping, and deprecated outlets (< 3.0, dropped by `filter_and_cap`) all behave as specified.
- **Recency table:** every row boundary (12/24, 60/84, 24/48, 18) behaves as specified. HISTORICAL scores 10; a missing date gives (6.0, est.); a future date counts as 0 months; the floor is 1.0. The one exception is L-1.
- **Selection:** the relevance floor of 2.0 applies unless fewer than 2 sources would remain. Opposing-slot reservation runs CONTRADICTING first, then the SUPPORTING mirror case. The credibility filter and cap keep ledger order.

### Agent runtime

- **Termination.**
  - Every iteration increments `turn`. `final` becomes true at `max_turns`, at `max_nudges`, at the tool-call cap or when the budget is near exhaustion.
  - `forced_attempts` is capped. The downgrade refund happens at most once (`downgrade_refunded`).
  - Malformed calls nudge up to `max_nudges`, then raise PARSE_EXHAUSTED.
  - The whole run sits inside `asyncio.timeout(min(spec.timeout_s, seconds_left))`.
  - Provider retries happen inside `complete()`, under that same timeout.
  - No path loops unboundedly, and there is no wait without a timeout.
- **Exception isolation.**
  - Handler exceptions become error results (`loop.py:219-236`).
  - `CancelledError` always propagates (`loop.py:228, 599`). IT-ORC-14 shows no leaked tasks.
  - Non-terminal tools run in a `TaskGroup` under `Semaphore(max_parallel_tools)`, and results come back in the original call order (UT-RT-02 and UT-RT-13).
- **Failure flags.** The mapping in `loop.py:68-96` matches §6.6 exactly, including PARSE vs VALIDATION through `last_reject`.

### Orchestrator

- **Re-research bound:** `reresearch_allowed` requires `rounds < 2`, a claim that is not frozen, at least 35 s left, and no near-exhaustion. After an auto round 2, the judge is offered no research tool. At most one round 2 is possible per claim.
- **Cross-claim gate:** at least 2 claims must have no error and at least 2 top sources (`pipeline.py:309-313`), as in §8.5.
- **Error flags:** `llm_parse_error`, `llm_validation_error`, `llm_unavailable` and `llm_refusal` stay distinct through `assemble.py:85-94`. `source_error` is emitted only when the ledger is empty and every query has `backend=None`.
- **All-claims-failed:** this still yields a 200 `VerificationResult` with per-claim `error_flag`s.

### Service

- **Disconnect handling:** the SSE disconnect cancels the run task. `_lead` abandons the in-flight entry and releases the gate (`routes.py:204-215`; `sse.py:152-163`), and an abandoned leader's followers re-run.
- **Envelope texts:** `failure_envelope` uses the fixed §14.4 texts.

### Contracts

- **Enums:** all 20 wire enums are identical in Pydantic and `types.ts` (`FetchStatus` is not on the wire).
- **Nullability:** nullable fields agree between Pydantic and `types.ts`.
- **Schema snapshot:** UT-MDL-06 locks the JSON schema fixture.
- **§14.2 example:** its field names match `VerificationResult`, `ClaimVerdict`, `ScoredSource` and `TraceSummary`. The example omits `literal_core`/`implied_conclusion` (wp7.5), which is acceptable because the example is abridged.

### Eval harness

- **Statistics:**
  - Sample std (n−1) is used, and it is 0 when n < 2.
  - Percentiles use nearest rank.
  - Per-run accuracy is computed per run.
  - The per-class mean is divided by the per-run total.
  - The confusion matrix runs expected (rows) × predicted, summed over runs.
  - The flip rate counts only claims seen in at least 2 runs.
- **Keep rule:** it implements §13.6 including wp6-a3 (strictly positive delta), class loss > 1, and N = 1 → INCONCLUSIVE.
- **Determinism and offline replay:**
  - Snapshot keys are deterministic: `sha256` over normalised inputs, the 32-hex search/fetch format, and path-escape protection.
  - Replay never calls live search or fetch (`service.py:57-63`, `fetch.py:183-188`).
  - The bundle key is `sha256(normalize_for_match)[:16]`.

### Tests and coverage

- **Test-ID coverage:** every DESIGN §18 ID has at least one test whose name carries it (table below).

---

## Coverage table: DESIGN §18 test ID → test function

The table maps by name, using `pytest --co -q`, grep for vitest, and the §18 naming rule. "#" is the number of collected tests or parametrisations for the ID. **No ID is MISSING.**

The quality caveats are M-3, M-4 and L-4: a test that carries an ID is not necessarily an adequate test.

| ID | First matching test | # |
|---|---|---|
| UT-MDL-01 | `tests/unit/core/test_core_models.py::test_ut_mdl_01_every_model_round_trips` | 1 |
| UT-MDL-02 | `tests/unit/core/test_core_models.py::test_ut_mdl_02_naive_datetimes_rejected` | 3 |
| UT-MDL-03 | `tests/unit/core/test_core_models.py::test_ut_mdl_03_id_patterns_and_extra_forbidden` | 1 |
| UT-MDL-04 | `tests/unit/core/test_core_models.py::test_ut_mdl_04_user_message_and_tool_choice_rules` | 1 |
| UT-MDL-05 | `tests/unit/core/test_core_models.py::test_ut_mdl_05_usage_add_and_total` | 1 |
| UT-MDL-06 | `tests/unit/core/test_core_models.py::test_ut_mdl_06_verification_result_schema_snapshot` | 1 |
| UT-MDL-07 | `tests/unit/core/test_core_models.py::test_ut_mdl_07_size_constraints_agree` | 1 |
| UT-SCH-01 | `tests/unit/core/test_core_schema.py::test_ut_sch_01_strict_schema_shape` | 1 |
| UT-SCH-02 | `tests/unit/core/test_core_schema.py::test_ut_sch_02_schema_is_byte_stable` | 1 |
| UT-RT-01 | `tests/unit/core/test_core_runtime.py::test_ut_rt_01_terminal_tool_ends_loop` | 1 |
| UT-RT-02 | `tests/unit/core/test_core_runtime.py::test_ut_rt_02_non_terminal_tools_run_concurrently` | 1 |
| UT-RT-03 | `tests/unit/core/test_core_runtime.py::test_ut_rt_03_invalid_args_then_correction` | 1 |
| UT-RT-04 | `tests/unit/core/test_core_runtime.py::test_ut_rt_04_tool_validation_error_continues` | 1 |
| UT-RT-05 | `tests/unit/core/test_core_runtime.py::test_ut_rt_05_text_only_nudges_then_forced` | 1 |
| UT-RT-06 | `tests/unit/core/test_core_runtime.py::test_ut_rt_06_turn_cap_forces_pinned_terminal` | 1 |
| UT-RT-07 | `tests/unit/core/test_core_runtime.py::test_ut_rt_07_unforced_capability_uses_instruction_and_lenient` | 1 |
| UT-RT-08 | `tests/unit/core/test_core_runtime.py::test_ut_rt_08_budget_exhaustion` | 1 |
| UT-RT-09 | `tests/unit/core/test_core_runtime.py::test_ut_rt_09_agent_timeout_cancels_tools` | 1 |
| UT-RT-10 | `tests/unit/core/test_core_runtime.py::test_ut_rt_10_on_failure_gets_scratch` | 1 |
| UT-RT-11 | `tests/unit/core/test_core_runtime.py::test_ut_rt_11_cancelled_error_propagates` | 1 |
| UT-RT-12 | `tests/unit/core/test_core_runtime.py::test_ut_rt_12_history_append_only` | 1 |
| UT-RT-13 | `tests/unit/core/test_core_runtime.py::test_ut_rt_13_every_call_id_answered` | 1 |
| UT-RT-14 | `tests/unit/core/test_core_runtime.py::test_ut_rt_14_malformed_tool_call` | 1 |
| UT-RT-15 | `tests/unit/core/test_core_runtime.py::test_ut_rt_15_refusal` | 1 |
| UT-RT-16 | `tests/unit/core/test_core_runtime.py::test_ut_rt_16_failure_flag_mapping` | 14 |
| UT-RT-17 | `tests/unit/core/test_core_runtime.py::test_ut_rt_17_final_turn_flag_and_warnings` | 1 |
| UT-RT-18 | `tests/unit/core/test_core_runtime.py::test_ut_rt_18_trace_event_order` | 1 |
| UT-PRV-01 | `tests/unit/core/test_core_providers.py::test_ut_prv_01_anthropic_translation_caching_and_tool_results` | 1 |
| UT-PRV-02 | `tests/unit/core/test_core_providers.py::test_ut_prv_02_provider_state_echo` | 1 |
| UT-PRV-03 | `tests/unit/core/test_core_providers.py::test_ut_prv_03_no_temperature_effort_and_clamp` | 1 |
| UT-PRV-04 | `tests/unit/core/test_core_providers.py::test_ut_prv_04_forced_choice_downgrade` | 1 |
| UT-PRV-05 | `tests/unit/core/test_core_providers.py::test_ut_prv_05_response_mapping` | 1 |
| UT-PRV-06 | `tests/unit/core/test_core_providers.py::test_ut_prv_06_openai_translation` | 1 |
| UT-PRV-07 | `tests/unit/core/test_core_providers.py::test_ut_prv_07_openai_bad_json_and_tool_use_failed` | 1 |
| UT-PRV-08 | `tests/unit/core/test_core_provider_infra.py::test_ut_prv_08_retry_with_backoff` | 1 |
| UT-PRV-09 | `tests/unit/core/test_core_provider_infra.py::test_ut_prv_09_registry_singletons_and_shared_bucket` | 1 |
| UT-PRV-10 | `tests/unit/core/test_core_provider_infra.py::test_ut_prv_10_token_bucket_fake_clock` | 1 |
| UT-PRV-11 | `tests/unit/core/test_core_provider_infra.py::test_ut_prv_11_scripted_provider` | 1 |
| UT-PRV-12 | `tests/unit/core/test_core_provider_infra.py::test_ut_prv_12_cassette_record_replay` | 1 |
| UT-TRC-01 | `tests/unit/core/test_core_misc.py::test_ut_trc_01_emitter_children_and_sinks` | 1 |
| UT-CFG-01 | `tests/unit/core/test_core_misc.py::test_ut_cfg_01_defaults_alias_and_secret_repr` | 1 |
| UT-CFG-02 | `tests/unit/core/test_core_misc.py::test_ut_cfg_02_anthropic_without_key` | 1 |
| UT-CFG-03 | `tests/unit/core/test_core_misc.py::test_ut_cfg_03_openai_compat_and_groq_kind` | 1 |
| UT-CFG-04 | `tests/unit/core/test_core_misc.py::test_ut_cfg_04_scripted_fixture` | 1 |
| UT-CFG-05 | `tests/unit/core/test_core_misc.py::test_ut_cfg_05_prod_rules` | 1 |
| UT-CFG-06 | `tests/unit/core/test_core_misc.py::test_ut_cfg_06_settings_fingerprint` | 1 |
| LOG-02 | `tests/unit/core/test_core_misc.py::test_log_02_redaction_filter` | 1 |
| UT-PRC-01 | `tests/unit/core/test_core_misc.py::test_ut_prc_01_estimate_cost` | 1 |
| UT-DOM-01 | `tests/unit/deterministic/test_wp2_domains.py::test_ut_dom_01_exact_table_hits` | 1 |
| UT-DOM-02 | `tests/unit/deterministic/test_wp2_domains.py::test_ut_dom_02_normalize_host` | 9 |
| UT-DOM-03 | `tests/unit/deterministic/test_wp2_domains.py::test_ut_dom_03_resolution_steps` | 2 |
| UT-DOM-04 | `tests/unit/deterministic/test_wp2_domains.py::test_ut_dom_04_registrable_domain` | 7 |
| UT-REC-01 | `tests/unit/deterministic/test_wp2_recency.py::test_ut_rec_01_economic_political_boundaries` | 8 |
| UT-REC-02 | `tests/unit/deterministic/test_wp2_recency.py::test_ut_rec_02_scientific_medical_other_boundaries` | 11 |
| UT-REC-03 | `tests/unit/deterministic/test_wp2_recency.py::test_ut_rec_03_historical_always_ten` | 1 |
| UT-REC-04 | `tests/unit/deterministic/test_wp2_recency.py::test_ut_rec_04_missing_date_is_estimated_six` | 3 |
| UT-REC-05 | `tests/unit/deterministic/test_wp2_recency.py::test_ut_rec_05_future_date_and_floor` | 1 |
| UT-SCO-01 | `tests/unit/deterministic/test_wp2_scoring.py::test_ut_sco_01_default_and_historical_weights` | 1 |
| UT-SCO-02 | `tests/unit/deterministic/test_wp2_scoring.py::test_ut_sco_02_build_scored_sources` | 3 |
| UT-MET-01 | `tests/unit/deterministic/test_wp2_metrics.py::test_ut_met_01_composite_weighted_support_contradiction` | 1 |
| UT-MET-02 | `tests/unit/deterministic/test_wp2_metrics.py::test_ut_met_02_zero_weight_falls_back_to_counts_and_empty_is_zero` | 1 |
| UT-MET-03 | `tests/unit/deterministic/test_wp2_metrics.py::test_ut_met_03_agreement_factor_and_confidence` | 1 |
| UT-MET-04 | `tests/unit/deterministic/test_wp2_metrics.py::test_ut_met_04_avg_credibility_is_mean_composite` | 1 |
| UT-MET-05 | `tests/unit/deterministic/test_wp2_metrics.py::test_ut_met_05_intra_and_cross_severity_selection` | 1 |
| UT-MET-06 | `tests/unit/deterministic/test_wp2_metrics.py::test_ut_met_06_intra_conflict_gate` | 7 |
| UT-MET-07 | `tests/unit/deterministic/test_wp2_metrics.py::test_ut_met_07_context_risk_from` | 1 |
| UT-MET-08 | `tests/unit/deterministic/test_wp2_metrics.py::test_ut_met_08_true_premise_signal` | 7 |
| UT-MET-09 | `tests/unit/deterministic/test_wp2_metrics.py::test_ut_met_09_cross_conflict_severity` | 1 |
| UT-VR-01 | `tests/unit/deterministic/test_wp2_verdict_rules.py::test_ut_vr_01_priority_order` | 1 |
| UT-VR-02 | `tests/unit/deterministic/test_wp2_verdict_rules.py::test_ut_vr_02_boundary_thresholds` | 23 |
| UT-VR-03 | `tests/unit/deterministic/test_wp2_verdict_rules.py::test_ut_vr_03_binary_context_reproduces_v1` | 20 |
| UT-VR-04 | `tests/unit/deterministic/test_wp2_verdict_rules.py::test_ut_vr_04_should_fast_path` | 1 |
| UT-VR-05 | `tests/unit/deterministic/test_wp2_verdict_rules.py::test_ut_vr_05_verified_floor` | 1 |
| UT-VR-06 | `tests/unit/deterministic/test_wp2_verdict_rules.py::test_ut_vr_06_calibrated_confidence` | 12 |
| UT-VR-07 | `tests/unit/deterministic/test_wp2_verdict_rules.py::test_ut_vr_07_rule_string_and_conditions` | 1 |
| UT-VR-08 | `tests/unit/deterministic/test_wp2_verdict_rules.py::test_ut_vr_08_basis_for_verdict` | 1 |
| UT-SEL-01 | `tests/unit/deterministic/test_wp2_selection.py::test_ut_sel_01_filter_and_cap` | 1 |
| UT-SEL-02 | `tests/unit/deterministic/test_wp2_selection.py::test_ut_sel_02_relevance_floor` | 2 |
| UT-SEL-03 | `tests/unit/deterministic/test_wp2_selection.py::test_ut_sel_03_opposing_slot_contradicting` | 3 |
| UT-TXT-01 | `tests/unit/deterministic/test_wp2_text.py::test_ut_txt_01_normalize_for_match_and_find` | 1 |
| UT-TXT-02 | `tests/unit/deterministic/test_wp2_text.py::test_ut_txt_02_prefilter_opinions` | 2 |
| UT-TXT-03 | `tests/unit/deterministic/test_wp2_text.py::test_ut_txt_03_strip_html` | 3 |
| UT-TXT-04 | `tests/unit/deterministic/test_wp2_text.py::test_ut_txt_04_detect_context_cues` | 30 |
| UT-TXT-05 | `tests/unit/deterministic/test_wp2_text.py::test_ut_txt_05_language_gate` | 1 |
| UT-URL-01 | `tests/unit/deterministic/test_wp2_urls.py::test_ut_url_01_canonicalize` | 10 |
| UT-URL-02 | `tests/unit/deterministic/test_wp2_urls.py::test_ut_url_02_is_public_ip` | 36 |
| UT-LED-01 | `tests/unit/search/test_wp2_ledger.py::test_ut_led_01_register_dedup_ids_found_by_and_cap` | 2 |
| UT-LED-02 | `tests/unit/search/test_wp2_ledger.py::test_ut_led_02_purpose_rounds_fetch_and_bundle` | 2 |
| UT-LED-03 | `tests/unit/search/test_wp2_ledger.py::test_ut_led_03_dump_load_round_trip` | 1 |
| UT-SRCH-01 | `tests/unit/search/test_wp2_backends.py::test_ut_srch_01_serper_parses_fixture` | 4 |
| UT-SRCH-02 | `tests/unit/search/test_wp2_backends.py::test_ut_srch_02_error_classification` | 12 |
| UT-SRCH-03 | `tests/unit/search/test_wp2_service.py::test_ut_srch_03_first_backend_wins` | 6 |
| UT-SRCH-04 | `tests/unit/search/test_wp2_dates.py::test_ut_srch_04_absolute_formats` | 34 |
| UT-SRCH-05 | `tests/unit/search/test_wp2_service.py::test_ut_srch_05_record_then_replay_identical` | 4 |
| UT-FET-01 | `tests/unit/search/test_wp2_fetch.py::test_ut_fet_01_ok_path` | 8 |
| UT-FET-02 | `tests/unit/search/test_wp2_fetch.py::test_ut_fet_02_redirect_to_private_ip_blocked` | 3 |
| UT-FET-03 | `tests/unit/search/test_wp2_fetch.py::test_ut_fet_03_timeout_errors_not_useful` | 2 |
| UT-TL-01 | `tests/unit/tools/test_wp2_tools.py::test_ut_tl_01_web_search_registers_and_returns_shape` | 4 |
| UT-TL-02 | `tests/unit/tools/test_wp2_tools.py::test_ut_tl_02_all_backends_failed` | 1 |
| UT-TL-03 | `tests/unit/tools/test_wp2_tools.py::test_ut_tl_03_fetch_page` | 1 |
| UT-TL-04 | `tests/unit/tools/test_wp2_tools.py::test_ut_tl_04_lookup_source_credibility` | 1 |
| UT-TL-05 | `tests/unit/tools/test_wp2_tools.py::test_ut_tl_05_seed_searches_exact_templates` | 3 |
| UT-TL-06 | `tests/unit/tools/test_wp2_tools.py::test_ut_tl_06_prefetch_concurrency_budget_and_degradation` | 2 |
| UT-EXT-01 | `tests/unit/agents/test_wp3_extractor.py::test_ut_ext_01_happy_path_ids_and_context_cues` | 1 |
| UT-EXT-02 | `tests/unit/agents/test_wp3_extractor.py::test_ut_ext_02_empty_submission_maps_to_no_claims` | 1 |
| UT-EXT-03 | `tests/unit/agents/test_wp3_extractor.py::test_ut_ext_03_span_not_found_is_taught_then_corrected` | 1 |
| UT-EXT-04 | `tests/unit/agents/test_wp3_extractor.py::test_ut_ext_04_final_turn_drops_invalid_keeps_valid` | 1 |
| UT-EXT-05 | `tests/unit/agents/test_wp3_extractor.py::test_ut_ext_05_span_matching_tolerates_typography` | 1 |
| UT-EXT-06 | `tests/unit/agents/test_wp3_extractor.py::test_ut_ext_06_failure_mappings` | 1 |
| UT-EXT-07 | `tests/unit/agents/test_wp3_extractor.py::test_ut_ext_07_truncation_duplicates_and_short_claims` | 1 |
| UT-RES-01 | `tests/unit/agents/test_wp3_researcher.py::test_ut_res_01_happy_path_bundle_from_ledger` | 1 |
| UT-RES-02 | `tests/unit/agents/test_wp3_researcher.py::test_ut_res_02_missing_counter_search_is_taught_then_done` | 1 |
| UT-RES-03 | `tests/unit/agents/test_wp3_researcher.py::test_ut_res_03_context_search_required_for_cues_and_implied` | 1 |
| UT-RES-04 | `tests/unit/agents/test_wp3_researcher.py::test_ut_res_04_unknown_and_duplicate_ids_rejected_even_on_final_turn` | 1 |
| UT-RES-05 | `tests/unit/agents/test_wp3_researcher.py::test_ut_res_05_total_failure_returns_partial_bundle` | 1 |
| UT-RES-06 | `tests/unit/agents/test_wp3_researcher.py::test_ut_res_06_all_searches_failed_sets_source_error` | 1 |
| UT-RES-07 | `tests/unit/agents/test_wp3_researcher.py::test_ut_res_07_round_two_must_select_a_new_source` | 1 |
| UT-ANA-01 | `tests/unit/agents/test_wp3_analyst.py::test_ut_ana_01_happy_path` | 1 |
| UT-ANA-02 | `tests/unit/agents/test_wp3_analyst.py::test_ut_ana_02_two_stances_for_implied_conclusion` | 1 |
| UT-ANA-03 | `tests/unit/agents/test_wp3_analyst.py::test_ut_ana_03_core_stance_coerced_without_implied` | 1 |
| UT-ANA-04 | `tests/unit/agents/test_wp3_analyst.py::test_ut_ana_04_non_verbatim_quote_rejected_then_corrected` | 1 |
| UT-ANA-05 | `tests/unit/agents/test_wp3_analyst.py::test_ut_ana_05_final_turn_neutralises_bad_quote_and_fills_missing` | 1 |
| UT-ANA-06 | `tests/unit/agents/test_wp3_analyst.py::test_ut_ana_06_incomplete_or_ungrounded_context_is_rejected` | 1 |
| UT-ANA-07 | `tests/unit/agents/test_wp3_analyst.py::test_ut_ana_07_total_failure_default` | 1 |
| UT-CA-01 | `tests/unit/agents/test_wp3_auditors.py::test_ut_ca_01_happy_path_strips_foreign_urls` | 1 |
| UT-CA-02 | `tests/unit/agents/test_wp3_auditors.py::test_ut_ca_02_ineligible_pair_rejected_then_final_turn_clears` | 1 |
| UT-CA-03 | `tests/unit/agents/test_wp3_auditors.py::test_ut_ca_03_no_conflict_coerced_and_failure_default` | 1 |
| UT-XC-01 | `tests/unit/agents/test_wp3_auditors.py::test_ut_xc_01_guards_drop_invalid_pairs_and_weight_severity` | 1 |
| UT-XC-02 | `tests/unit/agents/test_wp3_auditors.py::test_ut_xc_02_failure_returns_empty` | 1 |
| UT-JDG-01 | `tests/unit/agents/test_wp3_judge.py::test_ut_jdg_01_happy_path_decision` | 1 |
| UT-JDG-02 | `tests/unit/agents/test_wp3_judge.py::test_ut_jdg_02_h1_unknown_key_source_rejected` | 1 |
| UT-JDG-03 | `tests/unit/agents/test_wp3_judge.py::test_ut_jdg_03_h2_basis_must_match_verdict` | 1 |
| UT-JDG-04 | `tests/unit/agents/test_wp3_judge.py::test_ut_jdg_04_h3_checkability_and_basis_agree` | 1 |
| UT-JDG-05 | `tests/unit/agents/test_wp3_judge.py::test_ut_jdg_05_h4_misleading_requires_missing_context` | 1 |
| UT-JDG-06 | `tests/unit/agents/test_wp3_judge.py::test_ut_jdg_06_c2_literal_core_true_steers_to_misleading` | 1 |
| UT-JDG-07 | `tests/unit/agents/test_wp3_judge.py::test_ut_jdg_07_consistency_rules_become_warnings_on_final_turn` | 1 |
| UT-JDG-08 | `tests/unit/agents/test_wp3_judge.py::test_ut_jdg_08_hard_rule_on_final_turn_defaults_to_none` | 1 |
| UT-JDG-09 | `tests/unit/agents/test_wp3_judge.py::test_ut_jdg_09_research_request_only_when_allowed` | 1 |
| UT-JDG-10 | `tests/unit/agents/test_wp3_judge.py::test_ut_jdg_10_reasoning_cleaned_of_foreign_urls_and_ids` | 1 |
| UT-JDG-11 | `tests/unit/agents/test_wp3_judge.py::test_ut_jdg_11_provider_failure_defaults` | 1 |
| UT-PRM-01 | `tests/unit/agents/test_wp3_prompts.py::test_ut_prm_01_evidence_rules_and_misleading_rules_present` | 1 |
| UT-PRM-02 | `tests/unit/agents/test_wp3_prompts.py::test_ut_prm_02_untrusted_text_cannot_close_its_tag` | 1 |
| IT-ORC-01 | `tests/integration/orchestrator/test_wp3_pipeline.py::test_it_orc_01_happy_path_two_claims` | 1 |
| IT-ORC-02 | `tests/integration/orchestrator/test_wp3_pipeline.py::test_it_orc_02_cross_claim_gate` | 1 |
| IT-ORC-03 | `tests/integration/orchestrator/test_wp3_pipeline.py::test_it_orc_03_judge_requested_research_round_two` | 1 |
| IT-ORC-04 | `tests/integration/orchestrator/test_wp3_pipeline.py::test_it_orc_04_auto_reresearch_then_fast_path` | 1 |
| IT-ORC-05 | `tests/integration/orchestrator/test_wp3_pipeline.py::test_it_orc_05_source_error_isolated` | 1 |
| IT-ORC-06 | `tests/integration/orchestrator/test_wp3_pipeline.py::test_it_orc_06_judge_provider_failure` | 1 |
| IT-ORC-07 | `tests/integration/orchestrator/test_wp3_pipeline.py::test_it_orc_07_parse_vs_validation_exhaustion` | 1 |
| IT-ORC-08 | `tests/integration/orchestrator/test_wp3_pipeline.py::test_it_orc_08_per_claim_hard_timeout` | 1 |
| IT-ORC-09 | `tests/integration/orchestrator/test_wp3_pipeline.py::test_it_orc_09_analyst_failure_still_assembles` | 1 |
| IT-ORC-10 | `tests/integration/orchestrator/test_wp3_pipeline.py::test_it_orc_10_budget_exhaustion_no_exception` | 1 |
| IT-ORC-11 | `tests/integration/orchestrator/test_wp3_pipeline.py::test_it_orc_11_extractor_failures` | 1 |
| IT-ORC-12 | `tests/integration/orchestrator/test_wp3_pipeline.py::test_it_orc_12_non_english_zero_provider_calls` | 1 |
| IT-ORC-13 | `tests/integration/orchestrator/test_wp3_pipeline.py::test_it_orc_13_verified_floor_end_to_end` | 1 |
| IT-ORC-14 | `tests/integration/orchestrator/test_wp3_pipeline.py::test_it_orc_14_cancellation_leaves_no_tasks` | 1 |
| IT-ORC-15 | `tests/integration/orchestrator/test_wp3_pipeline.py::test_it_orc_15_frozen_bundles_skip_research` | 1 |
| IT-ORC-16 | `tests/integration/orchestrator/test_wp3_pipeline.py::test_it_orc_16_claim_concurrency_respected` | 2 |
| CT-01 | `tests/contract/test_wp4_contract_api.py::test_ct_01_verify_returns_verification_result` | 1 |
| CT-02 | `tests/contract/test_wp4_contract_api.py::test_ct_02_health_shape` | 4 |
| CT-03 | `tests/contract/test_wp4_contract_api.py::test_ct_03_validation_error_envelope` | 9 |
| CT-04 | `tests/contract/test_wp4_contract_api.py::test_ct_04_never_bare_detail` | 12 |
| CT-05 | `tests/contract/test_wp4_contract_api.py::test_ct_05_no_claims` | 1 |
| CT-06 | `tests/contract/test_wp4_contract_api.py::test_ct_06_language_not_supported` | 1 |
| CT-07 | `tests/contract/test_wp4_contract_api.py::test_ct_07_llm_unavailable` | 1 |
| CT-08 | `tests/contract/test_wp4_contract_api.py::test_ct_08_rate_limit_21st_request` | 1 |
| CT-09 | `tests/contract/test_wp4_contract_api.py::test_ct_09_forbidden_origin` | 3 |
| CT-10 | `tests/contract/test_wp4_contract_api.py::test_ct_10_service_busy` | 1 |
| CT-11 | `tests/contract/test_wp4_contract_sse.py::test_ct_11_frames_ids_terminal_public_only` | 4 |
| CT-12 | `tests/contract/test_wp4_contract_sse.py::test_ct_12_post_start_error_is_error_event` | 6 |
| CT-13 | `tests/contract/test_wp4_contract_models.py::test_ct_13_fixture_is_up_to_date` | 2 |
| CT-14 | `tests/contract/test_wp4_contract_api.py::test_ct_14_identical_request_is_cache_hit` | 8 |
| UT-SVC-01 | `tests/unit/service/test_wp4_service_units.py::test_ut_svc_01_format_sse_splits_multiline_data` | 1 |
| UT-SVC-02 | `tests/unit/service/test_wp4_service_units.py::test_ut_svc_02_overflow_drops_low_priority_first` | 2 |
| UT-SVC-03 | `tests/unit/service/test_wp4_service_units.py::test_ut_svc_03_disconnect_poll_cancels_run_task` | 4 |
| UT-SVC-04 | `tests/unit/service/test_wp4_service_units.py::test_ut_svc_04_record_run_increments_every_metric` | 4 |
| UT-SVC-05 | `tests/unit/service/test_wp4_service_units.py::test_ut_svc_05_sliding_window_with_fake_clock` | 4 |
| SEC-01 | `tests/security/test_wp4_security.py::test_sec_01_ssrf_private_targets_blocked` | 12 |
| SEC-02 | `tests/security/test_wp4_security.py::test_sec_02_injection_page_stays_inside_source_delimiters` | 2 |
| SEC-03 | `tests/security/test_wp4_security.py::test_sec_03_env_example_has_only_placeholders` | 3 |
| LOG-01 | `tests/integration/e2e_offline/test_wp7_e2e_offline.py::test_log_01_real_pipeline_never_logs_user_content` | 2 |
| LOG-03 | `tests/security/test_wp4_security.py::test_log_03_provider_error_logs_class_not_message` | 1 |
| LOG-04 | `tests/security/test_wp4_security.py::test_log_04_request_received_has_hash_and_length` | 2 |
| UT-UI-01 | `vitest: UT-UI-01 sse parser` | 1 |
| UT-UI-02 | `vitest: UT-UI-02 traceReducer` | 1 |
| UT-UI-03 | `vitest: UT-UI-03 fallback to verifyJson before the first event` | 1 |
| UT-UI-04 | `vitest: UT-UI-04 VerdictCard` | 1 |
| UT-UI-05 | `vitest: UT-UI-05 resultState` | 1 |
| UT-UI-06 | `vitest: UT-UI-06 ContextGap and ConflictNote` | 1 |
| UT-UI-07 | `vitest: UT-UI-07 abort closes the stream` | 1 |
| UT-UI-08 | `vitest: UT-UI-08 manifest` | 1 |
| EV-01 | `tests/unit/eval/test_wp6_golden.py::test_ev_01_load_golden_claims_v1_counts_and_split` | 1 |
| EV-02 | `tests/unit/eval/test_wp6_golden.py::test_ev_02_contamination_guard_against_real_prompts` | 1 |
| EV-03 | `tests/unit/eval/test_wp6_runner.py::test_ev_03_runner_writes_a_row_for_every_claim_and_run` | 1 |
| EV-04 | `tests/unit/eval/test_wp6_runner.py::test_ev_04_claim_matching_picks_max_jaccard` | 1 |
| EV-05 | `tests/unit/eval/test_wp6_runner.py::test_ev_05_incomplete_run_writes_incomplete_and_skips_history` | 1 |
| EV-06 | `tests/unit/eval/test_wp6_freeze.py::test_ev_06_freeze_then_use_bundles_reproduces_identical_bundles` | 1 |
| EV-07 | `tests/unit/eval/test_wp6_report_compare.py::test_ev_07_report_sections_in_order` | 1 |
| EV-08 | `tests/unit/eval/test_wp6_report_compare.py::test_ev_08_keep_rule_cases` | 1 |
| E2E-01 | `tests/integration/e2e_offline/test_wp7_e2e_offline.py::test_e2e_01_verify_json_five_verdicts` | 8 |
| E2E-02 | `tests/integration/e2e_offline/test_wp7_e2e_offline.py::test_e2e_02_stream_events_and_order` | 2 |
| E2E-03 | `tests/integration/e2e_offline/test_wp7_e2e_offline.py::test_e2e_03_eval_cli_on_demo_set_in_replay` | 1 |
| E2E-04 | `tests/integration/e2e_offline/test_wp7_e2e_offline.py::test_e2e_04_lint_imports` | 1 |

---

## Resolution (remediation pass, 2026-12-12)

DESIGN.md §0 rows are tagged `AUDIT-COR-<ID>`. Orchestrator tests are in `tests/integration/orchestrator/test_audit_orchestrator.py` (all on the yielding scripted provider, and all assert the trace is balanced).

| ID | Status | Test(s) |
|----|--------|---------|
| H-1 | Fixed: per-stage deadline (T3, T5) computed after the semaphore is acquired, capped at the request deadline; judge not called with < `JUDGE_MIN_SECONDS_LEFT` | `::test_audit_cor_h1_slow_sibling_does_not_starve_fast_claims_judge`, `::test_audit_cor_h1_queued_claims_clock_starts_at_the_semaphore` |
| M-1 | Fixed: fetch snapshots store claim-independent page text; window recomputed per claim on replay; legacy entries still replay | `tests/unit/search/test_audit_fetch.py::test_audit_cor_m1_fetch_snapshot_is_claim_correct`, `::test_audit_cor_m1_legacy_window_entries_replay` |
| M-2 | Fixed: cancelled/timed-out agents emit `agent_finished` (defaulted), failed `tool_result`s for open calls and an `llm_call` for the in-flight call; cancelled research stage emits `stage_finished failed`; cancelled runs in `TraceSummary.agent_runs`; sidebar shows unfinished agents as failed | `::test_audit_cor_m2_timed_out_agent_is_accounted`; `e2e_offline/test_wp7_e2e_offline.py::test_e2e_02_stream_events_and_order`; `extension/tests/traceReducer.test.ts` (audit_cor_m2_…) |
| M-3 | Fixed: orchestrator tests for F14, F15, F19, F20, F22 (flag, confidence source, judge defaulted), F23, F25 | `::test_audit_cor_m3_f14_conflict_audit_defaulted`, `::…_f15_cross_claim_failed_on_every_verdict`, `::…_f19_judge_forced`, `::…_f20_judge_refusal_end_to_end`, `::…_f22_budget_exhausted_flag`, `::…_f23_no_judge_call_without_time_to_finish`, `::…_f25_reresearch_denied_at_grant` |
| M-4 | Fixed: scripted providers always `await asyncio.sleep(delay)` | `tests/unit/core/test_audit_scripted.py::test_audit_cor_m4_zero_delay_step_still_yields` |
| L-1 | Fixed (spec aligned to code: fractional days, DESIGN §12.2) | existing `tests/unit/deterministic/test_wp2_recency.py::test_ut_rec_01_economic_political_boundaries` (unchanged) |
| L-2 | Fixed: values that round onto the threshold print unrounded | `tests/unit/deterministic/test_wp2_verdict_rules.py::test_audit_cor_l2_rule_text_never_contradicts_its_boolean` |
| L-3 | Fixed: cross-claim timeout emits the `cross_claim_failed` degradation event | `::test_audit_cor_l3_cross_claim_timeout_is_traced` |
| L-4 | Fixed: UT-CA-03 asserts the §18 values; CT-13 compares enum value sets and nullability; IT-ORC-10 superseded by the stronger F22 test | `tests/unit/agents/test_wp3_auditors.py::test_ut_ca_03_no_conflict_coerced_and_failure_default`, `tests/contract/test_wp4_contract_models.py::test_ct_13_types_ts_matches_models`, `::test_audit_cor_m3_f22_budget_exhausted_flag` |
| L-5 | Fixed: `TraceSummary.degradations` holds `Degradation` values only | `::test_audit_cor_l3_cross_claim_timeout_is_traced` (asserts the list contents) |
| L-6 | Fixed: `try_reserve_llm_call` refuses once the token cap is reached | `tests/unit/core/test_core_misc.py::test_audit_cor_l6_token_cap_is_hard` |

Counts: 11 of 11 fixed (1 High, 4 Medium, 6 Low); none deferred.
