# ClaimTrace — Accuracy Report (living scoreboard)

> Operational scoreboard, updated after every measured run. For the *why* / decision history
> see `plan/AUDIT_CALIBRATION_NOTES.md`; for the executable step list see `plan/ROADMAP.md`.
> Source of truth for numbers: `tests/golden_set/results_history.json`.

---

## 1. Snapshot
- **Provider:** Groq `llama-3.3-70b-versatile` (`SKIP_LLM_QUERY_GEN=true`) · golden set =
  `tests/golden_set/claims.json` (25 claims).
- **`v2-clean-baseline`** (2026-06-18): **52.0% (13/25)** — the honest clean anchor (legacy
  74.3% was inflated by few-shot leakage, NOT comparable).
- **`v2-after-p1`** (2026-06-18, P1 kept): **60.0% (15/25)**, +8pp. BUT the +2 claims are
  `disputed-03` + `unverifiable-04` — **neither is a MISLEADING claim**, which is what P1
  targets. MISLEADING stayed **0/6**. So the gain is in categories P1 doesn't touch → most
  likely **retrieval noise, not P1's mechanism**. True accuracy sits in a ~52–60% noise band.
- **`v2-after-p1-p2`** (2026-06-19, P1+P2 KEPT — NEW BASELINE): **64.0% (16/25)**, +12pp vs
  clean baseline, +4pp vs P1-alone. **This time the gains are ON-TARGET and `det`-confirmed:**
  MISLEADING **0/6 → 2/6** (`misleading-02` VERIFIED→MISLEADING via P2's per-capita archetype;
  `misleading-06` det=FALSE→MISLEADING via P1's literal-truth check — a judge override the
  deterministic rule *cannot* produce, so NOT noise) and UNVERIFIABLE **1/4 → 2/4**
  (`unverifiable-03` det=VERIFIED→UNVERIFIABLE, `unverifiable-04` det=MISLEADING→UNVERIFIABLE —
  judge correctly routes speculative/future claims). **Zero regression** in VERIFIED 4/4,
  FALSE 4/5, DISPUTED 4/6. Run took 3 key rotations (kCI→jGl→OWJ) across the daily rollover.
- **`v3-after-p1b`** (2026-06-20, P1b — ranking stance judges literal core — TESTED, **REVERTED /
  NOT ADOPTED**): **64.0% (16/25)**, exactly TIES the baseline but **reshuffles** categories and
  **regresses a working one**. P1b suppresses CONTRADICTING labels globally, which:
  - ✅ fixed `misleading-04` (its exact target: contradiction 0.81→0.40 → judge MISLEADING) and
    pushed UNVERIFIABLE **2/4 → 4/4** (`unverifiable-01` DISPUTED→UNVERIF, `02` conspiracy
    FALSE→UNVERIF — the under-contradicted claims fall through to UNVERIFIABLE);
  - ❌ but regressed **FALSE 4/5 → 3/5** (`false-05` brain-myth → DISPUTED — a *working* category)
    and lost both prior MISLEADING wins (`misleading-02`→VERIFIED, `06`→FALSE), so MISLEADING **2/6
    → 1/6**.
  - Net flat (64%) **with a regression in FALSE** → fails the keep rule (§6 step 4). **Reverted.**
    The mechanism is too blunt (global CONTRADICTING suppression). **Forward baseline stays P1+P2
    on branch `accuracy/misleading-p1-p2-2026-06-19`; build P3 from there, NOT from the P1b branch.**
  - **Key takeaway:** the UNVERIFIABLE 2/4→4/4 jump is a REAL, valuable signal — but it must be
    captured *surgically by P3* (route conspiracy/prediction framing to UNVERIFIABLE in the judge),
    not as a side effect of breaking the FALSE/MISLEADING contradiction signal.
- **Status:** P1+P2 KEPT as the baseline (64%). P1b TESTED+REVERTED. Remaining misses are the harder
  residue: MISLEADING true-premise/false-conclusion (`misleading-03/04`) and UNVERIFIABLE
  conspiracy/prediction (`unverifiable-01`/`02`) — both now assigned to **P3** (surgical, judge-side).

