# ClaimTrace — Claude Code Instructions

## What this project is
ClaimTrace is a Chrome MV3 extension + FastAPI backend that verifies factual claims in real time.
A user highlights text → backend decomposes it into ≤6 falsifiable claims → retrieves evidence
via Serper/Brave → ranks sources → detects gaps and conflicts → synthesises a verdict
(VERIFIED / FALSE / DISPUTED / MISLEADING_CONTEXT / UNVERIFIABLE) → renders a sidebar.

**Authoritative spec:** `docs/ClaimTrace_Final_Engineering_Specification_v3.0.md`
Read the relevant section before implementing anything. Spec wins over this file.

**Code map (read at session start):** `docs/CODEMAP.md`
One-line index of every source file — what it is, its spec ref, and status. Check here first before searching. Keep it updated when files are added or change substantially.

**Phase audit artifacts** (permanent verification + handoff docs):
- Phase 0: `docs/Phase0/PHASE0.md` | test guide: `docs/Phase0/phase0_manual_test_guide.md`
- Phase 1: `docs/Phase1/PHASE1.md` | test guide: `docs/Phase1/phase1_manual_test_guide.md`
- Phase 2: `docs/Phase2/PHASE2.md` | test guide: `docs/Phase2/phase2_manual_test_guide.md`
- Phase 3: `docs/Phase3/PHASE3.md` | test guide: `docs/Phase3/phase3_manual_test_guide.md`
- Phase 4: `docs/Phase4/PHASE4.md` | test guide: `docs/Phase4/phase4_manual_test_guide.md`
- Phase 4.5: `docs/Phase4.5/PHASE4.5.md` | test guide: `docs/Phase4.5/phase4.5_manual_test_guide.md`
- Phase 5: `docs/Phase5/PHASE5.md` | test guide: `docs/Phase5/phase5_manual_test_guide.md`
- Phase 6: `docs/Phase6/PHASE6.md` | test guide: `docs/Phase6/phase6_manual_test_guide.md`
- Phase 7: `docs/Phase7/PHASE7.md` | test guide: `docs/Phase7/phase7_manual_test_guide.md`
- Phase 8: `docs/Phase8/PHASE8.md` | test guide: `docs/Phase8/phase8_manual_test_guide.md`
- Phase 9: `docs/Phase9/PHASE9.md` | test guide: `docs/Phase9/phase9_manual_test_guide.md`

**Phase 9 live-run diagnosis & handoff:** `docs/Phase9/HANDOFF.md`
**READ THIS before any post-ship session.** Key decisions: (D-1) Gemini 2.0 has zero free quota — default is `gemini-2.5-flash`; (D-2) all timeouts are env-configurable; (D-3) retrieval keeps partial results.

---

## Stack
- **Backend:** Python 3.12, FastAPI, Uvicorn, Pydantic v2, httpx (async)
- **LLM (default):** Google Gemini 2.5 Flash, `google-generativeai` SDK — **free tier** (set via `GEMINI_MODEL`)
- **LLM (future):** Anthropic Claude Sonnet 4 (stub in V1; upgrade via §22.1 of spec)
- **LLM abstraction:** `LLMProvider` protocol + `get_llm_provider()` factory — all agents use ONLY this
- **Search:** Serper API (primary), Brave Search (optional free-tier fallback)
- **Cost:** $0 — entire V1 stack runs on free tiers; see spec §15.0
- **Frontend:** React 18, TypeScript, Vite (MV3-compatible)
- **Extension:** Chrome MV3, content.ts + background.ts (TypeScript, Vite-compiled)
- **Hosting:** Render free tier
- **Test:** pytest + pytest-asyncio, vitest, Puppeteer (E2E only)
- **Lint/type:** ruff, mypy (strict), eslint, tsc, import-linter

---

## Commands

### Python backend
```bash
uv pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
pytest tests/unit -v
pytest tests/integration -v
ruff check app/ tests/
ruff format --check app/ tests/
mypy app/ --ignore-missing-imports
import-linter --config .importlinter
```

