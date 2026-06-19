# ClaimTrace — Audit & Calibration Notes (compact reference)

> Compact record of the 2026-06-17/18 working session: Step 8 implications, golden-set
> rebuild, few-shot contamination, and the calibration/trust audit. Sibling to
> `plan/ROADMAP.md` (the executable step list). Read this for the *why*; read ROADMAP for
> *what to do next*.

---

## 1. Step 8 implication — it was NOT a DISPUTED-only change
"Step 8" bundled Steps 2–7, several of which touch **shared code paths every verdict flows
through**. Only the DISPUTED slice was re-measured (5/7); the 74.3% full baseline is **stale**.
Re-measure the full set before trusting any non-DISPUTED number. Highest indirect-risk changes:

| Change (file) | Runs on | Risk to other categories |
|---|---|---|
| `_reserve_opposing_slot` (`evidence_ranking.py:284`) | every claim | Forces a CONTRADICTING source into top-5 → can flip VERIFIED→DISPUTED / trip FALSE. **Biggest risk.** |
| Credibility-weighted support/contradiction (`verdict_synthesizer.py:216-228`) | every claim | Rewrites support/contradiction scores → shifts §9.3 thresholds' meaning for FALSE/VERIFIED. |
| `RANKING_CONTENT_CHARS=1800` + snippet max_length→4000 | every source | Different text to the role/relevance LLM → cascades everywhere. |
| Decontextualized extraction (Step 5 prompt) | every claim | Different queries → different retrieval → everything downstream. |
| Judge "both sides → DISPUTED" hard rule (`verdict_synthesizer.py:319-325`) | every claim | Can pull borderline FALSE/VERIFIED toward DISPUTED/MISLEADING. |

**Gate when re-measuring:** FALSE ≥7/9, VERIFIED 8/8, MISLEADING 5/5 must hold or revert the lever.

## 2. The "1000-char limit" question — already solved
- `RawSource.snippet` Pydantic `max_length` was 1000, **already raised to 4000** (`models.py:44`).
  The 1800-char window flows into ranking end-to-end; that regression is fixed.
- To push the window past ~3500: bump `CONTENT_WINDOW_CHARS` / `RANKING_CONTENT_CHARS` (env)
  and keep `snippet` max_length ≥ that.
- **Judge-window gap (open improvement):** the judge reads `s.summary` (500-char display field)
  at `verdict_synthesizer.py:289`, NOT the full text — even though `RankedSource.snippet` already
  holds up to 4000. Fix = one line (read `snippet[:ranking_content_chars()]`), no schema change.
  Plus update the "500-character summaries" wording in the prompt. **Not yet applied** — it's the
  first improvement to measure against the new baseline.

## 3. Few-shot contamination (FIXED 2026-06-18)
Golden claims were baked into prompts as few-shot examples (model shown the answer). Rewrote all
to invented, out-of-set claims (zero-overlap grep verified):
- `claim_extraction.py:77-85` — generic examples (water myth, Kilimanjaro, standardized testing,
  exercise/diabetes, Germany GDP decontextualization demo, Brazil World Cup).
- `verdict_synthesizer.py:332-340` — DISPUTED example (organic food nutrition), MISLEADING
  example (Country Z electric-vehicle count).
**Principle going forward:** eval set and few-shot set must stay disjoint.

## 4. New golden set (v2, canonical 2026-06-18)
25 claims, news/contested-first, stable ground truth, weighted FALSE 5 / VERIFIED 4 / DISPUTED 6
/ MISLEADING 6 / UNVERIFIABLE 4. Old 35 archived as `claims_legacy35.json`. See
`tests/golden_set/README.md`. **Not comparable** to the 74.3% legacy number (different claims).

## 5. External (ChatGPT) audit — calibration, not classification
Classification/verdict logic is good; the **numbers don't feel earned**. Confirmed in code:
- **Source-score entropy too low.** `SourceList.tsx:23` shows the raw `credibility_score`, a
  quantized lookup constant (NYT/Guardian/NPR/PBS=7.5, USA Today=6.5 in `domain_tiers.py`). The
  varying `composite_score` (relevance+recency) is computed but never shown → "7.5, 7.5, 7.5".
- **Two axes conflated.** `confidence = (avg_credibility/10) × agreement_factor`
  (`verdict_synthesizer.py:235`) blends *source quality* and *claim consensus* into one number.
- **DISPUTED over-eager.** `agreement_factor` drops on a *single* contradicting source (raw
  count, `:232-234`); `_reserve_opposing_slot` promotes dissent regardless of authority →
  3-support/1-weak-contradict → DISPUTED 47% (too pessimistic). Empirically confirms the Step 8
  regression risk.
- **Design rule:** do NOT fake credibility precision ("Reuters 8.9"). Deterministic table can't
  honestly justify per-outlet decimals (Rule 4). Honest entropy = surface composite + split axes.

