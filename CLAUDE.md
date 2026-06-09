# ClaimTrace — Claude Code Instructions

## What this project is
ClaimTrace is a Chrome MV3 extension + FastAPI backend that verifies factual claims in real time.
A user highlights text → backend decomposes it into ≤6 falsifiable claims → retrieves evidence
via Serper/Brave → ranks sources → detects gaps and conflicts → synthesises a verdict
(VERIFIED / FALSE / DISPUTED / MISLEADING_CONTEXT / UNVERIFIABLE) → renders a sidebar.

**Authoritative spec:** `docs/ClaimTrace_Final_Engineering_Specification_v3.0.md`
Read the relevant section before implementing anything. Spec wins over this file.

**Code map (read at session start):** `docs/CODEMAP.md`
One-line index of every source file — what it is, its spec ref, and status (implemented / partial / stub / placeholder). Check here first to know what exists where before searching. Keep it updated when files are added or change substantially.

**Phase 0 audit artifact:** `docs/Phase0/PHASE0.md`
Permanent verification and handoff document for Phase 0. Contains: full scope, requirements map, manual verification checklist, test coverage map, architecture decisions, known limitations, and regression checks.

**Phase 0 manual test guide:** `docs/Phase0/phase0_manual_test_guide.md`
Step-by-step commands for manually verifying every Phase 0 check locally, including venv setup, endpoint tests, unit tests, lint, import-linter, and type check.

**Phase 1 audit artifact:** `docs/Phase1/PHASE1.md`
Permanent verification and handoff document for Phase 1 (Claim Extraction). Contains: scope, 6-step pipeline, failure modes, test coverage map, AC status, CI results, known limitations, and regression checks.

**Phase 1 manual test guide:** `docs/Phase1/phase1_manual_test_guide.md`
Step-by-step commands for manually verifying every Phase 1 check locally, including UT-CEA tests, AC-3/AC-6/AC-19 checks, interactive behavioural tests, and a live API smoke test.

**Phase 2 audit artifact:** `docs/Phase2/PHASE2.md`
Permanent verification and handoff document for Phase 2 (Evidence Retrieval). Contains: scope, 6-step pipeline, Serper/Brave wrapper contracts, failure modes, test coverage map, AC-8 status, CI results, audit findings (tz-aware fix), known limitations, and regression checks.

**Phase 2 manual test guide:** `docs/Phase2/phase2_manual_test_guide.md`
Step-by-step commands for manually verifying every Phase 2 check locally, including UT-ERA tests, AC-8/tz checks, interactive behavioural tests, and a live Serper smoke test.

**Phase 3 audit artifact:** `docs/Phase3/PHASE3.md`
Permanent verification and handoff document for Phase 3 (Evidence Ranking). Contains: scope, 6-step pipeline, deterministic scoring contracts, hallucination guard, test coverage map, AC-4/5/20/21 status, CI results, audit findings (graceful-degradation hardenings + the §8.7 `/n` divisor reconciliation), known limitations, and regression checks.

**Phase 3 manual test guide:** `docs/Phase3/phase3_manual_test_guide.md`
Step-by-step commands for manually verifying every Phase 3 check locally, including UT-RNK tests, AC-4/5/20/21 checks, interactive deterministic-scoring snippets, and a full mocked-LLM agent run.

**Phase 4 audit artifact:** `docs/Phase4/PHASE4.md`
Permanent verification and handoff document for Phase 4 (Context Analysis + Parallel Orchestrator). Contains: scope, context-agent pipeline, orchestrator per-claim `asyncio.gather` + 8 s hard cap + failure isolation, test coverage map (UT-CAA-01…06, IT-01/02/09), AC-7 status (structural), the §8.4 over-300-char coerce-to-None hardening, the §7.9 pipeline-state shape decision, CI results, known limitations, and regression checks.

**Phase 4 manual test guide:** `docs/Phase4/phase4_manual_test_guide.md`
Step-by-step commands for manually verifying every Phase 4 check locally, including UT-CAA tests, IT-01/02/09, the context-guard checks, interactive gap/no-gap/oversized/timeout/snippet-cap snippets, and an orchestrator wall-clock + failure-isolation proof.

**Phase 4.5 audit artifact:** `docs/Phase4.5/PHASE4.5.md`
Permanent verification and handoff document for Phase 4.5 (Intra-Claim Conflict Detection). Contains: scope, 5-step pipeline, deterministic cred>6.0 threshold, URL hallucination guard, orchestrator concurrent-gather wiring, test coverage map (UT-ICA-01…07, IT-05, IT-06), CI results, settled decisions (in-agent URL check; str-vs-HttpUrl), known limitations, and regression checks.

**Phase 4.5 manual test guide:** `docs/Phase4.5/phase4.5_manual_test_guide.md`
Step-by-step commands for manually verifying every Phase 4.5 check locally, including UT-ICA tests, IT-05/IT-06, interactive conflict/low-cred/hallucination/timeout snippets, and an orchestrator concurrency proof.