## 2. Scoreboard (per type)
| Type | Score | Status | One-liner |
|------|-------|--------|-----------|
| VERIFIED | 4/4 (100%) | ✅ good | clean |
| FALSE | 4/5 (80%) | ✅ good | only ivermectin → DISPUTED (genuinely mixed sources) |
| DISPUTED | 4/6 (67%) | ⚠️ partial | fixed from 1/7; 2 misses = retrieval found no dissent |
| MISLEADING_CONTEXT | 2/6 (33%) | ⚠️ partial | P1+P2 fixed `02`,`06`; `03`,`04` still → FALSE (true-premise/false-conclusion, needs P1b); `05`→DISPUTED, `01`→FALSE |
| UNVERIFIABLE | 2/4 (50%) | ⚠️ partial | judge routes `03`,`04` (speculative/future) correctly; `01`→DISPUTED, `02` conspiracy→FALSE (needs P3) |

## 3. What's working (with evidence)
- **DISPUTED fixed: 4/6 vs legacy 1/7.** `_reserve_opposing_slot` surfaces dissent into the
  top-5, and Option 2 correctly overrides the deterministic rule's over-eager DISPUTED on
  `false-01/03/05` (det said DISPUTED, LLM said FALSE — correct).
- **VERIFIED 4/4 and FALSE 4/5 stable** after removing the contaminated few-shots — the
  de-contamination did not hurt the categories that worked.
- **Option 2 (LLM judge) beats the deterministic rule by +16 pp** and did so consistently
  across all three baseline runs — the LLM layer is earning its place.