### Chrome extension
```bash
cd extension && npm install
npm run dev       # watch
npm run build     # production
npx tsc --noEmit
```

### Health checks
```bash
curl http://localhost:8000/health
curl http://localhost:8000/ready
```

---

## Project folder structure
```
claimtrace/
├─ app/
│  ├─ main.py
│  ├─ models.py            # ALL Pydantic models + LLM abstraction models — written first
│  ├─ orchestrator.py      # asyncio.gather pipeline; injects LLMProvider into agents
│  ├─ config.py
│  ├─ cache.py
│  ├─ ratelimit.py
│  ├─ logging_setup.py
│  ├─ metrics.py
│  ├─ agents/              # NO vendor SDK imports allowed here
│  │  ├─ claim_extraction.py
│  │  ├─ evidence_retrieval.py
│  │  ├─ evidence_ranking.py
│  │  ├─ context_analysis.py
│  │  ├─ intra_claim_conflict.py
│  │  ├─ cross_reference.py
│  │  └─ verdict_synthesizer.py
│  ├─ utils/
│  │  ├─ llm.py            # call_llm_with_retry() — provider-agnostic, retry, parse
│  │  ├─ llm_provider.py   # get_llm_provider() factory
│  │  ├─ providers/        # ONLY place vendor SDKs are imported
│  │  │  ├─ gemini_provider.py
│  │  │  └─ anthropic_provider.py
│  │  ├─ serper.py
│  │  ├─ brave.py
│  │  ├─ domain_tiers.py
│  │  ├─ recency.py
│  │  └─ text.py
│  └─ prompts/             # returns list[LLMMessage] — NO vendor formatting
├─ extension/
├─ tests/
│  ├─ unit/
│  ├─ integration/
│  ├─ contract/
│  └─ fixtures/
├─ .importlinter
├─ render.yaml
├─ requirements.txt
└─ .env.example
```

---

## Current build phase
**PHASE: 9 — Hardening & Ship — COMPLETE — v1.0.0 SHIPPED**

---

## THE MOST IMPORTANT RULE — Provider abstraction

**All agents, orchestrators, prompts, and routes call ONLY the abstraction layer.**
The abstraction layer is `app/utils/llm.py` + `app/utils/llm_provider.py`.
Vendor SDKs may ONLY be imported inside `app/utils/providers/gemini_provider.py` and `app/utils/providers/anthropic_provider.py`.

The import-linter enforces this. Any import violation fails CI.

**Correct pattern (in every agent):**
```python
from app.models import LLMProvider
from app.utils.llm import call_llm_with_retry

async def extract_claims(text: str, provider: LLMProvider):
    messages = build_extraction_messages(text)
    response = await call_llm_with_retry(
        provider=provider,
        messages=messages,
        temperature=0.2,
        json_mode=True,
    )
    # parse response.content ...
```

**Wrong (NEVER do this in agents):**
```python
import google.generativeai as genai          # FORBIDDEN in agents
from anthropic import AsyncAnthropic         # FORBIDDEN in agents
```

**How to switch providers:**
```bash
LLM_PROVIDER=gemini       # default, free
LLM_PROVIDER=anthropic    # after implementing stub (spec §22.1)
```

---

## Non-negotiable rules

### Rule 1 — Spec first
Read the relevant spec section before writing any code.
Agents: §8. Models: §7. Verdict logic: §9. Tests: §16.

### Rule 2 — models.py is always written first
Every inter-agent data exchange uses a Pydantic v2 model from `models.py`.
If an agent needs a new field, update `models.py` first.
`models.py` includes `LLMMessage`, `LLMResponse`, `LLMProvider` Protocol (§7.10).

### Rule 3 — Spec reference in every function
```python
# §8.3 FR-17 — domain credibility is deterministic, LLM cannot override
def get_credibility_score(domain: str) -> tuple[float, bool]: ...
```

### Rule 4 — Deterministic before LLM
Domain credibility, recency penalty, composite score, confidence, verdict rules = pure functions, zero LLM calls. No exceptions.