**Phase 5 audit artifact:** `docs/Phase5/PHASE5.md`
Permanent verification and handoff document for Phase 5 (Cross-Reference). Contains: scope, 5-step pipeline, dedup + hallucination guard, deterministic severity formula, orchestrator wiring (claims ≥ 2 gate), test coverage map (UT-CRA-01…05, IT-12), CI results, known limitations, and regression checks.

**Phase 5 manual test guide:** `docs/Phase5/phase5_manual_test_guide.md`
Step-by-step commands for manually verifying every Phase 5 check locally, including UT-CRA tests, IT-12, interactive cross-conflict/no-conflict/dedup/severity/timeout snippets, and an orchestrator single-claim guard proof.

**Phase 6 audit artifact:** `docs/Phase6/PHASE6.md`
Permanent verification and handoff document for Phase 6 (Verdict Synthesis + Full API). Contains: scope, 7-step hybrid-judge pipeline, deterministic-rule trace (§9.3), hallucination-guard trace (§8.7), API-contract trace (§6.1), orchestrator wiring, test coverage map (UT-VS-01…19, IT-08, IT-11, CT-01…07), CI results, the "LLM verdict is advisory only" decision record, the §11 open-items list (422/500/403 envelope, Idempotency-Key, `/ready` checks — all deferred to Phase 9), and regression checks.

**Phase 6 manual test guide:** `docs/Phase6/phase6_manual_test_guide.md`
Step-by-step commands for manually verifying every Phase 6 check locally, including UT-VS tests, IT-08/IT-11, CT-01…07, interactive verdict-rule/priority/hallucination-guard snippets, and a live `/api/verify` smoke test (cache hit, origin guard, validation, rate limit).

**Phase 7 audit artifact:** `docs/Phase7/PHASE7.md`
Permanent verification and handoff document for Phase 7 (Chrome Extension Core). Contains: scope, files delivered, the SIDEBAR_READY handshake + abort-ownership architecture, full FR/NFR requirements map, the frontend↔backend contract-consistency audit (types.ts vs models.py), gate results (tsc clean, vite build, 107 backend tests green), audit findings + non-blocking nits, the four open decisions (D1 CI extension job, D2 eslint/prettier, D3 domain_unknown mirror, D4 manual E2E gate), known limitations, and regression checks.

**Phase 7 manual test guide:** `docs/Phase7/phase7_manual_test_guide.md`
Step-by-step commands for manually verifying every Phase 7 check locally, including backend regression, `npm run typecheck`/`build`, loading the unpacked extension + pinning its ID into `ALLOWED_EXTENSION_ORIGIN`, the AC-13/AC-14/FR-3/FR-8 smoke test, the live POST `/api/verify` network check, edge-case UX paths, the manifest/permission review, and the optional Puppeteer E2E run.

**Phase 8 audit artifact:** `docs/Phase8/PHASE8.md`
Permanent verification and handoff document for Phase 8 (Sidebar UI). Contains: scope, files delivered, the render-tree architecture (ClaimCard/VerdictBadge/ConfidenceMeter/SourceList/ReasoningPanel/LoadingState/ErrorCard/RequestError/InterConflictBanner), the FR-7/FR-8a/FR-29/FR-30…FR-35 requirements map, the UI↔backend contract-consistency audit, gate results (Vitest 19/19, tsc clean, vite build, 109 backend tests, ruff/mypy/import-linter clean), and the audit findings — all in-scope ones **RESOLVED this phase**: **F-1 (AC-19 / 422 error-envelope)** — `app/main.py` now emits the §6.1 `{"error","detail","request_id"}` body for all 422s (sentinels via `JSONResponse`; validation via a `RequestValidationError` handler), so AC-19 holds end-to-end; frontend unchanged; locked by CT-02/CT-08/CT-09. **F-2** (ErrorCard role nesting) resolved during build. **F-3 (FR-35 all-claims-failed top-level retry)** — `lib/resultState.ts` + `renderSuccess()` in `main.tsx`. Deferred non-urgent: extension eslint/prettier + CI job, `tests/e2e/` runner scaffold (Phase 9).

**Phase 8 manual test guide:** `docs/Phase8/phase8_manual_test_guide.md`
Step-by-step commands for manually verifying every Phase 8 check locally, including backend regression, the Vitest AC-15…19 run, `npm run typecheck`/`build`, the frozen-Phase-7-layer check, loading the unpacked extension, the 5-live-article visual gate, edge-case UX paths, the Puppeteer + axe-core E2E run, and the F-1 known-gap note.

**Phase 9 audit artifact:** `docs/Phase9/PHASE9.md`
Permanent verification and handoff document for Phase 9 (Hardening & Ship — v1.0.0). Contains: scope, files delivered, the two surgical spec-alignment hardenings (distinct `llm_parse_error`/`llm_unavailable` flags per AC-9/NFR-8a; `/api/verify` §14.2 metric wiring), gate results (128 backend + 22 frontend green, ruff/mypy/import-linter clean), the full §10 failure-matrix coverage map, the SEC-01…09 security map, the four documented known limitations (the deferred `source_error` flag + the rationale for not breaking IT-08; partial metric wiring; live gates run pre-release; the `/health` version=3.0.0 vs release-tag v1.0.0 distinction), and regression checks.

