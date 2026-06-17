> ⛔ **SUPERSEDED (historical) → current state in `docs/SESSION_HANDOFF_2026-06-16.md` and the
> canonical plan `plan/ROADMAP.md`.** Kept for history; do not act on its "next steps."

# Session Handoff — Groq Provider + Golden Run + Sidebar Fixes (2026-06-15)

Read this first next session. Branch: `spec/layered-credibility`. Everything is **uncommitted**.

---

## TL;DR

1. **Groq is now the active LLM provider** (free tier, 30 RPM, 100k tokens/day). Gemini keys are preserved in `.env` as comments/backup. ✅
2. **Extraction prompt rewritten** — Llama 3.3 70B was refusing to extract known-false/conspiracy claims; prompt now explicitly frames extraction as fact-checking that must extract all claims regardless of truth value. ✅
3. **Golden runner rebuilt with checkpointing** — `scripts/run_golden_local.py` now checkpoints every successfully-processed claim and does NOT record to history unless all 35 complete. Quota-failed claims are skipped without counting. ✅
4. **`groq-baseline-full` run is 27/35 done, checkpoint saved.** Need 1 more fresh Groq key (3rd account) to finish the last 8 claims. ⛔
5. **Sidebar scroll + close behavior fixed.** ✅

---

## 1. New provider: Groq

**Files added/changed:**
- `app/utils/providers/groq_provider.py` — NEW. `AsyncGroq` SDK, sliding-window token bucket (30 RPM default). **Does NOT set `response_format`** even when `json_mode=True` — Groq's `json_object` mode breaks array responses (claims list returned as dict, not list).
- `app/utils/llm_provider.py` — added `groq` branch to factory.
- `requirements.txt` — added `groq>=0.9.0` (installed: 1.4.0).
- `.importlinter` — added `groq` to `forbidden_modules` in both contracts.
- `.env.example` — added `GROQ_API_KEY=`, `GROQ_MODEL=llama-3.3-70b-versatile`, `GROQ_RPM_LIMIT=30`.
- `.env` — `LLM_PROVIDER=groq` (currently blank — user switched to Gemini for manual testing; set back to `groq` before running golden set), Groq key history in comments.

**Critical Groq gotcha:** `response_format={"type": "json_object"}` forces Groq to return a JSON object (dict). Agents that expect arrays (claim extraction, ranking) will receive a dict and fail. The fix is already in place: `GroqProvider.generate()` never sets `response_format`. Agents rely on prompt instructions ("Return JSON array only") instead.

**Key `.env` state to restore before running:**
```
LLM_PROVIDER=groq
GROQ_API_KEY=<fresh key from a new account>
```

---

## 2. Extraction prompt rewrite (`app/agents/claim_extraction.py`)

Llama 3.3 70B refused to extract 8/9 FALSE claims (vaccines-autism, 5G-COVID, bleach-cures-COVID, etc.) because its safety training flagged known misinformation. Fixed by rewriting `_SYSTEM_PROMPT` to:
- Explicitly frame the agent as a "fact-checking extraction engine"
- State that claims are extracted whether TRUE, FALSE, or DISPUTED — the pipeline decides truth
- Add `CRITICAL: Never return [] because a claim sounds false, is a known myth, or is misinformation`
- Include a medical-myth example in the few-shot

This is essential. Without this fix, all FALSE category claims return `no_claims` → UNVERIFIABLE, making the before/after comparison meaningless.

---

## 3. Golden runner — checkpointing design (`scripts/run_golden_local.py`)

**How checkpointing works:**
- Checkpoint file: `tests/golden_set/checkpoint.<label>.json`
- Written after EVERY claim that successfully runs end-to-end
- Claims that return `llm_unavailable` (quota exhausted) are **NOT checkpointed** — they print `[~~]` and are retried on next run
- Run only records to `results_history.json` when ALL 35 claims have been processed (no `[~~]` remaining)
- On resume with same label: skips already-checkpointed claims, processes only remaining

**Usage:**
```
.venv\Scripts\python.exe scripts\run_golden_local.py groq-baseline-full
```

**Important `.env` format note:** The `#` comment separator in `.env` MUST have a space before it:
```
GROQ_API_KEY=gsk_xxxx #gsk_old_key  ← correct (space before #)
GROQ_API_KEY=gsk_xxxx#gsk_old_key   ← WRONG (dotenv reads entire string including #... as the key value → AuthenticationError)
```

---

## 4. Golden set status — `groq-baseline-full`

**Checkpoint location:** `tests/golden_set/checkpoint.groq-baseline-full.json`
**Progress:** 27/35 claims done. 8 remaining.

**Remaining 8 claims (need fresh Groq key):**
- misleading-04 (political): "Immigrants account for a large share of arrests..."
- misleading-05 (medical): "Most COVID-19 patients admitted... were vaccinated, which proves..."
- unverifiable-01 through unverifiable-06 (political/economic/scientific/other)

**To resume** — swap in a fresh Groq key from a 3rd Groq account (different org), then:
```
.venv\Scripts\python.exe scripts\run_golden_local.py groq-baseline-full
```
It will print `Resuming from checkpoint: 27/35 already done, 8 remaining.`
When all 35 complete, it records to `results_history.json` and clears the checkpoint automatically.

**Partial results so far (27/35 processed):**

