# ClaimTrace — Live-Run Diagnosis & Handoff (carry-forward status)

**Date:** 2026-06-08 · **Author:** Claude (Opus 4.8 session) · **For:** the next session continuing this work
**Read this together with:** `docs/Phase9/PHASE9.md` (phase gate), `CLAUDE.md` (decisions/state), `CHANGELOG.md`.

This document is the single source of truth for "where things stand right now" after a
live end-to-end run with real Gemini + Serper keys. The build is **shipped (all 10 phases
COMPLETE, v1.0.0 tagged)**; this file records what the live run revealed and exactly what to
do next so you can pick up with no hiccups.

---

## ⭐ UPDATE — v1.1.0 (D-1, D-2, D-3 RESOLVED this session)

The three carry-forward items below are now **implemented, tested, and pushed**
(unreleased v1.1.0, CHG-011…013 in CHANGELOG):

- **D-1 ✅ — default model is now `gemini-2.5-flash`** in `app/config.py`,
  `app/utils/providers/gemini_provider.py`, `.env.example`, **and the spec**. The RPM
  bucket default dropped 14→10 with a new `GEMINI_RPM_LIMIT` override.
- **D-2 ✅ — timeout budgets are env-configurable** via `app/utils/timeouts.py`
  (11 `*_TIMEOUT_S` vars, spec §13.2 values as defaults; production unchanged).
- **D-3 ✅ — retrieval keeps partial Serper/Brave results** on soft-budget timeout
  (`_gather_within`, UT-ERA-09).

**Still open:** D-4 (`source_error` flag, §22 backlog) and **D-5 (deploy to Render +
run the live gates)** — the only remaining work to fully close out. Gate after v1.1.0:
**135 backend + 22 frontend tests green**, ruff/mypy/import-linter clean.

The sections below are preserved as the original diagnosis (historical context).

---

## 0. TL;DR (read this first)

- ✅ **The app works end-to-end.** A real request produced `VERIFIED`, confidence 0.69, with
  5 real cited sources (jstor, britannica, researchgate). Gemini + Serper + all 6 agents are
  functional.
- ✅ **Shipped:** `v1.0.0` tag pushed; a `v1.0.1` patch (extraction-stage `llm_unavailable`)
  committed + pushed to `main` and `phase9`.
- ⚠️ **Gemini 2.0 models have ZERO free quota** on the current key (`limit: 0`). **Gemini 2.5
  models work on the free tier — no billing needed.** The committed default is still
  `gemini-2.0-flash` (dead). **You must set `GEMINI_MODEL=gemini-2.5-flash` (or `-flash-lite`)
  in the env.** This is the #1 trap.
- ⚠️ **Local runs hit the §13.2 timeout budgets** (2 s retrieval / 8 s per-claim) because
  local→remote-API latency + the slower 2.5 model exceeds them. On **deployed Render** (low
  latency to APIs) they fit. Proven: relaxing the budgets locally → the real VERIFIED verdict
  came through (those edits were reverted).
- 📌 Nothing is broken. The two ⚠️ items are configuration/environment, not bugs.

---

## 1. Git / release state (as of this handoff)

| Item            | State                                                                                                                           |
|-----------------|---------------------------------------------------------------------------------------------------------------------------------|
| Branch `main`   | at `91aecc8` — `fix: extraction-stage LLM outage → 503 llm_unavailable` (v1.0.1)                                                |
| Branch `phase9` | synced to `main` (`91aecc8`), pushed                                                                                            |
| Tag `v1.0.0`    | created + pushed (the live release tag)                                                                                         |
| `v1.0.1`        | **committed + pushed, NOT tagged.** Logged as CHG-010 in CHANGELOG under `[1.0.1] — unreleased`. Cut a `v1.0.1` tag when ready. |
| Tests           | 131 backend + 22 frontend green; ruff/format/mypy/import-linter clean                                                           |
| Working tree    | clean except pre-existing untracked `Documents/` (spec PDFs) and `docs/Phase8/phase8_prompt.txt`                                |
| `.env`          | gitignored — local change `GEMINI_MODEL=gemini-2.5-flash-lite` is **not** in git                                                |