**Phase 9 manual test guide:** `docs/Phase9/phase9_manual_test_guide.md`
Step-by-step commands for manually verifying every Phase 9 gate: the security suite (incl. the rate-limiter bucket-reset note), the §10 failure-matrix, lint/type/import, building + loading the extension, the live-staging performance/golden/E2E gates (with the skip-guard note), the observability + PII-audit run, and the single certifying `scripts/release_checklist.py` command.

**Phase 9 live-run diagnosis & handoff:** `docs/Phase9/HANDOFF.md`
**READ THIS at the start of any session continuing the work.** Records a real end-to-end run with live Gemini + Serper keys: the app works (real VERIFIED verdict, 5 sources). Two environment gotchas + carry-forward decisions: (D-1) **Gemini 2.0 models have ZERO free quota on the current key (`limit: 0`); 2.5 models work free — no billing — so `GEMINI_MODEL` MUST be set to `gemini-2.5-flash`/`-flash-lite` (committed default is still the dead `gemini-2.0-flash`)**; (D-2) the §13.2 timeout budgets (2 s retrieval / 8 s per-claim) are tuned for 2.0-flash on Render and are too tight for local→remote-API latency + the slower 2.5 model — recommend making them env-configurable; (D-3) retrieval drops ALL Serper results if the 3-query gather doesn't finish within 2 s even when 2/3 succeeded (partial-results robustness). Includes the git/release state, repro commands, and a status board.

---

## Stack
- **Backend:** Python 3.12, FastAPI, Uvicorn, Pydantic v2, httpx (async)
- **LLM (default):** Google Gemini 2.5 Flash, `google-generativeai` SDK — **free tier** (set via `GEMINI_MODEL`; 2.0 lost free-tier quota on new keys)
- **LLM (future):** Anthropic Claude Sonnet 4 (stub in V1; upgrade via §22.1 of spec)
- **LLM abstraction:** `LLMProvider` protocol + `get_llm_provider()` factory — all agents use ONLY this
- **Search:** Serper API (primary, free signup credits), Brave Search (optional free-tier fallback)
- **Cost:** $0 — entire V1 stack runs on free tiers (Gemini, Serper/Brave, Render); see spec §15.0
- **Frontend:** React 18, TypeScript, Vite (MV3-compatible)
- **Extension:** Chrome MV3, content.ts + background.ts (TypeScript, Vite-compiled to content.js/background.js)
- **Hosting:** Render free tier
- **Test:** pytest + pytest-asyncio, vitest, Puppeteer (E2E only)
- **Lint/type:** ruff, mypy (strict), eslint, tsc, import-linter

---

## Commands

### Python backend
```bash
uv pip install -r requirements.txt   # or: pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
pytest tests/unit -v
pytest tests/integration -v
pytest tests/unit/ --cov=app --cov-report=term-missing --cov-fail-under=35   # Phase 0 baseline; target is 85 at Phase 9
ruff check app/ tests/
ruff format --check app/ tests/
mypy app/ --ignore-missing-imports   # Phase 0; hardens to --strict at Phase 9
import-linter --config .importlinter   # enforce no vendor SDK outside providers/
```

### Chrome extension
```bash
cd extension && npm install
npm run dev       # watch
npm run build     # production
npx tsc --noEmit
npx eslint src/ --ext .ts,.tsx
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
│  ├─ config.py            # env loading + startup validation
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
│  │  │  ├─ gemini_provider.py    # GeminiProvider (default)
│  │  │  └─ anthropic_provider.py # AnthropicProvider (stub)
│  │  ├─ serper.py
│  │  ├─ brave.py
│  │  ├─ domain_tiers.py
│  │  ├─ recency.py
│  │  └─ text.py
│  └─ prompts/             # returns list[LLMMessage] — NO vendor formatting
├─ extension/
├─ tests/
│  ├─ unit/
│  │  ├─ test_models.py          # UT-MDL-01..06
│  │  ├─ test_domain_tiers.py    # domain credibility tier checks
│  │  └─ test_recency.py         # recency scoring + weight vector checks
│  ├─ integration/
│  ├─ contract/
│  └─ fixtures/
├─ .importlinter           # import boundary enforcement
├─ render.yaml             # Render free tier config
├─ requirements.txt
├─ .env.example
└─ CLAUDE.md
```

---

## Current build phase
**PHASE: 9 — Hardening & Ship — COMPLETE — v1.0.0 SHIPPED**

---

## THE MOST IMPORTANT RULE — Provider abstraction

**All agents, orchestrators, prompts, and routes call ONLY the abstraction layer.**
The abstraction layer is `app/utils/llm.py` + `app/utils/llm_provider.py`.
Vendor SDKs (`google.generativeai`, `anthropic`, etc.) may ONLY be imported inside
`app/utils/providers/gemini_provider.py` and `app/utils/providers/anthropic_provider.py`.

