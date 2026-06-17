# Plan: Fix DISPUTED Verdict Accuracy

> ✅ **STATUS (2026-06-17): Fixes 1–3 IMPLEMENTED & committed (`3b99665`).** They moved DISPUTED
> 1/7 → **2/7** on a `--filter=disputed` re-test — below the ≥4/7 target. Root cause confirmed:
> two-sided retrieval is **insufficient** because dissent sources get out-ranked out of the top-5.
> **Superseded by [`plan/ROADMAP.md`](./ROADMAP.md) §4.2** — the next step is reserving a top-5
> slot for an opposing source in ranking (handoff Option 1), not more retrieval-query work.
> This file is retained for its root-cause analysis (still accurate).

> Revised 2026-06-15 after reading the actual verdict/context/retrieval code. The first
> draft's root cause was wrong (it assumed the LLM judge sees the deterministic advisory
> verdict — it does NOT). This version is grounded in the real prompts and the
> `groq-baseline-full` run data.

## Problem statement

From the `groq-baseline-full` run, DISPUTED is the worst category: **1/7 (14%) correct** —
5 of 7 disputed claims came back as MISLEADING_CONTEXT, 1 as UNVERIFIABLE.

| id | claim | got | intra_conflict_severity at judge |
|----|-------|-----|------|
| disputed-01 | Minimum wage always reduces employment | DISPUTED ✓ | 0.70 (fired) |
| disputed-02 | Moderate alcohol good for heart health | MISLEADING_CONTEXT ✗ | **0.80 (fired, but LLM ignored)** |
| disputed-03 | Keto diet best for long-term weight loss | MISLEADING_CONTEXT ✗ | < 0.5 (no signal) |
| disputed-04 | Nuclear power is the safest energy source | MISLEADING_CONTEXT ✗ | < 0.5 (no signal) |
| disputed-05 | Moderate coffee lowers heart disease risk | MISLEADING_CONTEXT ✗ | < 0.5 (no signal) |
| disputed-06 | Cutting tax rates increases gov revenue | MISLEADING_CONTEXT ✗ | < 0.5 (no signal) |
| disputed-07 | Homework improves primary-school achievement | UNVERIFIABLE ✗ | extraction → no_claims |

VERIFIED is 8/8 and FALSE is 7/9 — **any fix must not regress these.**

---

## Root cause (corrected, grounded in code)

### The judge's DISPUTED definition cannot be satisfied by one-sided evidence

`app/agents/verdict_synthesizer.py` lines 282–287 give the LLM these definitions verbatim:

```
- DISPUTED: credible sources contradict each other on this specific claim
- MISLEADING_CONTEXT: claim is technically accurate but materially incomplete
```

The judge does **not** receive the deterministic advisory verdict. It receives the raw
metrics (`support_score`, `contradiction_score`, `context_risk`,
`intra_conflict_severity`, `avg_credibility`, …) plus the top-5 source summaries
(lines 291–304).

For a genuinely-disputed claim like "coffee lowers heart disease risk", Serper returns
**all-supporting** sources, so:
- The DISPUTED definition ("sources contradict **each other**") is literally false — the
  retrieved sources agree. The judge correctly rules out DISPUTED *as defined*.
- `context_risk = 1.0` (the context agent almost always finds a gap on nuanced claims),
  and the claim is "technically accurate but incomplete" → judge picks MISLEADING_CONTEXT.

The judge is being internally consistent. The dispute is **invisible to it** because the
evidence it sees is one-sided.

### Why retrieval is one-sided (structural)

`.env` sets `SKIP_LLM_QUERY_GEN=true`, so the **deterministic** `_fallback_queries`
(`evidence_retrieval.py` lines 72–78) is what actually ran in the golden test:

```python
return [
    claim.text[:120],                       # direct
    f"{claim.text[:80]} official statistics",  # official → mainstream
    f"{claim.text[:80]} research study",       # academic → mainstream
]
```