### Rule 5 — LLM calls always mocked in unit/integration tests
Use fixture JSON files from `tests/fixtures/`. Never call real APIs in unit tests.

### Rule 6 — Every agent handles every failure case
Timeout → conservative default. LLM parse fail → retry once at temp 0 → UNVERIFIABLE.

### Rule 7 — No agent in orchestrator until unit tests pass
Do not add to `asyncio.gather` until all UT-XXX tests for that agent pass.

### Rule 8 — No undocumented behaviour
Every piece of logic traces to an FR, NFR, §8, or §9 reference.

### Rule 9 — Security always
- Never log `highlighted_text` — log sha256 + length only
- Never log raw IPs — log salted hash
- Never put API keys in source

### Rule 10 — Agent output contract
Return exactly the type specified in §7 and §8. No agent writes to `pipeline_state` directly.

### Rule 11 — No direct vendor imports outside providers/
`import google.generativeai` → only in `app/utils/providers/gemini_provider.py`.
`import anthropic` → only in `app/utils/providers/anthropic_provider.py`.
CI will reject violations via import-linter.

### Rule 12 — Provider-agnostic prompts
`app/prompts/*.py` returns `list[LLMMessage]` using only `LLMRole.SYSTEM` and `LLMRole.USER`.
No XML tags, no Anthropic/Gemini-specific formatting.

---

## Pipeline architecture
```
POST /api/verify
    │
    ▼
orchestrator.py calls get_llm_provider() → injects provider into all agents
    │
    ▼
ClaimExtractionAgent(provider)         → list[Claim]
    │
    ▼ asyncio.gather (all claims parallel)
EvidenceRetrievalAgent                 → list[RawSource]  (no LLM)
    ↓
EvidenceRankingAgent(provider)         → list[RankedSource] top-5 with roles
    ↓
ContextAnalysisAgent(provider) ─┐
IntraConflictAgent(provider)   ─┘   concurrent per claim
    │
    ▼ after all claims
CrossReferenceAgent(provider)          → list[ConflictPair]  (concurrent with judges)
VerdictSynthesizer(provider):
  Step 1: deterministic metrics            (no LLM)
  Step 2: Primary Judge via provider       (LLM) — DECIDES the verdict (Option 2)
  Step 3: VERIFIED safety floor + Conflict Arbiter (conditional, via provider)
    │
    ▼
VerificationResult → sidebar
```

Six agents. Fixed. Do not add, remove, or merge agents.

---

## Verdict selection — Option 2 (LLM decides; thin deterministic floor)
The LLM Primary Judge selects the verdict. The rules below are NO LONGER an override —
they produce the *advisory* deterministic verdict (logged for audit + used as the
fallback when the LLM call fails) and the VERIFIED safety floor. See `plan/CHANGES_verdict_option2.md`.
```
final_verdict = llm_verdict                          # LLM decides
  └─ VERIFIED floor: if llm_verdict == VERIFIED AND (source_count < 2 OR avg_credibility < 6.0)
                     → downgrade to UNVERIFIABLE
  └─ LLM call failed (parse/validation/unavailable)  → UNVERIFIABLE + error_flag (§10)
confidence = calibrated LLM confidence (§9.4); deterministic confidence on LLM failure

# Advisory deterministic rule (fallback + audit comparison only):
VERIFIED:            support_score ≥ 0.6  AND  contradiction_score < 0.2
                     AND  intra_conflict_severity < 0.5  AND  context_risk = 0.0
                     AND  avg_credibility ≥ 6.0
FALSE:               contradiction_score ≥ 0.6  AND  support_score < 0.2
                     AND  avg_credibility ≥ 5.0
DISPUTED:            intra_conflict_severity ≥ 0.5  OR  any ConflictPair.severity ≥ 0.6
MISLEADING_CONTEXT:  context_risk = 1.0  AND  NOT (contradiction_score ≥ 0.6)
UNVERIFIABLE:        source_count < 2  OR  avg_credibility < 4.0  OR  failure
Priority (deterministic rule only):  DISPUTED > MISLEADING_CONTEXT > FALSE > VERIFIED > UNVERIFIABLE
```