The import-linter enforces this. Any import violation fails CI.

**Correct pattern (in every agent):**
```python
from app.models import LLMProvider
from app.utils.llm import call_llm_with_retry

class ClaimExtractionAgent:
    def __init__(self, provider: LLMProvider):
        self.provider = provider          # injected by orchestrator

    async def run(self, text: str):
        messages = build_extraction_messages(text)
        response = await call_llm_with_retry(
            provider=self.provider,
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
client = genai.GenerativeModel(...)          # FORBIDDEN in agents
```

**How to switch providers:**
```bash
# In .env or Render dashboard — no code changes needed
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
Domain credibility, recency penalty, composite score, confidence, verdict rules =
pure functions, zero LLM calls. No exceptions.

### Rule 5 — LLM calls always mocked in unit/integration tests
Use fixture JSON files from `tests/fixtures/`. Never call real APIs in unit tests.

### Rule 6 — Every agent handles every failure case
Timeout → conservative default. LLM parse fail → retry once at temp 0 → UNVERIFIABLE.
Never let an exception propagate from agent to orchestrator uncaught.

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
  Step 1: deterministic metrics        (no LLM)
  Step 2: Primary Judge via provider   (LLM)
  Step 3: Conflict Arbiter (conditional, via provider)
    │
    ▼
VerificationResult → sidebar
```

Six agents. Fixed. Do not add, remove, or merge agents.

---

## Verdict rules (deterministic)
```
VERIFIED:            support_score ≥ 0.6  AND  contradiction_score < 0.2
                     AND  intra_conflict_severity < 0.5  AND  context_risk = 0.0
                     AND  avg_credibility ≥ 6.0
FALSE:               contradiction_score ≥ 0.6  AND  support_score < 0.2
                     AND  avg_credibility ≥ 5.0
DISPUTED:            intra_conflict_severity ≥ 0.5  OR  any ConflictPair.severity ≥ 0.6
MISLEADING_CONTEXT:  context_risk = 1.0  AND  NOT (contradiction_score ≥ 0.6)
UNVERIFIABLE:        source_count < 2  OR  avg_credibility < 4.0  OR  failure
Priority:  DISPUTED > MISLEADING_CONTEXT > FALSE > VERIFIED > UNVERIFIABLE
```

---

## Key metric definitions (deterministic, no LLM)
```python
# Authoritative source: spec §8.7 Step 1. Divide by the ACTUAL top-n count, not a fixed 5.
n = len(top5_sources)                                        # 0–5
support_score       = support_count / n if n else 0.0       # §8.7 — divide by n
contradiction_score = contradict_count / n if n else 0.0    # §8.7 — divide by n
context_risk        = 1.0 if context_gap else 0.0
avg_credibility     = mean(s.composite_score for s in top5) if n else 0.0
agreement_factor    = (1.0 if contradict_count == 0
                       else 0.3 if contradiction_score > 0.5
                       else 0.6)
confidence          = round((avg_credibility / 10.0) * agreement_factor, 2)
# avg_credibility = mean of composite_score (not credibility_score)
# NOTE: when n == 5 these match a /5 divisor; they only differ when fewer than 5
#       sources survive ranking. The /n form (spec §8.7) is authoritative.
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
# Always go through call_llm_with_retry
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
# response.provider tells you which backend was used
```

**Temperature guide:**
- Extraction, relevance, context, conflict agents: 0.2 (first attempt)
- Verdict judge, arbiter: 0.0
- Any retry: ALWAYS 0.0

**Gemini rate limiting:** The GeminiProvider token bucket (14 RPM) queues excess calls.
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
- Config: `render.yaml` in repo root
- Auto-deploy: on push to main branch
- Health check: `/health`
- Readiness check: `/ready`
- Cold starts: ~25–30 s after 15 min inactivity
- Mitigation: UptimeRobot free tier pings `/health` every 5 min
- **No Railway. No Dockerfile required for Render (but keep Dockerfile for local parity).**

Set env vars in Render dashboard (Settings → Environment):
`GEMINI_API_KEY`, `SERPER_API_KEY`, `ALLOWED_EXTENSION_ORIGIN`, `LLM_PROVIDER=gemini`

---

## Testing conventions

> These reflect the convention actually used across Phases 1–4. Follow this exact
> pattern in new phases so the suite stays uniform.

### Agents are module-level async functions, not classes
All agents are plain `async def` functions (`extract_claims`, `retrieve_evidence`,
`rank_evidence`, `analyse_context`, …), each taking `provider: LLMProvider` as an
argument. There is no `Agent` class with `.run()`. Tests call the function directly.

### Mocking pattern — patch `call_llm_with_retry` in the agent module
Each agent imports `call_llm_with_retry` from `app.utils.llm`. Unit tests patch it at
the **agent module path** and return a `MagicMock` whose `.content` carries the fake
LLM payload (JSON string for JSON agents, plain text for context). This is the proven
seam — it exercises the agent's own parse/guard logic while skipping the network.