All three angles seek the *authoritative/supporting* position. None seeks the dissent.
(The LLM query prompt at lines 44–55 has the same bias: Query 2 = gov sources, Query 3 =
academic — both pull the consensus side.) So for disputed topics the contradicting side
never enters the pool, which means:
- the ranking agent has nothing to label CONTRADICTING,
- the intra-claim-conflict agent has no disagreement to detect (so severity stays < 0.5),
- the judge's DISPUTED definition can't be met.

This is the foundational bottleneck: **fix the evidence, and the downstream signals
(intra-conflict, contradiction_score, the judge) light up on their own.**

### The one case where the signal WAS present — disputed-02

disputed-02 reached the judge with `intra_conflict_severity = 0.80`. The deterministic
rule would have said DISPUTED. But the judge prompt gives **no instruction on how to use
that number**, so the LLM ignored it and went with context_risk=1.0 → MISLEADING_CONTEXT.
A single explicit instruction recovers this case with zero retrieval changes.

### disputed-07 — extraction, not verdict

"Homework improves academic achievement" returned `no_claims`. Separate, cheap fix.

---

## Fix plan (re-ranked)

### Fix 1 — Two-sided evidence retrieval (FOUNDATIONAL)

**File:** `app/agents/evidence_retrieval.py` — `_fallback_queries` (and the LLM
`_SYSTEM_PROMPT` for symmetry).

Replace the third "research study" query with one that explicitly seeks the dissenting
side, so the contradicting evidence enters the pool for disputed topics:

```python
def _fallback_queries(claim: Claim) -> list[str]:
    return [
        claim.text[:120],                          # direct
        f"{claim.text[:80]} official statistics",  # official
        f"{claim.text[:80]} criticism OR conflicting evidence OR debate",  # dissent
    ]
```

For the LLM path, change Query 3 to: *"Adversarial / dissent search — find credible
sources that challenge, qualify, or report conflicting findings about the claim
(terms like 'conflicting', 'debate', 'criticism', 'limitations', 'meta-analysis')."*

Why this is foundational: it unblocks disputed-03/04/05/06 at the source. Once the
contradicting side is present, the existing ranking + intra-conflict + contradiction_score
machinery produces a real dispute signal with **no prompt change required**. It also
strengthens FALSE detection (more contradicting sources for actual myths).

**Regression risk (must measure):** for a true myth ("vaccines cause autism"), a
dissent query could surface junk anti-science sources and manufacture false
contradiction → risk of flipping FALSE → DISPUTED. Mitigations already in the pipeline:
- domain-credibility scoring down-weights low-cred sources (anti-vax blogs score ~4.0
  and are out-ranked / auto-dropped),
- the VERIFIED floor and FALSE rule both gate on `avg_credibility`.
- **Action:** after this change, check the FALSE category does not drop below 7/9 and
  VERIFIED stays 8/8 before keeping it.

Cost: zero extra API calls (still 3 queries). Effort: ~30 min. Highest leverage.

---

### Fix 2 — Verdict-judge prompt: sharpen DISPUTED vs MISLEADING_CONTEXT + use the conflict signal

**File:** `app/agents/verdict_synthesizer.py`, `system_content` (lines 282–290).

(a) Broaden the DISPUTED definition so it captures genuine expert disagreement, not only
literal contradiction *between the retrieved five*:

```
- DISPUTED: credible sources disagree on this claim, OR the claim is the subject of
  genuine ongoing expert/scientific disagreement (conflicting studies, mixed
  meta-analyses, no settled consensus). Choose this over MISLEADING_CONTEXT when the
  core dispute is about WHETHER the claim is true, not merely about missing context.
- MISLEADING_CONTEXT: the claim is literally true but omits context that changes its
  meaning (cherry-picked timeframe, missing base rate, correlation framed as causation).
  The underlying fact is NOT itself in dispute.
```

(b) Add an explicit decision rule that uses the metric already in the prompt:

