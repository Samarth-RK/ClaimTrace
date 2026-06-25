# ClaimTrace — v2 Reasoning Backlog

> Companion to `plan/ClaimTrace_Evaluation_and_V2_Roadmap.pdf` (the full real-case write-up).
> Source: a live test on a The Hindu article (US–Iran / Strait of Hormuz) cross-checked against
> an external ChatGPT review + an independent Claude review. Captures what is **deferred to v2**
> and why, so the post-ship direction stays honest and cost-aware.

## Context
On the hardest sub-claim ("the U.S. **will** lift its naval blockade") the engine correctly
returned **UNVERIFIABLE** (a future prediction → the P3 checkability gate), and the external
review independently reached the same verdict. Verdict quality + the transparency layer are the
product's strength. The review's deeper proposals are a research-grade rewrite that is **quota-
infeasible on the free tier** and **regression-prone** (a stance-precision change, P1b, already
regressed and was reverted), so they are deferred — not abandoned.

## Done (shipped, not v2)
- **V2-1** — UNVERIFIABLE wording: a sourced UNVERIFIABLE now reads "we can't fact-check this yet
  (e.g. a prediction)" instead of the self-contradictory "not enough credible evidence". Frontend
  mirror of the backend `n<2 OR avg_credibility<4.0` fast-path. (`analysisNarrative.ts`)
- **V2-2** — inter-claim conflict banner now lists each conflict's description + the two outlets,
  instead of a bare "sources contradict". (`InterConflictBanner.tsx`)

## Backlog (prioritised, cost-honest)
| ID | Item | Value | Cost / risk | Free-tier feasible? | Call |
|----|------|-------|-------------|---------------------|------|
| V2-3 | Tense/state awareness ("will" claim vs evidence saying "has") in the judge prompt | High | Med — prompt + re-validate on the golden set | ⚠️ needs runs | v2, paid Groq |
| V2-4 | Stance precision: direct-confirmation = support vs adjacent = neutral (a surgical retry of P1b) | High | Med — **regression-prone**; needs a RawSource-level snapshot harness | ❌ | v2 |
| V2-5 | Context-gap recall (P2 archetypes: per-capita, correlation≠causation, cherry-picked window) | Med | Med — noisy category (MISLEADING 2/6) | ❌ | v2 |
| V2-6 | Presupposition decomposition + semantic-contradiction layer (claim → hidden premises → atomic checks) | High (raises the ceiling) | **Very high** — ~3–9× LLM calls/claim, architectural rewrite | ❌ | v2 research, funded API + larger eval set |

## Independent findings worth keeping in mind
- C1 "Strait of Hormuz is open" → VERIFIED was borderline over-confident (2 of 5 sources actively
  support; 3 neutral). The VERIFIED floor passed, but "broadly point the same way" oversold it.
- The external review **mis-decomposed** the claim (assumed 3 claims; ClaimTrace extracted 2 —
  dropping the attributed speech-act, which is reasonable).
- The sharper-than-the-review weakness is **temporal/state reasoning** ("will" vs "has"), not a
  hidden lexical contradiction.

## Bottom line
Ship + demo on the current engine (76% golden, strong transparency). Treat the reasoning-engine
rewrite (V2-6) as a funded v2; the cheap, high-value items (V2-1/V2-2) are already done.