---

## 2. What was fixed this session (already pushed)

**v1.0.1 — extraction-stage LLM outage → `503 llm_unavailable` (not `422 no_claims`).**
A Gemini 429 *during claim extraction* was being reported as "no claims found" (misleading —
the text was never analysed). Now `extract_claims` returns a new `"llm_unavailable"` sentinel
on provider exceptions; `run_pipeline` forwards it; `main.py` maps it to **503** with the §6.1
envelope; the sidebar shows a retriable "analysis service temporarily unavailable" message.
Tests: UT-CEA-11, CT-10 (503), `test_fc_extraction_llm_unavailable`. (`LLMParseError` still →
`[]`, UT-CEA-10 unchanged.) Full detail: `PHASE9.md` §9, `CHANGELOG.md` CHG-010, `CLAUDE.md`
decisions.

---

## 3. Live diagnostic findings (the new information)

All three layers were probed **directly** (bypassing ClaimTrace) to isolate cause:

### 3a. Gemini — key valid, but 2.0 family has no free quota
- `GET …/v1beta/models` → **200**, lists all 50 models → **the key is valid; auth works.**
- `POST …/gemini-2.0-flash:generateContent` → **429 RESOURCE_EXHAUSTED**, `limit: 0` on
  per-minute requests, per-minute input tokens, **and per-day requests**.
- Per-model probe:

| Model                   | generateContent   |
|-------------------------|-------------------|
| `gemini-2.0-flash`      | ❌ 429 `limit: 0` |
| `gemini-2.0-flash-lite` | ❌ 429 `limit: 0` |
| `gemini-2.5-flash`      | ✅ 200            |
| `gemini-2.5-flash-lite` | ✅ 200            |
| `gemini-flash-latest`   | ✅ 200            |

  **Conclusion:** Google has retired free-tier quota on the Gemini **2.0** family for this
  project. **Billing is NOT required** — 2.5 works free. The key prefix is `AQ.A…` (a newer
  AI-Studio key format); it authenticates fine.

### 3b. Serper — works
- `POST https://google.serper.dev/search` → **200**, 9 organic results (PubChem, Britannica, …).
  Key length 40, valid. No issue.

### 3c. Full pipeline — works (with adequate time budgets)
With `GEMINI_MODEL=gemini-2.5-flash-lite` and the timeout budgets temporarily relaxed:
```
VERDICT: VERIFIED   confidence=0.69   sources=5
  claim: The Eiffel Tower is located in Paris, France.
  rule:  VERIFIED rule fired: support_score=1.00 >= 0.6, avg_credibility=6.87 >= 6.0
   - [8.5] jstor.org        (SUPPORTING)
   - [5.0] britannica.com   (SUPPORTING)
   - [4.0] researchgate.net (SUPPORTING)
```
Pipeline duration ~13 s. Deterministic VERIFIED rule fired correctly. **The system is sound.**

### 3d. Why local runs return UNVERIFIABLE / 0 sources (the timeout issue)
Logs from an *unrelaxed* local run (single claim):
```
18:24:23.961  Pipeline start
18:24:28.104  Serper 200 OK      ← Serper DID return results
18:24:28.188  Serper 200 OK
18:24:28.326  WARNING evidence_retrieval: Serper soft 2s timeout   ← results discarded
```
Root cause chain:
1. `retrieve_evidence` (app/agents/evidence_retrieval.py) first calls the LLM to generate 3
   search queries (`_generate_queries`), **then** runs the 3 Serper queries inside an
   `asyncio.timeout(2.0)` soft budget (line ~120).
