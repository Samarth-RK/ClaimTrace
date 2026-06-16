# ClaimTrace — Accuracy & Cost Strategy

> **Status:** active master plan. Supersedes and replaces the deleted `accuracy_improvement.md`,
> `credibility_rating_plan.md`, and `retrieval_strategy.md` (those were stale — they described
> behaviour the code no longer has). Written from the **actual current codebase** (June 2026).

---

## 0. TL;DR — read this first

You were frustrated that iteration wasn't improving verdicts. The original root cause, in one sentence:

> **The LLM verdict was thrown away — the verdict was decided entirely by deterministic code,
> so changing or upgrading the LLM barely moved accuracy — and there was no measurement loop
> telling you whether any change helped.**

**Update (2026-06-14):** the first half is now fixed — see **§6**: the verdict architecture
was switched to **Option 2** (the LLM judge decides; a thin deterministic floor only vetoes a
VERIFIED that lacks credible support). The second half (measurement) is **built but
quota-blocked**: the local runner exists, but the Gemini free tier (20 requests/day) can't
complete a 16-claim run — getting the empirical before/after needs billing or a higher-quota key.

Two consequences still hold:

1. **Perfect the free, deterministic + retrieval layers too.** Even with Option 2, the four
   inputs (roles, composite scores, context_risk, conflict severities) feed BOTH the LLM judge
   and the floor — a mislabeled role still corrupts the evidence the judge reads. So §4 is still
   high-value, not superseded by §6.
2. **Measure every change against the golden set.** No change counts unless the golden set moves
   (once quota allows the run).

Order from here: **enable quota → §6 measure before/after → §4 Tier 1 (free, high-impact) →
re-measure → §5 Tier 2 → §7 consider paying for a stronger model.**

---

## 1. Is the ChatGPT advice (Groq / Together / OpenRouter) right?

**Verdict: about 60% right.** The provider facts are mostly accurate, but the framing is wrong
for *your* problem.

| Provider | Real? | Free? | Good for | Watch out |
|---|---|---|---|---|
| **Groq** | Yes | Yes (generous RPM, daily token cap) | High-volume grunt stages: extraction, query-gen, ranking. Very fast. | Its free open models (Llama 3.3 70B, Qwen, DeepSeek, GPT-OSS) are **weaker than Gemini Flash** at strict JSON + nuanced fact-checking. Don't put the verdict on it blindly. |
| **Together AI** | Yes | **No** (one-time credit, then pay-as-you-go) | Cheap scaling once you're paying. | Not a $0 option. Skip while the goal is free. |
| **OpenRouter** | Yes | Partly (`:free` model variants, rate-limited & rotating) | **Experimentation** — one API, swap Gemini/Claude/DeepSeek with zero code change. | Free variants throttle and change. Great for A/B tests, not for stable production. |

