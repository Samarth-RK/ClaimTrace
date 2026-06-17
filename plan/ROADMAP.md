# ClaimTrace — Build Roadmap (ordered, executable)

> **This is the one doc to follow.** It supersedes `plan/IMPROVEMENT_STRATEGY.md`,
> `plan/SUSTAINABLE_ACCURACY_ROADMAP.md` (deleted), and the per-session handoffs.
> **How to use it:** the steps below are in execution order — just say *"do Step N"* and I'll
> implement exactly that. Each step lists what to change, which files, the API cost, and how we
> verify. Last reconciled 2026-06-17 against the code, git `3b99665`, and `results_history.json`.
> PDF version: `docs/ClaimTrace_Build_Roadmap.pdf`.

---

## Where we are (starting point)

- **Verdict = Option 2** (LLM judge decides; thin deterministic VERIFIED floor). Shipped.
- **Measured baseline** (`groq-baseline-full`): **74.3% (26/35)** vs deterministic 48.6%, on Groq
  `llama-3.3-70b-versatile`, `SKIP_LLM_QUERY_GEN=true`. Report: `docs/verdict_option2_measurement.md`.
  - Per-type: FALSE 7/9 · VERIFIED 8/8 · MISLEADING_CONTEXT 5/5 · UNVERIFIABLE 5/6 ·
    **DISPUTED 1/7 ← the one weak category.**
- **Golden set** = 35 real-world misinformation claims (`tests/golden_set/claims.json`).
- **Iterate on Groq** (free, ~100k tok/day); **Gemini (20 req/day) is demo-only**. Few-shot
  examples cost tokens, not requests — they don't touch the daily cap.

## DONE — do not redo
Dissent retrieval query · judge DISPUTED-vs-MISLEADING prompt + tie-breakers + settled-science
guard · extraction "intervention claim" fix · local golden runner + `--filter` + checkpointing ·
golden set rebuilt to 35 claims · Groq provider wired · Option-2 baseline recorded.
*(DISPUTED fixes 1–3 are committed `3b99665`; they moved DISPUTED 1/7 → 2/7 — insufficient, see Step 2.)*

---

## EXECUTION ORDER

### Step 0 — Set up the cheap iteration loop (once) · Status: ✅ DONE (.env already set: LLM_PROVIDER=groq, SKIP_LLM_QUERY_GEN=true)
- **Do:** set `LLM_PROVIDER=groq` and `SKIP_LLM_QUERY_GEN=true` in `.env`; keep the Gemini key for the live demo only.
- **Files:** `.env`
- **API cost:** none.
- **Verify:** run any claim through `run_golden_local.py`, confirm it uses Groq.

### Step 1 — Transparency display: show what's already computed (ZERO LLM) · Status: ✅ DONE (2026-06-17)
- **Do:** surface in the sidebar — a support-vs-contradiction **tally** ("3 of 5 support, 1 contradicts, 1 neutral"); each source's **credibility + tier + recency** with **unknown-domain flagged**; **supporting/opposing** source lists grouped from the existing `role` labels. (Explanation text already renders via `ReasoningPanel`.)
- **Files:** `extension/sidebar/components/*` (e.g. `SourceList.tsx`, `ClaimCard.tsx`, `ReasoningPanel.tsx`)
- **API cost:** none — frontend only; data already computed.
- **Verify:** `cd extension && npm run test` (vitest), or load the extension and eyeball one claim.

### Step 2 — Fix DISPUTED: reserve a top-5 slot for an opposing source · Status: ✅ DONE in code (2026-06-17) — accuracy re-measure on Groq still pending (Step 8)
- **Do:** in ranking, guarantee one top-5 slot for a dissenting/contradicting source whenever one exists, so the judge sees both sides. (Dissent is already retrieved — it just gets out-ranked out of the top-5, which is why DISPUTED is stuck at 1–2/7. This is handoff Option 1.)
- **Files:** `app/agents/evidence_ranking.py`
- **API cost:** build = free; measure on Groq.
- **Verify:** `run_golden_local.py disputed-test --filter=disputed` → DISPUTED ≥4/7 with **no** FALSE/VERIFIED/MISLEADING regression. (Decide whether to also stack the "lean DISPUTED on contested topics" prompt nudge.)