```python
# Real pattern from tests/unit/test_context.py
@pytest.mark.asyncio
async def test_caa_02_complete_context_returns_none(mock_provider):
    sources = [make_ranked_source(i) for i in range(3)]
    with patch("app.agents.context_analysis.call_llm_with_retry",
               new_callable=AsyncMock) as mock_llm:
        mock_llm.return_value = MagicMock(content="null")
        result = await analyse_context(make_claim(), sources, mock_provider)
    assert result is None
```

To exercise the *full* retry/parse pipeline in `llm.py` (rare; only when testing
`llm.py` itself), patch one level deeper at
`app.utils.providers.gemini_provider.GeminiProvider.generate` instead.

### Fixtures & factories
- `conftest.py` provides `load_fixture(filename)` — loads JSON from `tests/fixtures/`.
- Each test file defines its own local `mock_provider` fixture
  (`AsyncMock(spec=LLMProvider)`) and small factory helpers
  (`make_claim()`, `make_ranked_source(...)`). There are **no** shared
  `sample_*` fixtures and **no** committed `llm_*.json` fixture files yet —
  add JSON fixtures under `tests/fixtures/` only when a test needs a large/reused
  payload, otherwise inline `MagicMock(content=...)`.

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
2. `mypy app/ --ignore-missing-imports` — zero errors  (hardens to `--strict` at Phase 9)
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
- Do not mock at the agent level in unit tests — mock `provider.generate`
- Do not skip the `verbatim_span` str.find() check
- Do not store `highlighted_text` in any log line
- Do not use Railway — deployment is Render
- Do not add Gemini-specific XML tags to prompt files

---
---

# ClaimTrace — Session State

> Auto-maintained progress snapshot. Read this first every session, then update it as phases advance.

## Spec Reference
- SRS version in force: v3.0 (`docs/ClaimTrace_Final_Engineering_Specification_v3.0.md`)
- Stack: Gemini 2.5 Flash (default LLM, swappable via `LLM_PROVIDER`) · FastAPI Python 3.12 · React 18 + Vite · Chrome MV3 · Serper + Brave · Render

## Phase Completion Status

| Phase | Name | Status | Gate Tests Passed | Branch | Notes |
|-------|------|--------|-------------------|--------|-------|
| 0 | Contracts | ✅ COMPLETE | UT-MDL-01…06 + domain_tiers + recency (19/19 pass) | phase0 | models.py, main.py, /health 200, /ready 200, providers, domain_tiers, recency, import-linter PASS, CI all 7 jobs green |
| 1 | Claim Extraction | ✅ COMPLETE | UT-CEA-01…10, AC-3, AC-6, AC-19 | phase1 | extract_claims() with regex pre-filter, langdetect gate, verbatim_span guard |
| 2 | Evidence Retrieval | ✅ COMPLETE | UT-ERA-01…08, AC-8 | phase2 | serper.py + brave.py + retrieve_evidence(); fallback, dedup, tracking-strip, published_at parsing all implemented |
| 3 | Evidence Ranking | ✅ COMPLETE | UT-RNK-01…12, AC-4, AC-5, AC-20, AC-21 | phase3 | rank_evidence() with deterministic credibility + recency scoring, LLM relevance + role, URL hallucination guard, top-5 selection |
| 4 | Context Analysis + Parallel Orchestrator | ✅ COMPLETE | UT-CAA-01…06, AC-7, IT-01, IT-02, IT-09 | phase4 | analyse_context() with 500-char truncation + prefix validation; orchestrator.py with asyncio.gather per-claim, hard 8s timeout, failure isolation |
| 4.5 | Intra-Claim Conflict | ✅ COMPLETE | UT-ICA-01…07, IT-05, IT-06 | phase4-5 | detect_intra_conflict() with cred > 6.0 threshold, URL hallucination guard, conservative timeout default; added to orchestrator asyncio.gather batch alongside context_analysis |
| 5 | Cross-Reference | ✅ COMPLETE | UT-CRA-01…05, IT-12 | phase5 | cross_reference() with dedup guard (url_a==url_b rejected), deterministic severity = severity_llm × (mean_cred/10), 2.5s timeout, empty on failure; wired after per-claim gather in orchestrator (claims ≥ 2 gate); cross_conflicts added to pipeline_state |
| 6 | Verdict Synthesis + Full API | ✅ COMPLETE | UT-VS-01…19, IT-08, IT-11, CT-01…06, AC-9, AC-11 | phase6 | synthesise_verdict() with deterministic metrics + verdict rules + Primary Judge + conditional Arbiter + all hallucination guards; POST /api/verify fully wired with cache + rate limiting |
| 7 | Chrome Extension Core | ✅ COMPLETE | AC-13, AC-14, E2E-EXT-01…06, E2E-API-01, E2E-API-05 | phase7 | manifest.json (activeTab + contextMenus, CSP), content.ts (mouseup + debounce + validation + stripHtml + iframe injection + postMessage bridge + close behaviour), background.ts (context menu relay), sidebar/main.tsx (SIDEBAR_READY handshake + AbortController + verify() call + stub render), sidebar/api.ts (typed fetch wrapper with VerifyError), Vite MV3 multi-entry build |
| 8 | Sidebar UI | ✅ COMPLETE | AC-15…19, AC-23, E2E-EXT-02 | phase8 | ClaimCard / VerdictBadge (5-colour, FR-33) / ConfidenceMeter / SourceList (rel=noopener, FR-32) / ReasoningPanel (collapsible, all chain fields) / LoadingState (5 FR-7 stages) / ErrorCard (per-claim, FR-34) / RequestError + Retry (FR-35) / InterConflictBanner; main.tsx render tree + retry state + all-claims-failed top-level retry (F-3). F-1 fixed: app/main.py emits §6.1 422 `{error,…}` envelope → AC-19 end-to-end. Vitest 19/19 + 109 backend (CT-08/09) + Puppeteer/axe-core E2E (manual) |
| 9 | Hardening & Ship | ✅ COMPLETE | SEC-01…09, §10 matrix, AC-11, AC-12, E2E-FLOW-01…05, perf gates, golden ≥85%, §16.10 | phase9 | Security suite (8 + SEC-04 Vitest), §10 failure-case matrix (11), 20-page stability + verdict-flow E2E, perf + load (live, skip-guarded), golden runner + 16-claim seed, observability (metrics now incremented) + alerts + keep-alive, PII audit, README + Mermaid diagram, release_checklist.py. 2 spec-alignment hardenings: distinct `llm_parse_error`/`llm_unavailable` flags (AC-9/NFR-8a); /api/verify metric wiring (§14.2). 128 backend + 22 frontend green; live gates run pre-release. v1.0.0 |