## 6. Architecture & differentiator (honest read)
- **More than an LLM wrapper?** Partly. Real depth = deterministic evidence layer (credibility/
  recency/composite, LLM can't override), failure isolation, hallucination guards, provider
  abstraction, `_reserve_opposing_slot`. BUT under Option 2 the **LLM decides the verdict** — the
  moat is the *traceable evidence pipeline feeding it*, not the verdict step.
- **Differentiator = transparency/traceability.** Today: ReasoningChain + Step-1 sidebar (tally,
  per-source credibility/tier, supporting/opposing groups) — already better than most consumer
  tools. Gaps vs best-in-class: explanation is post-hoc narrative not *attribution*; the decisive
  source isn't surfaced; deterministic metrics aren't exposed; dissent is detected but not framed.

## 7. Prioritized improvements (from the audit)
- **High impact / low cost:** re-measure full set on clean baseline · judge-window fix (§2) ·
  surface deterministic metrics + dissenting source in UI · split Quality vs Consensus (B1/B4).
- **High impact / high cost:** retrieval upgrade (dedicated counter-claim queries — fixes
  nuclear/coffee class) · grow eval set to ~100–150 · dedicated stance/NLI scorer.
- **Low impact / low cost:** continuous recency decay · domain de-dup · graded context_risk.
- **Not now:** 7th agent / 6th verdict type (frozen) · fine-tuning · sentence-level attribution
  (the finish line of transparency, defer until retrieval + eval set are solid).

## 8. Execution plan (this session → next)
**Phase A — clean foundation (DONE 2026-06-18 except the run):** new 25-claim set · archive old ·
de-contaminate few-shots · historic doc · **run `v2-clean-baseline` (current HEAD only).**
**Phase B — calibration/trust, measured one-at-a-time vs the new baseline:**
- B1 (logic+display): split confidence into **Source Quality** (avg composite) + **Consensus**
  (credibility-weighted agreement); keep an overall but show components. `models.py` +
  `verdict_synthesizer.py` + `ConfidenceMeter.tsx` + `types.ts`.
- B2 (logic): credibility-weight `agreement_factor` (one weak dissent ≠ big drop). Fixes Claim 2.
- B3 (logic): gate `_reserve_opposing_slot` on authority (composite threshold) → fewer false
  DISPUTED.
- B4 (display): show `composite_score` per source instead of the lone credibility constant.
- Discipline: B1-UI + B4 can ship together (accuracy-neutral); B2 & B3 each get their own
  measured run, kept only if FALSE/VERIFIED don't regress.

**"Did we improve?" methodology:** one run on a new set = a **new anchor, not a before/after**.
Report per-type accuracy + Option-2-vs-deterministic delta + a failure-mode narrative vs the
documented pre-Step-8 failure modes. A true A/B would require running the new set on the
pre-Step-8 commit too (deferred).

---

## 9. v2-clean-baseline RESULT (2026-06-18, recorded)
Groq `llama-3.3-70b`, full 25/25 (3 key rotations). **Option 2 = 52.0% (13/25)** vs
deterministic 36.0% (+16 pp). NOT comparable to legacy 74.3% (different/harder claims + the
legacy MISLEADING 5/5 was partly the leaked few-shots).

| Type | Score | Failure pattern |
|---|---|---|
| VERIFIED | 4/4 | clean |
| FALSE | 4/5 | ivermectin → DISPUTED (genuinely mixed sources) |
| **DISPUTED** | **4/6** | **fixed (legacy 1/7)**; misses = nuclear, UBI → MISLEADING (retrieval found no dissent) |
| **MISLEADING_CONTEXT** | **0/6** | **collapsed**; scattered → FALSE×3, VERIFIED, DISPUTED, UNVERIFIABLE |
| UNVERIFIABLE | 1/4 | predictions/conspiracy → MISLEADING/FALSE (over-reach) |

### Data-backed root causes (from per-claim metrics)
1. **MISLEADING→FALSE on "true premise, false implication".** `misleading-04` (base-rate
   fallacy): NIH/JAMA sources refute the *conclusion* → labelled CONTRADICTING → contradiction
   0.60, `context_risk=1.0` BUT the MISLEADING rule needs contradiction<0.6 → FALSE fires.
   The system can't tell "literal claim is false" from "literal claim true, implication false."
   **Likely worsened by Step 8** reserve_opposing_slot + credibility-weighting flooding the
   judge with high-authority refuting sources.
2. **Context-gap detector both under- and over-fires.** `misleading-02` (US COVID deaths):
   `context_risk=0.0` — missed the per-capita omission → all-SUPPORTING → VERIFIED. Yet it
   fired wrongly on `disputed-04` (nuclear) and `unverifiable-01` (recession) → MISLEADING.
   Binary + noisy.
3. **UNVERIFIABLE over-reach:** future predictions (recession, bitcoin) get `context_risk=1.0`
   → MISLEADING instead of "unfalsifiable → UNVERIFIABLE."
4. **DISPUTED misses are retrieval gaps:** nuclear/UBI returned no contradicting source →
   nothing for reserve_opposing_slot to promote (same class as legacy nuclear/coffee).

### Fix priority (next)
- **P1 — Judge FALSE-vs-MISLEADING boundary:** prompt rule "if the literal statement is
  factually accurate but the implied conclusion is unsupported → MISLEADING_CONTEXT, not FALSE";
  stance/role must be about the LITERAL claim, not its implication. (`verdict_synthesizer.py`,
  `evidence_ranking.py` role definition.) Biggest lever (6 claims).
- **P2 — Context-gap precision (Phase 4):** detect the archetypes (absolute-vs-per-capita,
  correlation-vs-causation, cherry-picked timeframe) AND stop firing on predictions/genuine
  disputes. Graded, archetype-tagged `context_risk`. (`context_analysis.py`.)
- **P3 — UNVERIFIABLE routing:** recognise unfalsifiable/future/speculative framing →
  UNVERIFIABLE. (extraction or judge.)
- **P4 — Dedicated counter-claim retrieval** for the DISPUTED retrieval gaps.
- Then the calibration items B1/B2/B3 (confidence axes, weighted agreement, gated reserve).

Keys: OWJ active (finished last 6, quota left); kCI = untouched backup; jGl/Dgi exhausted 06-18.