2. Local → `serper.dev` round-trips are ~1.8 s each. The gather waits for **all 3** queries
   (`return_exceptions=False`), and the 2 s budget is all-or-nothing: if the slowest query
   isn't done at 2 s, `TimeoutError` cancels the whole gather and **every** result is dropped
   (the `for qr in per_query_results` collection only runs if the gather finishes in time).
3. With 0 sources, the deterministic rule correctly yields `UNVERIFIABLE (source_count < 2)`.

These budgets (§13.2: 2 s Serper soft, 8 s per-claim hard, 1.5 s stage soft budgets for
context/intra/ranking-relevance, 2 s/1.5 s for the verdict judge/arbiter) were tuned for
`gemini-2.0-flash` on **deployed Render**, where latency to Gemini/Serper is low. Locally,
against remote APIs with the slower 2.5 model, they're too tight.

---

## 4. Local config currently in place (not committed)

`.env` now has `GEMINI_MODEL=gemini-2.5-flash-lite` (local only; `.env` is gitignored).
The committed defaults in `app/config.py:19`, `app/utils/providers/gemini_provider.py:50`, and
`.env.example:8` are **still `gemini-2.0-flash`** (the dead one). See §6 decision D-1.

---

## 5. How to reproduce / verify (commands)

```bash
# venv
source .venv/Scripts/activate              # Windows: .venv\Scripts\activate

# Direct API probes (no app) — confirm keys + model availability:
python - <<'PY'
from dotenv import dotenv_values; import httpx
k=dotenv_values('.env')['GEMINI_API_KEY'].strip()
print('models list:', httpx.get('https://generativelanguage.googleapis.com/v1beta/models',params={'key':k},timeout=20).status_code)
for m in ['gemini-2.0-flash','gemini-2.5-flash','gemini-2.5-flash-lite']:
    r=httpx.post(f'https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent',params={'key':k},json={'contents':[{'parts':[{'text':'OK'}]}]},timeout=25)
    print(m, r.status_code)
PY

# Run backend locally:
python -m uvicorn app.main:app --port 8000 --log-level warning
# Real verify (Origin must match ALLOWED_EXTENSION_ORIGIN in .env, currently chrome-extension://placeholder):
curl -s -X POST http://localhost:8000/api/verify \
  -H "Origin: chrome-extension://placeholder" -H "Content-Type: application/json" \
  -d '{"highlighted_text":"The Eiffel Tower is located in Paris, France.","source_url":"https://example.com"}' --max-time 120

# Fast test suite:
python -m pytest tests/unit tests/integration tests/contract tests/security -q   # 131 passed
cd extension && npm run test && npm run typecheck && cd ..                         # 22 passed
```
Note: per-process LRU cache means repeating the *same* text returns `cache_hit:true`; restart
uvicorn or change the text to force a fresh pipeline run.

---

## 6. Carry-forward actions (prioritized) — decisions for the next session

**D-1 (DO THIS FIRST) — pick the model and make it stick.**
The committed default is the dead `gemini-2.0-flash`. Options:
- (a) **Set `GEMINI_MODEL=gemini-2.5-flash` in the Render dashboard env** (and local `.env`).
  Lowest-risk; the env var is exactly the intended seam. *Recommended for deploy.*
- (b) **Change the committed default** to `gemini-2.5-flash` in `app/config.py:19`,
  `app/utils/providers/gemini_provider.py:50`, and `.env.example:8`. Safe test-wise (no test
  asserts the config default; the `model="gemini-2.0-flash"` strings in tests are just mock
  metadata). Do this if you want fresh clones/deploys to work out-of-the-box. Update CLAUDE.md
  (the "Stack" line + LLM-call-conventions mention `gemini-2.0-flash`) if you do.
- Note `gemini-2.5-flash` = higher accuracy; `gemini-2.5-flash-lite` = faster/cheaper (better
  for tight latency budgets). `.env` currently has `-lite` locally.