Status values:
- ✅ COMPLETE — gate tests all pass, branch pushed
- 🔄 IN PROGRESS — files exist, tests partially passing or branch not yet pushed
- ⬜ NOT STARTED — no relevant files or branch

## Current Working Phase
**Active phase:** SHIPPED — v1.0.0 (all 10 phases COMPLETE)
**Next action:** Monitor production via /metrics and the ops/alerts.md thresholds; future work is the §22 backlog — multi-language support, distributed cache/rate-limit via Redis, learned ranking weights, the `source_error` flag + token/agent-error metric wiring (PHASE9.md §6 known limitations), Firefox port, public API. To certify a release: `python scripts/release_checklist.py` (needs STAGING_URL/PROD_URL/EXTENSION_ORIGIN). Live golden/perf/E2E gates run pre-release against staging.
**Blocking issue (if any):** None.

## Key File Locations
| Purpose | Path |
|---------|------|
| Pydantic models (source of truth) | app/models.py |
| Pipeline orchestrator | app/orchestrator.py |
| LLM provider abstraction | app/utils/llm_provider.py + app/utils/providers/ |
| Domain tier lookup | app/utils/domain_tiers.py |
| Recency penalties | app/utils/recency.py |
| Search utilities | app/utils/serper.py + app/utils/brave.py |
| Agents directory | app/agents/ |
| Unit tests | tests/unit/ |
| Integration tests | tests/integration/ |
| Golden dataset | tests/golden_set/claims.json |
| Extension entry | extension/content.js + extension/manifest.json |
| Sidebar React app | extension/sidebar/ |
| Render config | render.yaml |
| Env template | .env.example |

## Environment Variables Required
Copy `.env.example` to `.env` and populate before running locally:
- LLM_PROVIDER=gemini (or anthropic)
- GEMINI_API_KEY=<your key>
- SERPER_API_KEY=<your key>
- BRAVE_API_KEY=<optional>
- ALLOWED_EXTENSION_ORIGIN=chrome-extension://<id>

## Git Branch Convention
One branch per phase, pushed after gate tests pass:
- phase0, phase1, phase2, phase3, phase4, phase4-5, phase5, phase6, phase7, phase8, phase9
- Feature branches: spec/<feature-name> (spec update commit must precede implementation commits — Dev Rule 2)
- Main branch is production-ready only after Phase 9 gate passes

## Session Startup Checklist
Run these at the start of every new session before touching any code:
1. `cat CLAUDE.md`  (read this file)
2. `git status && git log --oneline -5`
3. `python -m pytest tests/unit/ -q 2>&1 | tail -20`  (see what currently passes)
4. `python -c "from app.models import *" 2>&1`  (verify models importable)