### Step 3 — Fix the 600-char ranking truncation · Status: ✅ DONE in code (2026-06-17) — RANKING_CONTENT_CHARS=1800, CONTENT_WINDOW_CHARS=1800, MAX_SOURCES_RANKED=8; measure on Groq (Step 8)
- **Do:** send the full claim-relevant window (new env `RANKING_CONTENT_CHARS`, ~1500–2000) to the relevance/role LLM; keep `display_summary` at 500 for the UI. The `role` label is the #1 verdict input and is currently judged from a near-meta-description.
- **Files:** `app/agents/evidence_ranking.py` (~line 105)
- **API cost:** more tokens per ranking call — NOT more requests.
- **Verify:** `pytest tests/unit -q`; re-measure on Groq.

### Step 4 — Credibility-weight support / contradiction · Status: ✅ DONE in code (2026-06-17) — measure on Groq (Step 8)
- **Do:** weight each source's vote by its `composite_score` instead of counting roles equally (`support_count/n`), so CDC/Nature outweigh three weak unknown blogs.
- **Files:** `app/agents/verdict_synthesizer.py` (~line 211)
- **API cost:** free to build (deterministic).
- **Verify:** `pytest tests/unit -q` (may need a small threshold retune); re-measure on Groq.

### Step 5 — Decontextualize claims in extraction · Status: ✅ DONE in code (2026-06-17) — measure on Groq (Step 8)
- **Do:** instruct the extractor to emit **standalone** claims — resolve pronouns; pull entity/date from surrounding text into `text` — so queries actually retrieve. Keep the `verbatim_span` `str.find()` guard (only `text` becomes self-contained).
- **Files:** `app/agents/claim_extraction.py` (`_SYSTEM_PROMPT`)
- **API cost:** free to build (prompt only); measure on Groq.
- **Verify:** inspect generated queries/extractions; re-measure — fewer "good claim → UNVERIFIABLE".

### Step 6 — Upgrade the verdict explanation: structured & evidence-tied · Status: ✅ DONE in code (2026-06-17, cheap cut: templated `reasoning` + hard rule in the judge prompt; no models.py change) — measure on Groq (Step 8)
- **Do:** make the judge's existing call return a templated justification for every non-VERIFIED label — MISLEADING_CONTEXT: *what's supported / what's missing / why it changes interpretation*; DISPUTED: *side A / side B / point of disagreement* — plus the hard rule ("evidence from BOTH sides?" → DISPUTED, else MISLEADING). Derive supporting/opposing lists from the role labels (no model re-listing). Keep the settled-science guard + retry→UNVERIFIABLE fallback.
- **Files:** `app/agents/verdict_synthesizer.py` (`system_content`); optional `app/models.py` + `extension/sidebar/types.ts` if making `explanation`/evidence first-class fields (cheap first cut = enrich the existing `reasoning` string, no model change).
- **API cost:** uses the LLM but **0 extra requests** (same judge call).
- **Depends on:** Step 2 (the "both sides" rule needs opposing evidence present).
- **Verify:** inspect explanations on a few claims; re-measure DISPUTED/MISLEADING on Groq.

### Step 7 — News positioning: small iteration set + news few-shot · Status: ✅ DONE (2026-06-17) — `claims_news.json` (13 claims) + `--golden=` flag + news few-shot in extraction & judge
- **Do:** add `tests/golden_set/claims_news.json` (~12–15 current-events/contested claims, ~3 per verdict type, same schema as `claims.json`) + a `--golden=<path>` flag on the runner (it already parses args). Add news-flavored few-shot examples to extraction (`type` labels) and the judge (DISPUTED-vs-MISLEADING boundary), drawn from `plan/FIX_DISPUTED_VERDICTS.md` failure patterns.
- **Files:** `tests/golden_set/claims_news.json` (new) · `scripts/run_golden_local.py` · `claim_extraction.py` · `verdict_synthesizer.py`
- **API cost:** few-shot = free static text; measure on Groq.
- **Verify:** `run_golden_local.py news --golden=tests/golden_set/claims_news.json`.