```
Tie-breakers:
- If intra_conflict_severity >= 0.5, the sources already disagree → prefer DISPUTED.
- If you are choosing between DISPUTED and MISLEADING_CONTEXT and the claim is a
  contested empirical question (health, nutrition, economics, energy, education
  policy), prefer DISPUTED.
```

**Guard against VERIFIED/FALSE regression (critical):** add a constraint so this cannot
loosen settled science:

```
Do NOT use DISPUTED merely because a topic is politically controversial or because a
minority of low-credibility sources object. Settled findings backed by high-credibility
consensus remain VERIFIED or FALSE even if fringe disagreement exists.
```

(a) flips disputed-02 immediately (its intra_conflict_severity is already 0.80) and
amplifies Fix 1 for the rest. Effort: ~30 min.

---

### Fix 3 — Extraction: stop dropping intervention claims (quick win)

**File:** `app/agents/claim_extraction.py` — `_SYSTEM_PROMPT`.

disputed-07 returned `no_claims`. Add an example + a line so empirical
intervention claims aren't mistaken for policy opinion:

```
{"text": "Homework improves academic achievement for primary-school children.",
 "type": "other", "verbatim_span": "Homework improves academic achievement"}
```
> "Claims about the effect of an intervention (education, medicine, economics, policy)
> are empirical and MUST be extracted even when they read like an opinion."

Effort: ~15 min. Recovers exactly disputed-07.

---

### Fix 4 — CONTESTED source role (OPTIONAL / deferred)

Adding a 4th `SourceRole.CONTESTED` was in the first draft. **Demoted** — with Fix 1
producing real supporting+contradicting sources, the existing
SUPPORTING/CONTRADICTING/NEUTRAL roles already express the dispute, and a single
"this is debated" meta-analysis is captured well enough as NEUTRAL/CONTRADICTING. The
role touches `models.py`, the ranking agent contract, sidebar CSS, and several tests for
marginal additional signal. Only revisit if, after Fixes 1–3, disputed claims with a
*single* meta-analytic source still misfire.

---

## Implementation order & expected effect

| Order | Fix | File(s) | Effort | Targets |
|-------|-----|---------|--------|---------|
| 1 | Two-sided retrieval | `evidence_retrieval.py` | 30 min | disputed-03/04/05/06 (+ FALSE robustness) |
| 2 | Judge prompt + guard | `verdict_synthesizer.py` | 30 min | disputed-02 now; amplifies #1 |
| 3 | Extraction intervention fix | `claim_extraction.py` | 15 min | disputed-07 |
| 4 | CONTESTED role | models + ranking + UI | 2 hrs | deferred |

Do **1 + 2 + 3 together** (they're complementary and cheap), then measure. They share no
model-contract changes, so no `models.py` edit and no import-linter risk.

---

## Measurement plan

1. Finish `groq-baseline-full` (8 claims left; blocked on Groq quota reset).
2. Apply Fixes 1–3.
3. Run label `groq-after-disputed-fix` — same 35 claims, same model (`llama-3.3-70b-versatile`),
   same `SKIP_LLM_QUERY_GEN=true` so it's apples-to-apples.
4. **Pass criteria:**
   - DISPUTED: ≥ 4/7 (up from 1/7).
   - FALSE: ≥ 7/9 (no regression).
   - VERIFIED: 8/8 (no regression).
   - MISLEADING_CONTEXT: ≥ 3/5 (the genuine ones must stay).
5. If FALSE regresses, the dissent query is too aggressive → narrow it (drop "criticism",
   keep "conflicting evidence") or gate it on claim type.

---

## What we are NOT doing

- NOT changing the deterministic verdict priority order (§9.3) or the VERIFIED floor.
- NOT adding a 6th verdict type — the five are fixed (§9.3).
- NOT editing `models.py` in Fixes 1–3 (keeps the change low-risk, no contract churn).
- NOT touching cross-reference (inter-claim) logic — separate from intra-claim dispute.