---

## Key metric definitions (deterministic, no LLM)
```python
# §8.7 Step 1 — divide by ACTUAL top-n count, not a fixed 5
n = len(top5_sources)
support_score       = support_count / n if n else 0.0
contradiction_score = contradict_count / n if n else 0.0
context_risk        = 1.0 if context_gap else 0.0
avg_credibility     = mean(s.composite_score for s in top5) if n else 0.0
agreement_factor    = (1.0 if contradict_count == 0
                       else 0.3 if contradiction_score > 0.5
                       else 0.6)
confidence          = round((avg_credibility / 10.0) * agreement_factor, 2)
# avg_credibility = mean of composite_score (not credibility_score)
```

---

## Composite score formula
```python
# Default (economic, political, scientific, medical, other)
composite = cred*0.50 + rel*0.30 + rec*0.20
# HISTORICAL only
composite = cred*0.65 + rel*0.35  # rec weight = 0.00
```

---

## LLM call conventions
```python
from app.utils.llm import call_llm_with_retry
from app.models import LLMMessage, LLMRole

messages = [
    LLMMessage(role=LLMRole.SYSTEM, content="...system prompt..."),
    LLMMessage(role=LLMRole.USER,   content="...user prompt..."),
]
response = await call_llm_with_retry(
    provider=self.provider,
    messages=messages,
    temperature=0.2,        # extraction / relevance / context / conflict: 0.2
    max_tokens=1024,        # verdict: 0.0
    json_mode=True,         # any time you want JSON output
)
# response.content is already markdown-fence-stripped
```

**Temperature guide:**
- Extraction, relevance, context, conflict agents: 0.2 (first attempt)
- Verdict judge, arbiter: 0.0
- Any retry: ALWAYS 0.0

**Gemini rate limiting:** The GeminiProvider token bucket (10 RPM) queues excess calls.
Do not add per-agent sleeps or workarounds — the provider handles it automatically.

---

## RankedSource.summary — how to populate
Required field, no default. In EvidenceRankingAgent, after building each RankedSource:
```python
ranked_source.summary = raw_source.snippet[:500]
```
Do this in the deterministic post-processing step before top-5 selection.

---

## Environment variables (.env for local dev — never commit)
```
LLM_PROVIDER=gemini
GEMINI_API_KEY=AIza...
SERPER_API_KEY=...
BRAVE_API_KEY=         # optional — leave blank, Brave fallback disabled
ALLOWED_EXTENSION_ORIGIN=chrome-extension://YOUR_EXTENSION_ID
RATE_LIMIT_PER_HOUR=20
CACHE_MAX_ENTRIES=512
CACHE_TTL_SECONDS=14400
LOG_LEVEL=INFO
```

---

## Deployment: Render free tier
- Config: `render.yaml` in repo root; auto-deploy on push to main
- Health: `/health` · Readiness: `/ready`
- Cold starts: ~25–30 s after 15 min inactivity; UptimeRobot pings `/health` every 5 min
- **No Railway. No Dockerfile required for Render.**
- Env vars in Render dashboard: `GEMINI_API_KEY`, `SERPER_API_KEY`, `ALLOWED_EXTENSION_ORIGIN`, `LLM_PROVIDER=gemini`

---

## Testing conventions

### Agents are module-level async functions, not classes
All agents are plain `async def` functions (`extract_claims`, `retrieve_evidence`,
`rank_evidence`, `analyse_context`, …), each taking `provider: LLMProvider` as an
argument. There is no `Agent` class with `.run()`. Tests call the function directly.

### Mocking pattern — patch `call_llm_with_retry` in the agent module
Each agent imports `call_llm_with_retry` from `app.utils.llm`. Unit tests patch it at
the **agent module path** and return a `MagicMock` whose `.content` carries the fake
LLM payload.