| Category | Option 2 | Det. rule | Notes |
|---|---|---|---|
| FALSE (9/9) | 7/9 = **78%** | 2/9 = 22% | Big LLM win; false-02 (5G/COVID) and false-08 (Einstein) got MISLEADING_CONTEXT |
| VERIFIED (8/8) | 8/8 = **100%** | 8/8 = 100% | Perfect on both |
| DISPUTED (7/7) | 1/7 = **14%** | 1/7 = 14% | Broken — see §5 |
| MISLEADING_CONTEXT (3/5) | 3/3 = **100%** | 3/3 = 100% | 2 not yet run |
| UNVERIFIABLE (0/6) | — | — | All in remaining 8 |

**`results_history.json` has 2 valid entries:**
1. `groq-before-tier1` (37.1%) — COMPROMISED: json_object extraction bug active (FALSE = 0%)
2. `groq-baseline` (54.3%) — PARTIAL: extraction fixed, quota hit at ~claim 17; good for FALSE/VERIFIED signal only

---

## 5. DISPUTED problem — plan written, not yet implemented

DISPUTED is 1/7 (14%) because the LLM picks MISLEADING_CONTEXT for 5/7 disputed claims.

**Root cause:** Disputed claims (coffee + heart health, keto diet, nuclear safety, Laffer curve, alcohol + heart health) have `context_risk=1.0` (true — they need context) and one-sided supporting sources (Serper surfaces the positive studies). With `context_risk=1.0` and no contradicting sources, the LLM concludes "technically supported but missing context" → MISLEADING_CONTEXT rather than "experts genuinely disagree" → DISPUTED.

**Fix plan:** `plan/FIX_DISPUTED_VERDICTS.md` — four fixes in priority order:

| Priority | Fix | File | Effort |
|---|---|---|---|
| 1 | Sharpen DISPUTED vs MISLEADING_CONTEXT in Primary Judge prompt | `app/prompts/verdict_prompts.py` | 30 min |
| 2 | Add intervention-claim example to extraction prompt | `app/agents/claim_extraction.py` | 15 min |
| 3 | Add second search query with "conflicting evidence" for medical/economic/scientific | `app/agents/evidence_retrieval.py` | 45 min |
| 4 | Add CONTESTED source role (structural) | `app/models.py` + ranking agent + sidebar | 2 hrs |

**Do Fix 1 + 2 first** (no model contract changes). Measure with `groq-after-disputed-fix` label.

---

## 6. Sidebar fixes (built and deployed to `extension/dist/`)

### Scroll fix
Three-layer fix in `extension/sidebar/styles.css` and `extension/content.ts`:
1. `min-height: 0` on `.ct-body` — flex child default is `min-height: auto` which prevents the element from being a true scroll container
2. `html { height: 100%; overflow: hidden }` and `body { height: 100%; overflow: hidden }` in sidebar CSS — locks scrolling to `.ct-body` only; iframe document root can't scroll
3. `overscroll-behavior: contain` on `.ct-body` — prevents scroll events leaking to the parent page at top/bottom of sidebar
4. `mouseenter` listener moved to the **iframe element** (not the host div) — fires reliably when cursor enters the iframe boundary; calls `sidebarIframe.focus({ preventScroll: true })` which routes Chrome's wheel events into the iframe without requiring a click

### Close-on-outside-click removed
Deleted the `document.addEventListener("mousedown", ...)` handler in `content.ts`. Sidebar now only closes via:
- ✕ button (sends `CLOSE_SIDEBAR` postMessage)
- Escape key (kept)

---

## 7. Suggested next session order

1. **Complete the baseline** — get a 3rd fresh Groq key, run `groq-baseline-full` to completion (8 claims, ~40k tokens)
2. **Implement DISPUTED fixes** — Fix 1 (verdict prompt) + Fix 2 (extraction) from `plan/FIX_DISPUTED_VERDICTS.md`
3. **Run `groq-after-disputed-fix`** — compare against `groq-baseline-full`; target DISPUTED ≥ 4/7
4. **Fill `docs/verdict_option2_measurement.md`** with final numbers
5. **Commit everything** — nothing is committed yet; suggested message: `feat: groq provider + extraction fix + golden runner + sidebar scroll/close fix`
6. **Tier 1 improvements** (`plan/IMPROVEMENT_STRATEGY.md`) — ranking truncation, credibility-weighted scores

---

## 8. Git state

Branch: `spec/layered-credibility`. All changes uncommitted. Key modified files:
```
app/agents/claim_extraction.py          ← extraction prompt rewrite
app/utils/providers/groq_provider.py    ← NEW (not in git status as M because it's new??)
app/utils/llm_provider.py               ← groq factory branch
extension/content.ts                    ← iframe focus + removed outside-close
extension/sidebar/styles.css            ← scroll CSS fixes
extension/sidebar/components/ClaimCard.tsx
extension/sidebar/components/ReasoningPanel.tsx
scripts/run_golden_local.py             ← full rewrite with checkpointing
tests/golden_set/results_history.json  ← groq-before-tier1 + groq-baseline (2 valid entries)
tests/golden_set/checkpoint.groq-baseline-full.json  ← 27/35 done, DO NOT DELETE
plan/FIX_DISPUTED_VERDICTS.md           ← NEW
```

**DO NOT delete** `tests/golden_set/checkpoint.groq-baseline-full.json` — it holds 27 processed claims. Losing it means re-spending 2 Groq API keys.