## Important Spec Decisions (do not re-litigate without a spec update)
- LLM calls are ONLY inside `app/utils/providers/` — agents import ONLY from `app.models` and `app.utils.llm` (import-linter enforces this)
- Deterministic rule always overrides LLM verdict (§9.3)
- Confidence score is always deterministic — LLM confidence field is advisory only (§9.4)
- verbatim_span is validated by exact `str.find()` — claims failing this are SILENTLY DROPPED (FR-12)
- CrossReferenceAgent runs ONLY when claims_processed ≥ 2 (FR-23)
- DISPUTED has highest priority in the verdict rule priority order (§9.3)
- Render Free Tier is the deployment target — cold-start mitigation via keep-alive ping (§13.5)
- All `RawSource.published_at` values are timezone-aware UTC (Phase 2 parsers normalise naive dateutil output) so Phase 3 recency math (§9.2) never mixes naive/aware datetimes
- Brave is OPTIONAL — `BRAVE_API_KEY` blank disables the fallback; Serper-only is a valid V1 config (FR-14, NFR-8)
- `support_score` / `contradiction_score` divide by the ACTUAL top-n count (`/ n if n else 0.0`), per spec §8.7 Step 1 — NOT by a fixed 5. They coincide only when n == 5. (Reconciled in the Phase 3 audit; see `docs/Phase3/PHASE3.md` §13.)
- EvidenceRankingAgent CLAMPS out-of-range LLM `relevance_score` into [0,10] (and defaults bad roles to NEUTRAL, omitted sources to relevance 0); it does NOT raise/retry at the relevance layer — the single retry seam is `call_llm_with_retry` (§8.3, NFR-8a)
- Agents are module-level `async def` functions (not classes with `.run()`); each takes `provider: LLMProvider`. The orchestrator injects the provider and assembles state — agents never touch `pipeline_state` (§7.9, Rule 10)
- **Orchestrator return (Phase 6; extended v1.0.1):** `run_pipeline()` returns `VerificationResult` on success, or a sentinel dict on early exit: `{"error": "language_not_supported"}`, `{"error": "no_claims"}`, or `{"error": "llm_unavailable"}` (v1.0.1 — LLM provider down at the extraction stage). The API route maps these to the §6.1 envelope (see next bullet). The `pipeline_state` dict is internal only. `VerificationResult.inter_claim_conflicts` holds the cross-reference results; `VerificationResult.verdicts` holds one `ClaimVerdict` per claim (with UNVERIFIABLE for failed claims).
- **Extraction-stage LLM outage → `llm_unavailable`/503 (v1.0.1):** `extract_claims` returns `list[Claim] | Literal["language_not_supported", "llm_unavailable"]`. A non-parse exception from the extraction LLM call (429/5xx/timeout, NFR-8a) returns `"llm_unavailable"`; an `LLMParseError` still returns `[]` (UT-CEA-10 unchanged — the LLM was reachable but gave junk). `run_pipeline` forwards `{"error": "llm_unavailable"}`; `main.py` maps it to **503** (retriable upstream outage, NOT 422). The sidebar `mapError` keys on `errorCode === "llm_unavailable"` → retriable "analysis service temporarily unavailable" message. Rationale: a provider outage during extraction must not masquerade as "no claims found". Locked by UT-CEA-11, CT-10, `test_fc_extraction_llm_unavailable`. Verified live against an exhausted Gemini key.
- **§6.1 error envelope (PHASE8.md F-1 — RESOLVED Phase 8; extended v1.0.1):** `app/main.py` emits the §6.1 envelope `{"error", "detail", "request_id"}` for every non-2xx pipeline/validation case via a single `_ERROR_MAP` in the verify route: `language_not_supported`→422, `no_claims`→422, `llm_unavailable`→503 (v1.0.1); a `@app.exception_handler(RequestValidationError)` shapes body-validation 422s (`validation_error`); 429 uses the rate-limiter's `JSONResponse`. The extension keys on `body.error` (`api.ts` → `VerifyError.errorCode` → `main.tsx mapError()`). Locked by CT-02/CT-08/CT-09/CT-10. Do NOT revert these to `HTTPException(detail=…)` — it drops the `error` field the UI needs. The metric `requests_total{status}` is incremented with the actual status code.
- **FR-35 all-claims-failed retry (PHASE8.md F-3 — RESOLVED Phase 8):** per-claim failures return a 200 with each verdict UNVERIFIABLE+`error_flag`; when EVERY claim failed the sidebar shows one top-level Retry (not N error cards) via `extension/sidebar/lib/resultState.ts` `allClaimsFailedMessage()` used in `main.tsx renderSuccess()`. All-timeout → "Verification timed out…"; mixed-failure → generic retry message (§5.2).
- **Distinct LLM error flags at the verdict stage (Phase 9):** `synthesise_verdict` degrades to THREE distinct `error_flag`s, matching §10 / AC-9 / NFR-8a and the frontend `ErrorCard.tsx` map: `LLMParseError` → `llm_parse_error`; provider 429/5xx/timeout → `llm_unavailable`; out-of-enum/range JSON → `llm_validation_error`. Before Phase 9 all three collapsed to `llm_validation_error`, leaving two ErrorCard branches dead. UT-VS-19 still asserts `llm_validation_error` (it exercises the enum-validation path, unaffected). Do NOT re-collapse these.
- **`source_error` is a documented KNOWN LIMITATION, not emitted (Phase 9):** spec §10/NFR-8 wants total Serper+Brave failure → UNVERIFIABLE(`source_error`), but `retrieve_evidence` never raises (returns `[]` for both "failed" and "found nothing"), so the verdict stage fast-paths to UNVERIFIABLE(`error_flag=None`). Emitting the flag would require a retrieval-contract change that also breaks IT-08-style tests (which model empty retrieval as a non-error path). Graceful degradation (no 5xx, a verdict still produced) holds and is tested. Deferred to §22. See PHASE9.md §6.
- **`/api/verify` increments §14.2 metrics (Phase 9):** the route now increments `claimtrace_requests_total{status}`, `cache_hits/misses_total`, `verdict_total{verdict}` and observes `request_duration_seconds`. `llm_tokens_total` + `agent_errors_total` remain exposed-but-unwired (§22). See `ops/observability.md`.
- **Version string:** `/health` reports `version: "3.0.0"` (SRS schema version v3.0); the product release tag + extension manifest are `1.0.0`. Contract tests assert the field's presence, not value. Left as-is.
- **Default LLM model = `gemini-2.5-flash` (v1.1.0, HANDOFF D-1):** the committed default in `app/config.py`, `app/utils/providers/gemini_provider.py`, `.env.example`, and the spec is now `gemini-2.5-flash` (was `gemini-2.0-flash`, which lost free-tier quota on new keys — diagnosed live, `limit: 0`). `GEMINI_MODEL` overrides it (`gemini-2.5-flash-lite` = faster/cheaper). The provider's client-side RPM bucket default dropped 14→10 (2.5-flash free ≈10 RPM) and is overridable via `GEMINI_RPM_LIMIT`. Spec model references updated per explicit instruction; no other spec change.
- **Pipeline timeout budgets are env-configurable (v1.1.0, HANDOFF D-2):** all 11 `asyncio.timeout(...)` budgets (§13.2) now come from `app/utils/timeouts.py`, which reads env vars (`PER_CLAIM_HARD_TIMEOUT_S`, `SERPER_SOFT_TIMEOUT_S`, `RANKING_SOFT_TIMEOUT_S`, `CONTEXT_SOFT_TIMEOUT_S`, `INTRA_SOFT_TIMEOUT_S`, `CROSSREF_TIMEOUT_S`, `VERDICT_JUDGE_TIMEOUT_S`, `VERDICT_ARBITER_TIMEOUT_S`, the three `*_HARD_TIMEOUT_S`) **with the spec §13.2 values as defaults** — production behaviour unchanged. Slow/local environments (remote APIs + slower 2.5 model) raise them without a code change. Defaults read each call (post-`load_dotenv`); malformed/≤0 values fall back to the default. Do NOT hardcode `asyncio.timeout(<number>)` in agents — use `timeouts.<fn>()`. Locked by `tests/unit/test_timeouts.py`. The spec's §13.2 numbers are unchanged (they ARE the defaults).
- **Retrieval keeps partial Serper/Brave results (v1.1.0, HANDOFF D-3):** `evidence_retrieval._gather_within()` replaces the all-or-nothing `asyncio.gather` — when the soft budget expires it KEEPS the results of completed queries and cancels only the pending ones (previously 2/3 successful queries were discarded if the 3rd was slow). Locked by UT-ERA-09.
- **Layered domain-credibility resolver (§9.1/§9.1.1):** `get_domain_credibility()` is no longer "curated table vs flat 4.0". It resolves in 4 deterministic steps (all pre-LLM, FR-17): (1) exact-domain lookup in the curated table **plus a WP:RSP-informed expansion** (`_WPRSP_EXTRA`: ~60 well-known reliable/marginal/deprecated outlets, curated by hand because WP:RSP is keyed by publication name not domain); (2) suffix patterns (blogs/Substack); (3) a **structural TLD heuristic** (`_TLD_HEURISTIC`) — registration-restricted TLDs score high even when unknown: `.gov`/`.mil`/`.gov.<cc>`→8.5, `.int`→8.0, `.edu`/`.ac.<cc>`→7.5 (ccTLD forms need an INFIX check since `normalize_domain` keeps the institutional label, e.g. `iit.ac.in`); (4) generic unknown → `(4.0, domain_unknown=True)`. Steps 1–3 set `domain_unknown=False`. Encyclopedic anchors recalibrated: `wikipedia.org` 4.75→**6.0**, `britannica.com` 5.0→6.0 (reliable general reference, still below gov/journals/wire services; lets clean Wikipedia-backed claims clear the VERIFIED avg_credibility ≥ 6.0 bar). Deprecated outlets (dailymail/rt/infowars…) sit < 3.0 and are auto-dropped by the ranking filter. Verdict rules + confidence formula UNCHANGED — only the inputs improved. Rationale: the real quality bug was the flat-4.0 long tail, not Wikipedia's value alone. Locked by the §9.1.1 cases in `tests/unit/test_domain_tiers.py`. Deferred (§22): MBFC (paid/licensed), OpenPageRank runtime authority lookup (authority ≠ credibility; breaks $0/deterministic runtime).