```python
@pytest.mark.asyncio
async def test_caa_02_complete_context_returns_none(mock_provider):
    sources = [make_ranked_source(i) for i in range(3)]
    with patch("app.agents.context_analysis.call_llm_with_retry",
               new_callable=AsyncMock) as mock_llm:
        mock_llm.return_value = MagicMock(content="null")
        result = await analyse_context(make_claim(), sources, mock_provider)
    assert result is None
```

To exercise the full retry/parse pipeline in `llm.py` itself, patch at
`app.utils.providers.gemini_provider.GeminiProvider.generate` instead.

### Fixtures & factories
- `conftest.py` provides `load_fixture(filename)` — loads JSON from `tests/fixtures/`.
- Each test file defines its own `mock_provider` fixture (`AsyncMock(spec=LLMProvider)`)
  and small factory helpers. Inline `MagicMock(content=...)` for small payloads; add
  JSON fixtures under `tests/fixtures/` only for large/reused payloads.

---

## Commit conventions
```
feat(phase-N): <what>     # new phase work
test(phase-N): <tests>    # tests
fix: <what>               # bug fix
spec: <what>              # spec update (before feat)
chore: <tooling>
provider: <what>          # provider implementation or abstraction change
```
Body must include spec reference: `Implements §8.1. Gate: UT-CEA-01..10 pass.`

---

## Phase gate checklist
1. `pytest tests/unit/ -v` — all phase unit tests green
2. `mypy app/ --ignore-missing-imports` — zero errors
3. `ruff check app/ tests/` — zero errors
4. `ruff format --check app/ tests/` — zero errors
5. `lint-imports --config .importlinter` — zero violations
6. Update "Current build phase" in this file
7. Commit with gate confirmation in message

---

## Do NOT do these things
- Do not import `google.generativeai` outside `providers/gemini_provider.py`
- Do not import `anthropic` outside `providers/anthropic_provider.py`
- Do not call `GeminiProvider.generate()` directly from agents — use `call_llm_with_retry`
- Do not add per-agent rate-limit sleeps — the provider handles it
- Do not call `genai.configure()` outside `GeminiProvider.__init__`
- Do not hardcode the model string outside the provider class
- Do not add `host_permissions` to manifest.json
- Do not write to `pipeline_state` from inside an agent
- Do not add a 7th agent
- Do not use `json.loads` on raw LLM output — `call_llm_with_retry` strips fences first
- Do not import from `agents/` in `models.py`
- Do not skip the `verbatim_span` str.find() check
- Do not store `highlighted_text` in any log line
- Do not use Railway — deployment is Render
- Do not add Gemini-specific XML tags to prompt files
- Do not hardcode `asyncio.timeout(<number>)` in agents — use `timeouts.<fn>()`

---
---

# ClaimTrace — Session State

> Auto-maintained progress snapshot. Read this first every session, then update it as phases advance.

## Spec Reference
- SRS version in force: v3.0 (`docs/ClaimTrace_Final_Engineering_Specification_v3.0.md`)
- Stack: Gemini 2.5 Flash (default LLM, swappable via `LLM_PROVIDER`) · FastAPI Python 3.12 · React 18 + Vite · Chrome MV3 · Serper + Brave · Render

## Phase Completion Status

| Phase | Name | Status | Gate Tests Passed | Branch |
|-------|------|--------|-------------------|--------|
| 0 | Contracts | ✅ COMPLETE | UT-MDL-01…06 + domain_tiers + recency | phase0 |
| 1 | Claim Extraction | ✅ COMPLETE | UT-CEA-01…10, AC-3, AC-6, AC-19 | phase1 |
| 2 | Evidence Retrieval | ✅ COMPLETE | UT-ERA-01…08, AC-8 | phase2 |
| 3 | Evidence Ranking | ✅ COMPLETE | UT-RNK-01…12, AC-4, AC-5, AC-20, AC-21 | phase3 |
| 4 | Context Analysis + Parallel Orchestrator | ✅ COMPLETE | UT-CAA-01…06, AC-7, IT-01, IT-02, IT-09 | phase4 |
| 4.5 | Intra-Claim Conflict | ✅ COMPLETE | UT-ICA-01…07, IT-05, IT-06 | phase4-5 |
| 5 | Cross-Reference | ✅ COMPLETE | UT-CRA-01…05, IT-12 | phase5 |
| 6 | Verdict Synthesis + Full API | ✅ COMPLETE | UT-VS-01…19, IT-08, IT-11, CT-01…06, AC-9, AC-11 | phase6 |
| 7 | Chrome Extension Core | ✅ COMPLETE | AC-13, AC-14, E2E-EXT-01…06, E2E-API-01, E2E-API-05 | phase7 |
| 8 | Sidebar UI | ✅ COMPLETE | AC-15…19, AC-23, E2E-EXT-02 | phase8 |
| 9 | Hardening & Ship | ✅ COMPLETE | SEC-01…09, §10 matrix, AC-11, AC-12, E2E-FLOW-01…05, perf, golden ≥85% | phase9 |