**The flaw in the advice:** it assumes your problem is *throughput/quota* ("you're spending too
much quota on noisy early stages"). That's a real but secondary issue. Your *accuracy* problem is
architectural (see §2). **Routing stages to Groq saves quota; it will not fix wrong verdicts.**

So: the routing idea is a valid *cost* optimisation to keep in your back pocket (see §7), but it
is not the thing that makes verdicts better.

---

## 2. Where verdict accuracy actually comes from (the architecture truth)

> **Status:** the override described in this section has been **removed** (see §6 — Option 2).
> The trace below documents the *pre-change* behaviour and *why* the four deterministic inputs
> still matter: under Option 2 they feed both the LLM judge and the safety floor, so fixing them
> (§4) is still high-value.

Trace through `app/agents/verdict_synthesizer.py` as it ran **before** the Option-2 change:

1. **Step 1 — deterministic metrics** (`:187-213`): computes `support_score`,
   `contradiction_score`, `context_risk`, `avg_credibility`, `agreement_factor`, `confidence`.
2. **Step 2 — deterministic rules** (`_apply_verdict_rules`, `:45-107`): picks a verdict purely
   from those metrics.
3. **Step 3 — LLM Primary Judge** (`:254-346`): asks the model for a verdict + confidence + reasoning.
4. **Step 4 — override** (`:348-360`):
   ```python
   if error_flag:
       final_verdict = Verdict.UNVERIFIABLE
   else:
       final_verdict = deterministic_verdict      # ← the LLM verdict is NOT used
       if llm_verdict != deterministic_verdict:
           logger.warning("LLM verdict ... overridden by deterministic rule ...")
   ```
5. **Return** (`:489`): `confidence=confidence` — the **deterministic** confidence from Step 1.
   The LLM's confidence (parsed at `:332`) is discarded too.

**So the LLM judge contributes only the human-readable `reasoning` text** (and the optional
arbiter note). It does not change the verdict or the score.

### What *does* decide the verdict — the four deterministic inputs

| Input | Produced by | Today's weakness |
|---|---|---|
| **`role` (SUPPORTING / CONTRADICTING / NEUTRAL)** | `evidence_ranking.py` LLM call | LLM only sees `snippet[:600]` (§4.1); no explicit entailment framing (§5.8) |
| **composite score** = cred·0.5 + rel·0.3 + rec·0.2 | `domain_tiers.py` + LLM relevance + `recency.py` | unknown domains pinned at 4.5; relevance from truncated snippet |
| **`context_risk`** (0/1) | `context_analysis.py` LLM call | binary, no calibration |
| **conflict severities** | `intra_claim_conflict.py` / `cross_reference.py` | LLM-only, credibility-reweighted only for cross |

**Rule for prioritising work:** rank every proposed improvement by *how much it moves these four
inputs*, not by how powerful the model is. That is the lens for everything below.

### Stale-doc drifts this analysis already caught (and fixes)
- Old retrieval doc said "ranking sends `snippet[:3000]`." Code sends **`snippet[:600]`**
  (`evidence_ranking.py:105`) — the page-fetch + keyword-window work (up to
  `CONTENT_WINDOW_CHARS`=2000) is **truncated by ~70% before the relevance LLM sees it**. See §4.1.
- Old credibility doc said unknown-domain default = 4.0. Code returns **4.5**
  (`domain_tiers.py:423`).

---

## 3. Tier 0 — Build the measurement loop (DO FIRST, blocks everything)

This is the direct cure for "iterations that don't improve": you currently have no fast,
diagnosable accuracy signal.

What exists today:
- `scripts/run_golden.py` — runs the pipeline over `tests/golden_set/claims.json`, but **requires
  a deployed `GOLDEN_BASE_URL`** (Render staging). Too slow and indirect to iterate against.
- `tests/golden_set/claims.json` — only **16 claims**. `results_history.json` is empty (no baseline).
- `scripts/diag_run.py` — single-run diagnostic (use for drill-downs).

Do this:
1. **Local golden runner.** Add a variant of `run_golden.py` that calls `run_pipeline()`
   in-process (or hits `localhost:8000`) so a full pass takes seconds, not a Render round-trip.
2. **Per-claim diff output.** For each claim print: expected vs got verdict, the four metrics, and
   the top-5 sources with `(domain, role, credibility, relevance, composite)`. Without this you
   are debugging blind.
3. **Expand the golden set** from 16 → **50–80 claims** spanning every verdict type and claim
   type, and explicitly include the failure modes you keep seeing (good-claim-→-UNVERIFIABLE,
   DISPUTED-when-clear, etc.).
4. **Record a baseline** into `results_history.json`. From now on, *every* change in §4–§7 is
   judged by whether it moves this number. The gates already encoded: ≥85% overall, ≥70%
   per-verdict, ≤3% regression.

> Until §3 is done, do not start §4. You will not be able to tell whether anything helped — which
> is the exact trap you're in now.

---

## 4. Tier 1 — Free, highest-impact. Do these now.

### 4.1 Fix the 600-char ranking truncation  ·  Impact: Very High · Effort: ~5 lines · Cost: $0
`evidence_ranking.py:104-105`:
```python
display_summary = source.snippet[:500]
llm_content     = source.snippet[:600]   # ← the relevance LLM only sees this
```
You fetch full pages and extract a claim-relevant window up to 2000 chars — then throw 70% of it
away here. The `role` label (your #1 verdict input) is decided from a near-meta-description.

**Fix:** send the full window; make it env-configurable, e.g. `RANKING_CONTENT_CHARS` (default
~1500–2000; keep it smaller on Flash-Lite). Keep `display_summary` at 500 for the UI.
**Trade-off:** more tokens per ranking call. Tune `MAX_SOURCES_RANKED` so the prompt stays inside
the free token budget. This is the single highest-ROI line-change in the codebase.

### 4.2 Few-shot the extraction prompt for claim `type`  ·  Impact: High · Effort: prompt only · Cost: $0
A mis-typed claim (e.g. a medical claim typed `OTHER`) silently gets the wrong recency table
(`recency.py:44-76`) and the wrong composite weights — corrupting the verdict downstream, invisibly.

**Fix:** add 2–3 worked examples to `claim_extraction.py:_SYSTEM_PROMPT` showing correct
`type` labels for borderline cases. This is the **in-context-learning / ClaimBuster check-worthiness**
pattern — models follow examples far more reliably than abstract category lists.

### 4.3 Claim decontextualization in extraction  ·  Impact: High · Effort: prompt only · Cost: $0
**This is the most likely cause of "good claims come back UNVERIFIABLE."** A query built from
*"It rose 40% last year"* retrieves nothing useful; *"US inflation rose ~8% in 2022"* does.

**Fix:** instruct the extractor to emit **standalone** claims — resolve pronouns and pull the
subject/entity/time from the surrounding highlighted text into the claim `text` itself. This is the
proven **FactScore / SAFE / RARR / VeriScore "decontextualization"** step from the fact-checking
literature. No new agent (spec is fixed at 6 agents) — it's a prompt change in
`claim_extraction.py`. Keep the `verbatim_span` guard (`:189-206`) intact — only the `text` field
becomes self-contained; the span still anchors to the source.

### 4.4 Credibility-weight support / contradiction  ·  Impact: High · Effort: ~10 lines · Cost: $0
`verdict_synthesizer.py:190-194` counts roles equally:
```python
support_score = support_count / n          # a 9.5 source and a 4.5 source vote the same
```
**Fix:** weight each source's vote by its `composite_score` (standard evidence aggregation):
```python
support_score = sum(s.composite for s in top5 if s.role==SUPPORTING) / sum(s.composite for s in top5)
```
A claim backed by three weak unknown sources should not clear the same bar as one backed by CDC +
Nature. Deterministic, directly moves a core verdict input. Re-baseline against §3 — thresholds in
`_apply_verdict_rules` may need a small retune once the score distribution shifts.

### 4.5 Confidence calibration  ·  Impact: Medium · Effort: ~5 lines · Cost: $0
`verdict_synthesizer.py:201` can report 0.6 confidence off a single unknown-domain source. Multiply
the deterministic confidence by:
- `min(1.0, source_count / 3.0)` — fewer sources → lower confidence
- `0.8` when any top-5 source has `domain_unknown=True`
- cap at `0.75` when `intra_conflict_severity > 0.2`

### 4.6 Few-shot the verdict + ranking prompts  ·  Impact: Medium · Effort: prompt only · Cost: $0
Add worked examples (a VERIFIED, a FALSE, a DISPUTED, a MISLEADING_CONTEXT; one SUPPORTING + one
CONTRADICTING role example). Because the verdict label is overridden (§2), the *real* payoff here is
a sharper **`role`** call in ranking and cleaner reasoning text — still worth it, but lower priority
than 4.1–4.5.

---

## 5. Tier 2 — Free, medium effort. Do after re-baselining Tier 1.

### 5.7 Better retrieval queries + Brave as an additive source  ·  Impact: High · Cost: $0
- Generate **entity- and temporal-aware** queries (pull named entities and dates from the
  decontextualized claim; add `after:YYYY` for ECONOMIC/POLITICAL). The §4.3 work makes this easy.
- Today Brave only fires when **all** Serper queries fail (`evidence_retrieval.py:184`). Run Brave
  **additively** for source diversity and cross-checking (different index than Serper). This is the
  **SAFE multi-query** pattern. **Trade-off:** more search calls — both free tiers have headroom
  (Serper 2.5k, Brave 2k/month), but watch the per-claim latency budget.

### 5.8 Explicit NLI framing for stance  ·  Impact: High · Cost: $0
Reframe the ranking/role step as the canonical **FEVER pipeline** (retrieve → select passage →
**NLI** → aggregate): ask the model, per source, to judge **SUPPORTS / REFUTES / NOT-ENOUGH-INFO**
against the *actual passage* (now full-length thanks to §4.1) and return a one-line rationale.
This makes the role label — your #1 verdict input — a deliberate entailment judgment instead of a
vibe.
**Constraint:** keep it **LLM-as-NLI**. A dedicated local NLI model (DeBERTa-MNLI etc.) will **not**
fit Render free tier's **512 MB RAM**, so local-model NLI is off the table unless you upgrade hosting.

### 5.9 BM25 passage selection  ·  Impact: Medium · Cost: $0
Replace the keyword-overlap count in `_extract_relevant_window` (`evidence_retrieval.py:281-335`)
with **BM25** (`rank_bm25`, pure Python, no API, fits Render). Picks a genuinely more relevant
passage to hand to ranking. Proven IR upgrade; modest but real.

### 5.10 Domain-coverage expansion  ·  Impact: Medium · Cost: $0 (or free API)
The curated table (`domain_tiers.py`) is ~260 domains; everything else falls to the TLD heuristic or
the **4.5 unknown default** — which is below the VERIFIED bar (6.0), so unknown-domain-heavy claims
*cannot* be VERIFIED and tend to UNVERIFIABLE.
- **Cheapest:** run the §3 local golden, collect every `domain_unknown=True` hit, hand-score the
  recurring ones, add to `_WPRSP_EXTRA`. Stays deterministic and $0.
- **Optional:** **OpenPageRank** (free key) as a runtime authority signal for *unknown domains only*,
  cached per session. **Trade-off:** adds a network call and breaks the pure-deterministic credibility
  property — only adopt if unknown domains remain the top UNVERIFIABLE cause after the cheap expansion.

---

## 6. Verdict architecture — DECIDED & IMPLEMENTED: Option 2

**Decision (2026-06-14): the LLM Primary Judge now decides the verdict (Option 2).** The
deterministic rule was demoted from "override" to three narrow roles:

1. **VERIFIED safety floor** — the only deterministic veto: a VERIFIED verdict is downgraded to
   UNVERIFIABLE when `source_count < 2` OR `avg_credibility < 6.0`.
2. **LLM-failure fallback** — on parse/validation/unavailable failure → UNVERIFIABLE + `error_flag`
   (preserves the §10 matrix + the FR-35 retry UX; we deliberately do NOT resurrect a deterministic
   verdict that would contradict the error flag).
3. **Advisory audit comparison** — logged when LLM and rule disagree.

Confidence is now the **calibrated LLM confidence**:
`llm_conf × min(1, source_count/3) × (0.8 if any domain_unknown)`, capped 0.75 when
`intra_conflict_severity > 0.2`; deterministic confidence is the fallback on LLM failure.

**Why Option 2 over the "tie-break" hybrid (Option 1):** the worst verdicts are *confidently wrong*
(clean-looking metrics off mislabeled `role` labels), so a band-triggered tie-break would never fire
where the errors live. The judge already reads the 500-char summaries (`verdict_synthesizer.py:255`),
so on every claim it can catch a mislabeled role the rule trusts blindly. Live proof: the boiling-point
claim — LLM said VERIFIED, the deterministic rule overrode it to a wrong MISLEADING_CONTEXT.

**Implemented in** `app/agents/verdict_synthesizer.py`; spec FR-28/§9.3/§9.4 + CLAUDE.md updated;
full revert guide in `plan/CHANGES_verdict_option2.md`.

**Empirical before/after — PENDING (quota-blocked):** the Gemini free tier is **20 requests/day**
and one golden claim costs ~6–15 requests, so the 16-claim before/after run needs **billing enabled**
(or a higher-quota key). The runner reconstructs both numbers in a single pass:
`scripts/run_golden_local.py option2`. Cost note also means the **product** can't serve real free-tier
usage (one selection ≈ up to 6 claims ≈ ~90 requests) — a strong argument for billing regardless.

---

## 7. Provider & cost strategy

**Recommendation: keep one provider for the whole pipeline now; document per-stage routing as a
future option.**

- **Default stays Gemini Flash.** It's free and beats Groq's free open models on strict JSON.
- **Add Groq as a lightweight swap** when you want throughput: one new
  `app/utils/providers/groq_provider.py` (implement the `LLMProvider` protocol, OpenAI-compatible
  API, its own RPM bucket), one `elif` in `llm_provider.py`, config + `.env.example` entries.
  ~60–80 lines. The import-linter abstraction already supports this cleanly — agents don't change.
- **Use OpenRouter for experimentation** (`:free` variants) to A/B models with zero code change.
- **Key correction to the ChatGPT plan:** because the verdict is overridden (§2), the verdict step is
  the **lowest-ROI** place to spend money or a premium model. Don't start there.

### Per-stage routing — the future option (sketch)
If throughput becomes the real blocker, route per role: grunt stages (extraction, query-gen,
ranking) → highest-RPM free provider (Groq); verdict/arbiter → best available model. Requires
refactoring `get_llm_provider()` into a **per-role registry** and giving each role a **fallback
chain** (if Groq is rate-limited for extraction, fall back to Gemini). The fallback chain is the
real answer to your worry that "whichever stage hits its limit bottlenecks the rest" — with
independent quotas + fallback, an exhausted provider *degrades* instead of *failing the request*.
Deferred because it doesn't improve accuracy and adds debugging surface.

### Free throughput levers (no new provider needed)
- `SKIP_LLM_QUERY_GEN=true` (already exists) — drops one LLM call per claim.
- **Per-request URL-fetch cache** — multi-claim runs currently re-fetch the same URL once per claim
  (`_augment_sources`); a per-request cache roughly halves page-fetch traffic. Easy, low-risk.
- Response caching (already in `app/cache.py`).

---

## 8. What NOT to do (and why)
- **No fine-tuning** — needs 1,000+ labeled verdict examples first. No data = no benefit.
- **No 7th agent** — the spec is fixed at 6; extra agents add latency + failure points.
- **No local ML models** (NLI / embeddings) on Render free tier — 512 MB RAM won't hold them.
- **Don't blindly raise credibility thresholds** — it just pushes everything to UNVERIFIABLE without
  improving real accuracy.
- **Don't pay for a model before §3's baseline proves the architecture is the ceiling** — given §2,
  it almost certainly isn't yet.

---

## 9. Sequenced roadmap

```
Step 1  §3  Measurement loop (local runner + per-claim diff + 50–80 claims + baseline)
Step 2  §4.1 Fix 600-char truncation        ← biggest single line-change
Step 3  §4.2 §4.3  Extraction: few-shot types + decontextualization
Step 4  §4.4 §4.5  Credibility-weighted scores + confidence calibration
        → RE-BASELINE against §3. This is where you should first see real movement.
Step 5  §4.6 §5.7 §5.8  Few-shot verdict/ranking, additive Brave, NLI framing
Step 6  §5.9 §5.10  BM25 passages, domain expansion
Step 7  §6   Verdict judge's role — DONE (Option 2 implemented; empirical before/after pending quota)
Step 8  §7   Only now: consider Groq swap (throughput) / a paid model (accuracy ceiling),
             re-running the golden gate at each switch.
```

---

## 10. Failure mode → fix

| Symptom | Likely root cause | Fix |
|---|---|---|
| Good claim → UNVERIFIABLE | non-standalone claim → bad queries; unknown-domain 4.5 cap | §4.3 decontextualization, §5.7 queries, §5.10 domains |
| DISPUTED when actually clear | irrelevant/over-counted contradicting source | §4.1 full window, §4.4 weighting, §5.8 NLI |
| Over-confident score | confidence ignores source count / unknown domains | §4.5 calibration |
| VERIFIED on weak evidence | equal role counting | §4.4 credibility weighting |
| Scientific/medical poorly sourced | no academic targeting | §5.7 query targeting (+ Semantic Scholar later) |
| Wrong recency/composite weights | claim mis-typed | §4.2 few-shot typing |
| Verdict "feels" model-limited | was: LLM verdict overridden — now fixed (Option 2) | §6 (done); still fix the four inputs that feed the judge + floor (§4) |

---

*Cross-checked against current code: `verdict_synthesizer.py`, `evidence_ranking.py`,
`evidence_retrieval.py`, `domain_tiers.py`, `recency.py`, `claim_extraction.py`,
`orchestrator.py`, `scripts/run_golden.py`.*
