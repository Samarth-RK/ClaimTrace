# Session Handoff — 2026-06-17 (Roadmap reconciliation + Steps 1–7 + DISPUTED measured)

Branch: `wip/disputed-fixes-groq-2026-06-16`. Read this first next session.
**Canonical plan = [`plan/ROADMAP.md`](../plan/ROADMAP.md)** (single source of truth; this handoff is the session log).

---

## TL;DR
- Implemented accuracy roadmap **Steps 0–7** (transparency UI, DISPUTED ranking fix, 600-char
  fix, credibility-weighted scoring, decontextualization, structured verdict explanation, news
  iteration set + few-shot). All offline-verified (unit/lint/mypy green).
- **Step 8 measured the DISPUTED slice on Groq: 5/7 (71%)** — up from baseline **1/7**. Cleared
  the ≥4/7 target. A snippet `max_length` regression was caught mid-measurement and fixed.
- **⚠️ EVERYTHING IS UNCOMMITTED** (see below). Last commit is the CI fix `4579e11`.
- **Next task (user-requested, deferred to next time):** rewrite the generic golden-set claims
  into specific, realistic "article-style" sentences. Scope decided below.

---

## ⚠️ #1 ACTION: COMMIT — nothing this session is committed
22 modified + 8 untracked files. Recommended first move next session: **commit in logical groups**
(or one batch) so this work isn't lost. Suggested groups:

1. **Doc reconciliation** (canonical roadmap + de-stale): `plan/ROADMAP.md` (new),
   `plan/IMPROVEMENT_STRATEGY.md`, `plan/FIX_DISPUTED_VERDICTS.md`, `plan/CHANGES_verdict_option2.md`,
   `docs/SESSION_HANDOFF_2026-06-14/15/16.md`, `docs/CODEMAP.md`, `CLAUDE.md`, `codebase.md`,
   `app/utils/domain_tiers.py` (4.0→4.5 comment), this handoff. (`plan/SUSTAINABLE_ACCURACY_ROADMAP.md`
   was created then deleted — absorbed into ROADMAP.md.)
2. **Accuracy Steps 1–7** (the feature work): `app/agents/evidence_ranking.py`,
   `app/agents/verdict_synthesizer.py`, `app/agents/claim_extraction.py`, `app/models.py`,
   `app/utils/timeouts.py`, `extension/sidebar/components/{ClaimCard,SourceList}.tsx`,
   `extension/sidebar/lib/sourceDisplay.ts` (new), `extension/sidebar/styles.css`,
   `extension/sidebar/components/__tests__/components.test.tsx`, `tests/unit/test_ranking.py`,
   `tests/unit/test_verdict_synthesizer.py`, `tests/golden_set/claims_news.json` (new),
   `scripts/run_golden_local.py`.
