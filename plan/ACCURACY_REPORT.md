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
- **`v3-after-p3`** (2026-06-21, P3 KEPT — NEW BASELINE): **76.0% (19/25)**, +12pp vs P1+P2,
  +24pp vs clean baseline. P3 = judge-side "checkability gate" (future predictions / unfalsifiable
  conspiracies / unknowables → UNVERIFIABLE). **On-target and clean:** UNVERIFIABLE **2/4 → 4/4**
  (`01` recession + `02` conspiracy fixed, both `det`-confirmed: det=DISPUTED→UNVERIFIABLE),
  **zero regression** in the working categories (FALSE 4/5, VERIFIED 4/4, **DISPUTED 4/6→5/6**),
  and **no DISPUTED claim leaked into UNVERIFIABLE** (the one real risk — guardrails held).
  MISLEADING stayed 2/6 (`04`,`06` ✓ offset `02`,`03`→VERIFIED judge-noise). Run took 6 partial
  key-cycles across 2026-06-20→21 (free-tier recovery is ~1 claim/key per few hours when re-spent).
- **`v4-bugfix`** (2026-06-21, language-gate fix KEPT): **76.0% (19/25) — exactly flat vs P3.**
  The fix worked on target (`misleading-01` now reaches the judge → MISLEADING ✓, was a guaranteed
  miss), but the headline number didn't move: retrieval noise flipped `misleading-04`
  MISLEADING→FALSE this run (it was ✓ in `v3-after-p3`), cancelling the +1. **This is the
  empirical ceiling signal:** MISLEADING swings ±1–2 claims run-to-run, so any single-claim fix
  gets swamped by noise. Kept anyway — it's a correctness fix AND fixes a real demo bug (short
  highlighted snippets were rejected as non-English). No regression.
- **Status: 76% is the stable measured baseline and the practical ceiling on free-tier iteration.**
  Getting reliably past 76% needs either (a) killing retrieval noise (RawSource-level snapshot or
  paid Groq for repeated runs) or (b) fixing multiple borderline MISLEADING claims at once — both
  high-effort, low-return. **Accuracy work should STOP here**; higher-value work is the
  demo/transparency UX. Residual misses: MISLEADING borderline pairs (noisy), FALSE `ivermectin`
  (genuinely mixed), DISPUTED `nuclear` (no dissent retrieved). P1b remains REVERTED.

## 2. Scoreboard (per type)
| Type | Score | Status | One-liner |
|------|-------|--------|-----------|
| VERIFIED | 4/4 (100%) | ✅ good | clean |
| UNVERIFIABLE | 4/4 (100%) | ✅ good | P3 checkability gate routes predictions/conspiracies/unknowables correctly |
| FALSE | 4/5 (80%) | ✅ good | only ivermectin → DISPUTED (genuinely mixed sources) |
| DISPUTED | 5/6 (83%) | ✅ good | only nuclear → MISLEADING (retrieval found no dissent) |
| MISLEADING_CONTEXT | 2/6 (33%) | ⚠️ partial | `04`,`06` ✓; `02`,`03`→VERIFIED + `05`→DISPUTED (borderline/noisy); `01` extraction glitch |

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
| **P3** | UNVERIFIABLE routing — judge-side "checkability gate": future predictions / unfalsifiable conspiracies / unknowables → UNVERIFIABLE, with guardrails against poaching DISPUTED (mixed evidence) or sparse-but-checkable claims. Surgical (not P1b's blunt ranking change). | `agents/verdict_synthesizer.py` (judge prompt) | +2 UNVERIFIABLE (`01`,`02`) | **kept** (new baseline) | **Full `v3-after-p3` = 76% (19/25), +12pp vs P1+P2.** UNVERIFIABLE **2/4→4/4** (`01`,`02` fixed, `det`-confirmed det=DISPUTED→UNVERIFIABLE; `03`,`04` held). **Zero regression** in working categories (FALSE 4/5, VERIFIED 4/4, **DISPUTED 4/6→5/6**) and **NO DISPUTED leaked into UNVERIFIABLE** — the guardrails held. MISLEADING stayed 2/6 (`04`,`06` ✓ offset `02`,`03`→VERIFIED noise). Clean keep — opposite of P1b. |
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
| 2026-06-20 | `v3-after-p1b` (separate experiment branch) | P1b ranking stance=literal core | **64.0% (16/25)** | 3/5↓ | 4/4 | 4/6 | 1/6↓ | 4/4↑ | **REVERT** — ties but regresses FALSE+MISLEADING; too blunt. UNVERIFIABLE win reassigned to P3. |
| 2026-06-20 | `p3-unverif-slice` (slice) | P3 judge checkability gate | — | — | — | — | — | **4/4** (was 2/4) | **target win** — `01`,`02` fixed, `03`,`04` held; all 4 `det`-confirmed. Full regression run BLOCKED (all keys depleted). Projects ~72% if DISPUTED holds. |
| 2026-06-21 | `v3-after-p3` (full) | P3 judge checkability gate — completed via 6 partial key-cycles | **76.0% (19/25)** | 4/5 | 4/4 | **5/6**↑ | 2/6 | **4/4**↑ (was 2/4) | **KEEP — BASELINE.** UNVERIFIABLE `01`,`02` fixed (`det`-confirmed); zero regression (DISPUTED +1, no leak into UNVERIFIABLE); MISLEADING held 2/6. +12pp over P1+P2. In the 70–80% "good enough" target band. |
| 2026-06-21 | `v4-bugfix` (full) | language-gate bug fix (short English no longer mis-rejected) — completed via 3 key-cycles | **76.0% (19/25)** | 4/5 | 4/4 | 5/6 | 2/6 (now `01`,`06`) | 4/4 | **KEEP** (bug fix, not accuracy gain). Fix WORKED on target: `misleading-01` 0→✓. But overall flat — retrieval noise flipped `misleading-04` MISLEADING→FALSE this run (was ✓ in v3), cancelling the +1. **Demonstrates MISLEADING's ±1-2 run-to-run noise swamps single-claim fixes.** Kept for correctness + it fixes a real demo bug (short snippets rejected as non-English). No regression. |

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
