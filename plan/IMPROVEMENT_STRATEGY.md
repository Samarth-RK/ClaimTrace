# ClaimTrace — Accuracy & Cost Strategy  ·  SUPERSEDED

> ⛔ **SUPERSEDED (2026-06-17) → follow [`plan/ROADMAP.md`](./ROADMAP.md).**
> This file's "what to do next" lists, the Tier 0 measurement section, and its §6 verdict
> discussion are now out of date (the measurement loop is built, the baseline is recorded at
> 74.3%, Option 2 shipped, the golden set is 35 real-world claims, and several Tier-1 items
> are done). The two sections below are retained because they are **still accurate and useful
> as reference** — the rest has moved to `ROADMAP.md`.

---

## Reference A — Where verdict accuracy actually comes from (the four deterministic inputs)

Under Option 2 the LLM judge selects the verdict, but four **deterministic** inputs feed BOTH the
judge and the VERIFIED safety floor — so their quality still gates accuracy. Rank any proposed
improvement by *how much it moves these four*, not by how powerful the model is:

| Input | Produced by | Weakness to fix |
|---|---|---|
| **`role`** (SUPPORTING / CONTRADICTING / NEUTRAL) | `evidence_ranking.py` LLM call | LLM sees only `snippet[:600]`; no explicit entailment framing |
| **composite score** = cred·0.5 + rel·0.3 + rec·0.2 | `domain_tiers.py` + LLM relevance + `recency.py` | unknown domains pinned at **4.5**; relevance from truncated snippet |
| **`context_risk`** (0/1) | `context_analysis.py` LLM call | binary, no calibration; over-fires on nuanced claims |
| **conflict severities** | `intra_claim_conflict.py` / `cross_reference.py` | depends on dissent being present in the top-5 (it usually isn't — the DISPUTED root cause) |

## Reference B — Failure-mode → fix

| Symptom | Likely root cause | Fix (see ROADMAP.md) |
|---|---|---|
| Good claim → UNVERIFIABLE | non-standalone claim → bad queries; unknown-domain 4.5 cap | decontextualization; domain expansion |
| DISPUTED mislabeled | dissent source out-ranked from top-5 | §4.2 reserve an opposing-source slot (handoff Option 1) |
| VERIFIED on weak evidence | equal role counting (`support_count/n`) | credibility-weighted scoring |
| Wrong recency/composite weights | claim mis-typed | few-shot the extraction `type` labels |

---

*All forward-looking planning now lives in `plan/ROADMAP.md`. Provider comparison (Gemini vs Groq
vs Together vs OpenRouter) and the per-stage-routing future option also moved there.*