**D-2 — make the §13.2 timeout budgets env-configurable (enables local + protects prod).**
The slower 2.5 model may stress the budgets even on Render (the 1.5 s stage soft budgets are
tight for any LLM call). Recommended change: read each budget from env with the current tuned
value as the default, e.g. `RETRIEVAL_SOFT_TIMEOUT_S` (2.0), `PER_CLAIM_HARD_TIMEOUT_S` (8.0),
`RANKING_SOFT_TIMEOUT_S` (1.5), `CONTEXT_SOFT_TIMEOUT_S` (1.5), `INTRA_SOFT_TIMEOUT_S` (1.5),
`VERDICT_JUDGE_TIMEOUT_S` (2.0), `CROSSREF_TIMEOUT_S` (2.5). Defaults unchanged → production
behaviour unchanged; local/slow-network runs just set larger values. Touch points (all
`asyncio.timeout(...)`):
- `app/orchestrator.py:52` (8.0 per-claim hard)
- `app/agents/evidence_retrieval.py:93` (8.0 hard), `:120` (2.0 Serper soft), `:140` (2.0 Brave soft)
- `app/agents/evidence_ranking.py:61` (8.0), `:145` (1.5)
- `app/agents/context_analysis.py:72` (1.5)
- `app/agents/intra_claim_conflict.py:125` (1.5)
- `app/agents/cross_reference.py:124` (2.5)
- `app/agents/verdict_synthesizer.py:303` (2.0 judge), `:417` (1.5 arbiter)
Spec note: §13.2 defines these budgets — keep the doc values as the defaults; record the
env-override as a decision in CLAUDE.md.

**D-3 — retrieval partial-results robustness (optional).**
`evidence_retrieval._retrieve_evidence_inner` discards **all** Serper results if the 3-query
`asyncio.gather` doesn't fully complete within the soft budget, even when 2/3 succeeded. Make
it capture completed-query results on timeout (gather with `return_exceptions=True` + a
per-query timeout, or collect partials before cancelling). Improves resilience on any slow
network. Add a UT for "2 of 3 queries return, 1 hangs → results from the 2 are kept".

**D-4 — `source_error` flag (already-known §22 item).** Unchanged from PHASE9.md §6 #1: total
Serper+Brave failure degrades to UNVERIFIABLE(`error_flag=None`) not `source_error`. Note: the
*timeout-drop* path in D-3 is the common way you'll see "0 sources" — that's distinct from a
true provider failure.

**D-5 — deploy + run the live gates.** Once D-1 is set on Render: run
`scripts/release_checklist.py` (STAGING_URL/PROD_URL/EXTENSION_ORIGIN), then the perf, golden
(`scripts/run_golden.py`), and Puppeteer E2E suites against staging (they're skip-guarded
locally). Cut `v1.0.1` (or fold D-1/D-2 into `v1.1.0`).

---

## 7. Quick status board

| Area                                            | Status                                                                                    |
|-------------------------------------------------|-------------------------------------------------------------------------------------------|
| Backend pipeline (6 agents)                     | ✅ works end-to-end (proven live)                                                         |
| Gemini provider                                 | ✅ default now `gemini-2.5-flash` (D-1 done); `GEMINI_MODEL`/`GEMINI_RPM_LIMIT` overrides |
| Serper retrieval                                | ✅ works; soft budgets now env-configurable (D-2) + partial-results kept (D-3)            |
| §6.1 error envelope (incl. 503 llm_unavailable) | ✅ verified live                                                                          |
| Metrics (§14.2)                                 | ✅ incrementing on live traffic                                                           |
| Tests (offline)                                 | ✅ 135 backend + 22 frontend green                                                        |
| Live gates (perf/golden/E2E/PII)                | ⏳ pre-release, need staging deploy (D-5)                                                 |
| Release                                         | ✅ v1.0.0 tagged+live; v1.0.1 + v1.1.0 committed, untagged                                |

**No blockers. D-1/D-2/D-3 are done. Remaining: D-5 — deploy to Render and run the
live gates (and optionally cut a v1.1.0 tag).**