3. **Optional / artifacts** (probably don't commit, or .gitignore): `docs/*.pdf`,
   `scripts/gen_*_pdf.py`, `Documents/ChatGPT Image*.png`.

All gates pass: `pytest tests/unit` (110) + integration (21) + contract (11) + ruff + format +
mypy + lint-imports. Re-run before committing to be safe.

---

## What was done this session (the arc)
1. **CI fix** (committed `4579e11`): ruff-format + groq_provider mypy cast.
2. **Doc reconciliation** — collapsed overlapping plan docs into one canonical `plan/ROADMAP.md`;
   marked the rest SUPERSEDED; fixed stale claims (16→35 golden, "measurement pending"→74.3% done,
   unknown-domain 4.0→**4.5**). ROADMAP is now an ordered, executable step list ("do Step N").
3. **Steps 0–7 implemented** (details + statuses in ROADMAP.md). Each verified after implementation.
4. **Step 8 (partial)** — see results below. Caught + fixed the snippet regression.

## Accuracy state (measured on Groq `llama-3.3-70b-versatile`, `SKIP_LLM_QUERY_GEN=true`)
- **DISPUTED slice: 5/7 (71%)** — ✓ min-wage, alcohol, keto, tax-cuts, homework; ✗ nuclear, coffee.
- Both misses = **retrieval returned no contradicting source**, so the Step-2 opposing-slot
  reservation had nothing to promote → that's the next lever (retrieval), not Steps 2–6.
- Prior baseline `groq-baseline-full` = 74.3% overall / DISPUTED 1/7 (in `results_history.json`).
- **NOT measured: FALSE / VERIFIED / MISLEADING regression** — the gate (FALSE ≥7/9, VERIFIED 8/8)
  is unconfirmed. `coffee→VERIFIED` is a mild VERIFIED-precision flag to watch.

## The snippet regression (fixed, but note the lesson)
Step 3 bumped `CONTENT_WINDOW_CHARS` to 1800, but `RawSource.snippet` had `max_length=1000` →
`RankedSource` build threw `ValidationError` → ranking returned `[]` → first run was 0/7. Unit
tests missed it (they use short snippets). **Fixed:** `app/models.py` snippet `max_length`→4000.
Lesson: when changing content-size knobs, check the model field constraints.

---

## Immediate next task (user-requested, deferred): make golden claims realistic
User dislikes the generic/textbook claims; wants **specific, article-style sentences a real user
would actually highlight** (named entities, numbers, dates, attribution, natural framing).
**Agreed scope = Option 1:** rewrite just the ~12 *generic* claims in `claims.json` to article-style,
**keeping the expected verdict + id stable** and avoiding rotting specifics (use settled stats/dates).
The ~12 generic ones: false-05/06/08/09, false-07, verified-01/02/07/08, unverifiable-03/04/05.
Before/after examples are in the chat log (e.g. "Humans only use 10% of their brains" → "Self-help
courses often claim we only tap into about 10% of our brain's capacity"). DISPUTED/MISLEADING are
already on-niche — leave them. (Options 2/3 = rewrite all 35 / merge news set — not chosen.)

## Other pending work (see ROADMAP.md for full detail)
- **FALSE + VERIFIED regression slices** on Groq (confirm no backslide before locking Steps 2–6).
- **More techniques, prioritized by the measurement (retrieval is now the ceiling):**
  1. Stronger **adversarial/dissent retrieval** (free; directly targets the 2 DISPUTED misses).
  2. **CONTESTED source role** (deferred FIX_DISPUTED Fix 4; bigger — models.py + ranking + UI).
  3. **Domain-coverage expansion** (e.g. `cbpp.org` scored UNKNOWN 4.5 — add good think-tanks).
  4. Additive Brave + entity/temporal queries · NLI stance framing · BM25 passage selection.
- **Step 9 = Deployment** — deliberately last, tied to the paid/usable run + the open quota/cost
  decision (Groq grunt-routing vs Gemini billing). Not started.

---

## Environment / quota notes (IMPORTANT for measurement)
- **Iterate on Groq**, not Gemini (Gemini free = 20 req/day, demo-only).
- **Per-claim cost is now ~15–20k tokens** (Step 3's 1800-char × 8-source windows). A full 35-run
  needs several Groq keys (~100k tokens/day each).
- **Groq key state (in `.env`, gitignored — not in git):** active = `…IjjA` (jja, has budget);
  exhausted today = `…shIjP` (kCI1) + `…Z1NF` (NF); fresh backup = `…k8Fm` (Dgi31). All preserved
  as inline comments. **`.env` rule: a SPACE must precede each `#`** or dotenv reads the whole line
  as the key.
- **Runner:** `scripts/run_golden_local.py [LABEL] [--filter=<id-substr>] [--golden=<path>]`.
  Checkpoints per claim; resume with the SAME label after a key swap. `--filter`/custom `--golden`
  don't record to `results_history.json`. News set: `--golden=tests/golden_set/claims_news.json`.

## Verify-everything command (before committing)
```
.venv/Scripts/python.exe -m pytest tests/unit tests/integration tests/contract -q
.venv/Scripts/ruff.exe check app/ tests/ && .venv/Scripts/ruff.exe format --check app/ tests/
.venv/Scripts/mypy.exe app/ --ignore-missing-imports
.venv/Scripts/lint-imports.exe --config .importlinter
cd extension && npm run typecheck && npm run test    # frontend (Step 1)
```