## 4. What's NOT working (symptom · root cause · example)
- **MISLEADING_CONTEXT 0/6 — the dominant problem.**
  - **(a) "True premise, false implication" → FALSE.** For base-rate / cherry-pick claims the
    sources refute the *implied conclusion*, get tagged CONTRADICTING, contradiction climbs, and
    FALSE wins. `misleading-04` (most hospitalized were vaccinated): NIH/JAMA CONTRADICTING →
    contradiction 0.60, `context_risk=1.0`, but the MISLEADING rule needs contradiction<0.6 →
    **FALSE**. The system can't separate "literal claim is false" from "literal claim true,
    conclusion false." Likely **worsened by Step 8** (reserve+credibility-weighting flood the
    judge with high-authority refuting sources).
  - **(b) Context gap missed → VERIFIED.** `misleading-02` (US most COVID deaths): `context_risk
    =0.0` (didn't notice missing per-capita) → 5 SUPPORTING → **VERIFIED** at 0.83 confidence.
- **Context-gap detector is noisy both ways.** Under-fires on `misleading-02`; mis-fires on
  `disputed-04` (nuclear) and `unverifiable-01` (recession), dragging both to MISLEADING. Binary
  + unreliable, and it gates the whole MISLEADING category.
- **UNVERIFIABLE 1/4 — over-reach.** Future predictions (`unverifiable-01` recession,
  `unverifiable-04` bitcoin) → MISLEADING via mis-fired `context_risk`; conspiracy → FALSE. No
  "unfalsifiable/speculative → UNVERIFIABLE" recognition.
- **DISPUTED 2 misses are retrieval gaps.** `disputed-04` (nuclear), `disputed-03` (UBI) returned
  no contradicting source → nothing for reserve-opposing-slot to promote → context-gap fired →
  MISLEADING. Same class as the old nuclear/coffee failures.

> Note: in every MISLEADING/UNVERIFIABLE failure `got == deterministic` — both the LLM and the
> rule miss these, so it's a genuine capability gap, not a judge-vs-rule disagreement.

## 5. Fix backlog
Status legend: `todo` / `in-progress` / `kept` / `reverted`.

| ID | Hypothesis | Files | Expected | Status | Measured result |
|----|-----------|-------|----------|--------|-----------------|
| **P1** | Judge FALSE-vs-MISLEADING boundary (literal-truth check). First cut = judge prompt only (`verdict_synthesizer.py`); role-label change (P1b) held back. | `agents/verdict_synthesizer.py` | up to +6 (MISLEADING) | **kept** (no regression) | **Full `v2-after-p1` = 60% (+8pp), but MISLEADING 0/6 — slice's 2/6 did NOT reproduce.** `misleading-04`/`06` were MISLEADING in the slice, FALSE in the full run (retrieval-noise flip). The +8pp came from `disputed-03`+`unverifiable-04` (non-target → noise). P1 kept because it satisfies the rule (no FALSE/VERIFIED/DISPUTED regression) and its mechanism works when retrieval cooperates — but it is **necessary-not-sufficient** for MISLEADING. Needs **P1b** (stance judges literal claim) + **P2** + noise control. |
| **P2** | Context-gap precision: added base-rate-fallacy + correlation-vs-causation + per-capita archetypes AND a "do NOT flag" guard (genuine disputes / future predictions / plain true-or-false). Prompt-only; graded `context_risk` deferred to P2b. | `agents/context_analysis.py` | +MISLEADING (`02`,`03`), −false-MISLEADING on `disputed-04`/`unverifiable-01` | **kept** (new baseline) | **Full `v2-after-p1-p2` = 64% (16/25), +4pp vs P1.** ON-TARGET this time: MISLEADING 0/6→2/6 (`02` per-capita via P2; `06` via P1 literal-truth, both `det`-confirmed overrides) + UNVERIFIABLE 1/4→2/4 (judge routes `03`/`04` speculative). Zero regression. `03`/`04` true-premise still→FALSE → needs **P1b**. |
| **P1b** | Ranking stance judges the claim's LITERAL FACTUAL CORE, not its implied conclusion; a source that accepts the fact but rejects the inference → NEUTRAL, not CONTRADICTING. | `agents/evidence_ranking.py` (`_SYSTEM_PROMPT`) | +MISLEADING (`03`,`04`) | **reverted** | **Full `v3-after-p1b` = 64% (16/25) — TIES baseline but reshuffles + regresses FALSE.** Fixed `misleading-04` (contradiction 0.81→0.40) and lifted UNVERIFIABLE 2/4→4/4, BUT regressed FALSE 4/5→3/5 (`false-05`→DISPUTED) and lost MISLEADING `02`+`06` (2/6→1/6). Global CONTRADICTING suppression is too blunt. Fails keep rule (regression in working FALSE). **Reverted; capture the UNVERIFIABLE win via P3 instead.** |
| **P3** | UNVERIFIABLE routing for unfalsifiable/future/speculative framing — **surgical, judge-side** (do NOT use P1b's blunt ranking change). P1b proved the UNVERIFIABLE gain is real (2/4→4/4); P3 must get it WITHOUT touching FALSE/MISLEADING contradiction signal. | judge prompt (`verdict_synthesizer.py`) | +2 UNVERIFIABLE (`01`,`02`) | todo | — |
| **P4** | Dedicated counter-claim retrieval for DISPUTED gaps (nuclear/UBI). | `agents/evidence_retrieval.py` | +2 DISPUTED | todo | — |
| **B1/B2/B3** | Calibration: split confidence into Source Quality + Consensus; credibility-weight agreement; gate reserve-opposing-slot on authority. | `models.py`, `verdict_synthesizer.py`, `ConfidenceMeter.tsx` | trust + tames over-eager DISPUTED | todo | — |
| **B4** | Display `composite_score` per source (honest entropy; no faked decimals). | `SourceList.tsx` | trust (accuracy-neutral) | todo | — |

## 6. Iteration methodology (how we measure)
One change at a time, compared per-type against the current baseline:
1. **Build** one fix (P_n).
2. **Fast slice check** — `run_golden_local.py <label> --filter=<category>` on the affected
   categories (cheap; not recorded). Watch a known-good category for collateral damage.
3. **Full confirm** — if the slice improves, run the full 25 (`run_golden_local.py v2-after-Pn`)
   to catch **cross-category regressions** (the Step 8 lesson).
4. **Decide** — **keep** only if net-positive AND no regression in FALSE/VERIFIED/DISPUTED; the
   kept run becomes the new baseline. Else **revert**. Log the result either way.
5. Repeat. **P1 and P2 interact (both hit MISLEADING) — never batch; P1 first, re-baseline,
   then P2.** Display-only items (B4, B1-UI) need no measured run.

Quota: one full 25-run ≈ 3 free Groq keys/day; ~$0.25/run on paid (then run full every time).

## 7. Run log (append-only)
| Date | Label | Change tested | Overall | FALSE | VERIFIED | DISPUTED | MISLEADING | UNVERIF | Decision |
|------|-------|---------------|---------|-------|----------|----------|-----------|---------|----------|
| 2026-06-18 | `v2-clean-baseline` | clean set + de-contamination (baseline) | 52.0% (13/25) | 4/5 | 4/4 | 4/6 | 0/6 | 1/4 | **baseline** |
| 2026-06-18 | `p1-misleading` (slice) | P1 judge literal-truth check | — | — | — | — | **2/6** (was 0/6) | — | partial win; `04`,`06` fixed |
| 2026-06-18 | `p1-false` (slice) | P1 (collateral check) | — | **3/5** (was 4/5) | — | — | — | — | `false-03` FALSE→DISPUTED but `det` ALSO flipped → **retrieval noise, not P1** (judge prompt can't change `det`); clear-FALSE held |
| 2026-06-18 | `v2-after-p1` (full) | P1 judge literal-truth check (4 key rotations) | **60.0% (15/25)** | 4/5 | 4/4 | 5/6 | 0/6 | 2/4 | **keep** — no regression; but MISLEADING still 0/6 and the +2 are non-target (`disputed-03`,`unverifiable-04`) → gain is likely noise, not P1 |
| 2026-06-19 | `v2-after-p1-p2` | P1+P2 (context-gap precision) — completed via 3 key rotations | **64.0% (16/25)** | 4/5 | 4/4 | 4/6 | **2/6** (was 0/6) | **2/4** (was 1/4) | **KEEP — BASELINE.** On-target, `det`-confirmed MISLEADING fixes (`02` per-capita/P2, `06` literal-truth/P1) + UNVERIFIABLE speculative routing (`03`,`04`). No regression in FALSE/VERIFIED/DISPUTED. |
| 2026-06-20 | `v3-after-p1b` | P1b (ranking stance = literal core) — completed via 4 key rotations | **64.0% (16/25)** | **3/5** (↓) | 4/4 | 4/6 | **1/6** (↓) | **4/4** (↑) | **REVERT.** Ties overall but regresses FALSE (`false-05`→DISPUTED) and MISLEADING (`02`,`06` lost), only fixing `misleading-04`; UNVERIFIABLE 2/4→4/4 is real but entangled with the regression. Too blunt → not adopted. Forward baseline stays P1+P2. UNVERIFIABLE win to be captured surgically by P3. |

> **Measurement-noise note (now the #1 meta-issue):** retrieval (Serper + LLM ranking) is
> nondeterministic, so the SAME code gives different verdicts run-to-run. Hard evidence:
> `misleading-04` = FALSE (baseline) → MISLEADING (P1 slice) → FALSE (P1 full); `misleading-06`
> and `false-03` flipped the same way. A single 25-run carries ≈±2–3 claims (±8–12pp) of noise —
> **as large as the P1 delta itself.** The `det` column is the tell: if a verdict flips and `det`
> flips too, it's upstream retrieval, not the judge change.
>
> **Implication for the loop:** before chasing more prompt tweaks we should kill this noise.
> Best option = an **evidence-snapshot harness**: cache each claim's retrieved+ranked sources
> once, then run verdict-logic experiments (P1/P2/calibration) against the FIXED evidence.
> That removes Serper + the ranking-role noise — turning ±10pp run-to-run swing into clean
> attribution.

### Tooling — evidence-snapshot harness (BUILT 2026-06-18)
- `scripts/build_evidence_snapshot.py` — extraction→retrieval→ranking once per claim →
  `tests/golden_set/snapshots/<id>.json` (uses Serper+LLM quota ONCE; skips existing → resumable
  across key rotations). Freezes the noisy/expensive front half.
- `scripts/run_golden_snapshot.py [label]` — replays context+intra+verdict on the FROZEN
  evidence (no Serper, no ranking LLM) → `tests/golden_set/snapshot_history.json`. Use for all
  P1/P2/calibration A/Bs; per-type deltas are attributable to the code change, not retrieval.
- Validated: both compile; `Claim`/`RankedSource` survive JSON round-trip. **First live run
  pending** (quota was dry at build time). Freezes retrieval+ranking only — ranking experiments
  (P1b/B4) still need a live run.
- **Workflow once quota resets:** `build_evidence_snapshot.py` (rotate keys until 25/25 cached) →
  then iterate `run_golden_snapshot.py p2-snap`, etc. — fast, Serper-free, deterministic evidence.