## Current Working Phase
**Active phase:** SHIPPED — v1.0.0 (all phases COMPLETE) + post-ship retrieval improvements
**Next action:** Verdict architecture switched to **Option 2** (LLM decides; thin deterministic floor) — `app/agents/verdict_synthesizer.py`, see `plan/CHANGES_verdict_option2.md`. **Pending empirical step (quota-blocked):** the before/after golden measurement could not run — the Gemini free tier caps at **20 requests/day** and one golden claim costs ~6–15 requests, so a 16-claim run needs billing enabled (or a higher-quota key). Once quota is available: `PYTHONPATH=. GEMINI_MODEL=gemini-2.5-flash-lite GEMINI_RPM_LIMIT=8 .venv/Scripts/python.exe scripts/run_golden_local.py option2` — it prints Option-2 vs reconstructed-deterministic accuracy in one pass. Then continue `plan/IMPROVEMENT_STRATEGY.md` Tier 1 (fix the still-relevant deterministic inputs: ranking 600-char truncation, decontextualization, credibility-weighting — they feed BOTH the LLM judge and the floor). §22 backlog: multi-language, Redis, learned ranking weights, `source_error` flag, Firefox port, public API.
**Blocking issue (if any):** None.

## Git Branch Convention
Feature branches: `spec/<feature-name>` (spec update commit must precede implementation — Dev Rule 2).
Main branch is production-ready only after Phase 9 gate passes.

## Session Startup Checklist
1. `cat CLAUDE.md`
2. `git status && git log --oneline -5`
3. `python -m pytest tests/unit/ -q 2>&1 | tail -20`
4. `python -c "from app.models import *" 2>&1`