### Step 8 — Measure & lock in (after every change above) · Status: ⏳ PARTIAL (disputed slice done)
- First Groq run caught a regression: Step 3's 1800-char window exceeded `RawSource.snippet`
  max_length=1000 → ranking `ValidationError` → 0 sources. FIXED (models.py snippet max_length→4000).
- **DISPUTED slice (Groq, 2026-06-17): 5/7 (71%)** — up from baseline **1/7** and 2/7 after the
  earlier dispute fixes; clears the ≥4/7 target. Option-2 5/7 vs deterministic-override 4/7.
  - ✓ min-wage, alcohol, keto, tax-cuts (opposing source reserved → judge DISPUTED), homework.
  - ✗ nuclear-safest, coffee-lowers-heart-risk — BOTH because retrieval returned **no
    contradicting source**, so Step 2 had nothing to promote → future retrieval/query lever.
- **NOT yet measured: FALSE/VERIFIED/MISLEADING regression** (gate: FALSE ≥7/9, VERIFIED 8/8).
  Needs more quota. Watch coffee→VERIFIED as a mild VERIFIED-precision flag.
- **Do:** re-run on Groq with a fresh label; compare per-type accuracy. Keep what moves the number; **revert anything that regresses FALSE or VERIFIED**.
- **Files:** `scripts/run_golden_local.py`
- **API cost:** Groq only — Gemini untouched.
- **Verify / targets:** DISPUTED ≥4/7, FALSE ≥7/9, VERIFIED 8/8, overall ≥85% on the full re-baseline.

### Step 9 — Deploy · Status: TODO
- **Do:** pick the quota/cost path (Groq grunt-routing vs Gemini billing — **still OPEN**). Deploy the backend to Render, set env vars (`GEMINI_API_KEY`/`SERPER_API_KEY`/`ALLOWED_EXTENSION_ORIGIN`/`LLM_PROVIDER`), confirm `/health` + `/ready`, wire UptimeRobot keep-alive. Build the extension pointed at the Render URL (`VITE_BACKEND_URL`), load unpacked. Put the measured accuracy number in `README.md` as the headline.
- **Files:** `render.yaml` / Render dashboard env · `extension/` build config · `README.md`
- **API cost:** Gemini (demo) or Groq.
- **Verify:** `curl <render-url>/health` + `/ready` green; highlight a live news claim → sidebar verdict end-to-end.

---

## Frozen — and why it costs no accuracy
- **No 7th agent.** Every accuracy gain above fits inside the existing 6 agents + verdict synthesis. The one "new agent" idea (per-source stance/NLI) folds into the Ranking call that already assigns roles — same benefit, no extra request.
- **No 6th verdict type.** The 5 (§9.3) are an enum driving the judge/rules/UI/tests; "partly true" is already MISLEADING_CONTEXT / DISPUTED. We improve their *quality* (Step 6).
- **No fine-tuning** yet — needs a large labelled dataset first.
- Both frozen items are changeable via a deliberate spec update; nothing on this list needs them.

## Reference (kept from the old strategy doc)
- **The four deterministic inputs that gate accuracy** (they feed BOTH the judge and the VERIFIED floor): `role` label (Ranking) · composite score (`domain_tiers` + relevance + `recency`) · `context_risk` (Context) · conflict severities (Intra/Cross). Rank work by how much it moves these.
- **Providers:** Gemini Flash beats Groq's free open models on strict JSON (demo); Groq is the iteration/throughput workhorse; Together is paid; OpenRouter `:free` is for experimentation. Per-stage routing (grunt→Groq, verdict→best) is a future cost lever, not an accuracy lever.
- **Failure-mode → step:** good claim→UNVERIFIABLE = Step 5 (+ domain expansion) · DISPUTED mislabeled = Step 2 · VERIFIED on weak evidence = Step 4 · role from truncated snippet = Step 3.

## History (kept, not to act on)
`plan/CHANGES_verdict_option2.md` (Option-2 diff + revert), `plan/FIX_DISPUTED_VERDICTS.md`
(root-cause analysis), `docs/verdict_option2_measurement.md` (data), `docs/SESSION_HANDOFF_*.md`.