## Important Spec Decisions (do not re-litigate without a spec update)
- LLM calls are ONLY inside `app/utils/providers/` — agents import ONLY from `app.models` and `app.utils.llm` (import-linter enforces this)
- **Verdict = Option 2 (LLM decides; thin deterministic floor).** The LLM Primary Judge selects the verdict; the deterministic rule is NOT an override — it is the advisory audit comparison + the LLM-failure fallback + the source of the VERIFIED safety floor (VERIFIED with `source_count < 2` or `avg_credibility < 6.0` → UNVERIFIABLE). LLM call failure → UNVERIFIABLE + `error_flag`. Changed from the original "rule always overrides" contract — see `plan/CHANGES_verdict_option2.md` (revert guide). (§9.3, FR-28)
- Confidence = calibrated LLM confidence (§9.4): `llm_conf × min(1, source_count/3) × (0.8 if any domain_unknown) `, capped 0.75 when `intra_conflict_severity > 0.2`; deterministic confidence is the fallback on LLM failure
- `verbatim_span` is validated by exact `str.find()` — claims failing this are SILENTLY DROPPED (FR-12)
- `CrossReferenceAgent` runs ONLY when `claims_processed ≥ 2` (FR-23)
- DISPUTED has highest priority in the verdict rule order (§9.3)
- Render Free Tier is the deployment target — cold-start mitigation via keep-alive ping (§13.5)
- All `RawSource.published_at` values are timezone-aware UTC; recency math never mixes naive/aware datetimes
- Brave is OPTIONAL — `BRAVE_API_KEY` blank disables the fallback; Serper-only is a valid V1 config
- `support_score` / `contradiction_score` divide by ACTUAL top-n count (`/ n if n else 0.0`) per §8.7 — NOT by a fixed 5
- `EvidenceRankingAgent` CLAMPS out-of-range LLM `relevance_score` into [0,10]; does NOT raise/retry at the relevance layer
- Agents are module-level `async def` functions, not classes; orchestrator injects provider and assembles state
- **Orchestrator return:** `run_pipeline()` returns `VerificationResult` or sentinel dict `{"error": "language_not_supported" | "no_claims" | "llm_unavailable"}`. API maps to the §6.1 envelope. `pipeline_state` is internal only.
- **Extraction-stage LLM outage → `llm_unavailable`/503:** non-parse exception from extraction LLM → `"llm_unavailable"` → 503; `LLMParseError` → `[]`. Locked by UT-CEA-11, CT-10.
- **§6.1 error envelope:** `app/main.py` emits `{"error", "detail", "request_id"}` via `_ERROR_MAP`: `language_not_supported`/`no_claims`→422, `llm_unavailable`→503. Do NOT revert to `HTTPException(detail=…)` — it drops the `error` field the UI needs. Locked by CT-02/08/09/10.
- **FR-35 all-claims-failed retry:** per-claim failures return 200 UNVERIFIABLE+`error_flag`; when ALL claims failed, sidebar shows one top-level Retry via `resultState.ts` `allClaimsFailedMessage()`.
- **Distinct LLM error flags (verdict stage):** `LLMParseError`→`llm_parse_error`; 429/5xx/timeout→`llm_unavailable`; bad JSON→`llm_validation_error`. Do NOT re-collapse these.
- **`source_error` is a KNOWN LIMITATION, not emitted:** `retrieve_evidence` returns `[]` for both failure and no results — verdict fast-paths to UNVERIFIABLE(`error_flag=None`). Deferred to §22.
- **`/api/verify` increments §14.2 metrics:** `claimtrace_requests_total{status}`, `cache_hits/misses_total`, `verdict_total{verdict}`, `request_duration_seconds`. `llm_tokens_total` + `agent_errors_total` exposed but unwired (§22).
- **Version string:** `/health` reports `version: "3.0.0"` (SRS schema); product release tag is `1.0.0`.
- **Default LLM model = `gemini-2.5-flash`:** committed default in `app/config.py` + `gemini_provider.py`. Override via `GEMINI_MODEL`. RPM bucket: 10 (overridable via `GEMINI_RPM_LIMIT`).
- **Pipeline timeouts are env-configurable:** all `asyncio.timeout(...)` budgets come from `app/utils/timeouts.py` with §13.2 values as defaults. Do NOT hardcode `asyncio.timeout(<number>)` in agents — use `timeouts.<fn>()`.
- **Retrieval keeps partial results:** `_gather_within()` keeps completed queries and cancels pending ones when soft budget expires. Locked by UT-ERA-09.
- **Page content fetching + keyword-window extraction:** `_augment_sources()` fetches URLs (3 s timeout, parallel), strips HTML, replaces Serper snippet with claim-relevant passage via `_extract_relevant_window()`. Ranking sends `snippet[:3000]` to LLM; display summary stays `[:500]`. Env-configurable: `CONTENT_WINDOW_CHARS=2000`, `MAX_SOURCES_RANKED=15`.
- **Layered domain-credibility resolver (§9.1/§9.1.1):** `get_domain_credibility()` resolves in 4 steps: (1) curated table + WP:RSP expansion (`_WPRSP_EXTRA`); (2) suffix patterns; (3) TLD heuristic (`_TLD_HEURISTIC`): `.gov`/`.mil`→8.5, `.int`→8.0, `.edu`/`.ac.<cc>`→7.5; (4) unknown→(4.0, `domain_unknown=True`). `wikipedia.org`/`britannica.com` recalibrated to 6.0. Deprecated outlets <3.0 are auto-dropped.
