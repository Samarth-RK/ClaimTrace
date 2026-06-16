# ClaimTrace

**Real-time, claim-level fact verification for any webpage.** Highlight text, get
a per-claim verdict with cited evidence and a full reasoning trail — without
leaving the page.

A user highlights text → the backend decomposes it into ≤6 falsifiable claims →
retrieves evidence via Serper/Brave → ranks sources → detects gaps and conflicts
→ synthesises a verdict (VERIFIED / FALSE / DISPUTED / MISLEADING_CONTEXT /
UNVERIFIABLE) → renders a sidebar.

Stack: Python 3.12 · FastAPI · Google Gemini 2.5 Flash (swappable) · Serper /
Brave Search · React 18 + Vite · Chrome MV3 · Render Free Tier · **$0 marginal
cost** within free-tier quotas.

---

## Architecture

```mermaid
flowchart LR
    U[User highlights text] --> C[content.js<br/>capture · validate · strip]
    C -->|postMessage| S[Sidebar iframe<br/>React 18]
    S -->|POST /api/verify| API[FastAPI backend]
    API --> EX[ClaimExtractionAgent]
    EX --> P{per claim<br/>asyncio.gather}
    P --> R[EvidenceRetrieval<br/>Serper → Brave]
    R --> K[EvidenceRanking<br/>tiers · recency · role]
    K --> CTX[ContextAnalysis]
    K --> IC[IntraClaimConflict]
    CTX --> V[VerdictSynthesizer<br/>metrics → Judge → Arbiter]
    IC --> V
    P -.≥2 claims.-> X[CrossReferenceAgent]
    X --> V
    V -->|VerificationResult| S
    API --- LLM[LLMProvider<br/>Gemini default · swappable]
```

The LLM is reached **only** through the `LLMProvider` seam (§7.10); vendor SDKs
live solely in `app/utils/providers/`, so switching providers is a config change
(`LLM_PROVIDER`), never a code change. The import boundary is enforced in CI by
import-linter.

Six fixed agents. Deterministic rules (domain credibility, recency, composite
score, the §9.3 verdict rules, the confidence formula) always override the LLM —
the LLM verdict is advisory only.

---

## Repository layout

```
claimtrace/
├─ app/
│  ├─ main.py              # FastAPI app: /api/verify, /health, /ready, /metrics
│  ├─ models.py            # all Pydantic v2 models + LLM abstraction (source of truth)
│  ├─ orchestrator.py      # asyncio.gather pipeline; injects LLMProvider
│  ├─ config.py            # env loading + startup validation
│  ├─ cache.py · ratelimit.py · logging_setup.py · metrics.py
│  ├─ agents/              # 6 agents — NO vendor SDK imports
│  ├─ utils/
│  │  ├─ llm.py · llm_provider.py
│  │  ├─ providers/        # ONLY place vendor SDKs are imported
│  │  ├─ serper.py · brave.py · domain_tiers.py · recency.py · text.py
│  └─ prompts/             # returns list[LLMMessage] — provider-agnostic
├─ extension/              # Chrome MV3: content.ts, background.ts, sidebar/ (React)
├─ tests/
│  ├─ unit/ · integration/ · contract/
│  ├─ security/            # SEC-01…09
│  ├─ performance/         # latency / cold start / concurrency / load (live)
│  ├─ e2e/                 # Puppeteer flows + 20-page stability
│  └─ golden_set/          # claims.json + results_history.json
├─ scripts/                # run_golden.py · audit_log_pii.py · release_checklist.py
├─ ops/                    # keepalive.md · alerts.md · observability.md
├─ render.yaml · requirements.txt · .env.example · CLAUDE.md
```

---

## Local setup

### Backend

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env   # fill in GEMINI_API_KEY, SERPER_API_KEY, ALLOWED_EXTENSION_ORIGIN
uvicorn app.main:app --reload --port 8000
curl http://localhost:8000/health
curl http://localhost:8000/ready
```

### Extension

```bash
cd extension
npm install
npm run build
# Load extension/dist unpacked at chrome://extensions (Developer mode → Load unpacked)
# Copy the Extension ID into the backend's ALLOWED_EXTENSION_ORIGIN
#   ALLOWED_EXTENSION_ORIGIN=chrome-extension://<your-extension-id>
```

---

## Environment variables (§15.3)

Copy `.env.example` to `.env` (never commit it):

| Variable                   | Required  | Default            | Notes                                                                                       |
|----------------------------|-----------|--------------------|---------------------------------------------------------------------------------------------|
| `LLM_PROVIDER`             | yes       | `gemini`           | `gemini` (free) or `anthropic` (§22.1 stub)                                                 |
| `GEMINI_API_KEY`           | if gemini | —                  | free key at aistudio.google.com                                                             |
| `GEMINI_MODEL`             | no        | `gemini-2.5-flash` | `gemini-2.5-flash-lite` is faster/cheaper. 2.0 lost free-tier quota on new keys.            |
| `GEMINI_RPM_LIMIT`         | no        | `10`               | client-side RPM throttle (2.5-flash free ≈10, lite ≈15)                                     |
| `SERPER_API_KEY`           | yes       | —                  | free credits at serper.dev                                                                  |
| `BRAVE_API_KEY`            | no        | —                  | blank disables the Brave fallback (Serper-only is valid)                                    |
| `ALLOWED_EXTENSION_ORIGIN` | yes       | —                  | `chrome-extension://<id>` — origin guard (NFR-15)                                           |
| `RATE_LIMIT_PER_HOUR`      | no        | `20`               | per-IP token bucket (NFR-10)                                                                |
| `CACHE_MAX_ENTRIES`        | no        | `512`              | in-process LRU                                                                              |
| `CACHE_TTL_SECONDS`        | no        | `14400`            | 4 h                                                                                         |
| `LOG_LEVEL`                | no        | `INFO`             | structured JSON logs                                                                        |
| `SENTRY_DSN`               | no        | —                  | enables Sentry alerting if set                                                              |
| `*_TIMEOUT_S` (11 vars)    | no        | §13.2 values       | optional pipeline timeout-budget overrides for slow/local environments — see `.env.example` |

---

## Running tests

```bash
# Fast suite (every commit)
python -m pytest tests/unit tests/integration tests/contract -q
cd extension && npm run test && npm run typecheck && cd ..

# Security suite (SEC-01…09; SEC-04 runs under Vitest in extension/sidebar/security)
python -m pytest tests/security -q

# §10 failure-case matrix
python -m pytest tests/integration/test_failure_cases.py -q

# Import boundary + lint + types
lint-imports --config .importlinter
ruff check app/ tests/ && mypy app/ --ignore-missing-imports

# Pre-release (live staging — real LLM + Serper)
PERF_BASE_URL=$STAGING   python -m pytest tests/performance -q
PERF_BASE_URL=$STAGING   python tests/performance/load_test.py
GOLDEN_BASE_URL=$STAGING python scripts/run_golden.py
EXTENSION_DIST_PATH=./extension/dist npx jest tests/e2e --testTimeout=600000

# The single certifying command (§16.10)
STAGING_URL=$STAGING PROD_URL=$PROD python scripts/release_checklist.py
```

---

## Deployment (Render free tier)

Push to `main`; Render reads `render.yaml` and deploys. Health check: `/health`.
Set secrets in the Render dashboard (never in source): `GEMINI_API_KEY`,
`SERPER_API_KEY`, `ALLOWED_EXTENSION_ORIGIN`, `LLM_PROVIDER=gemini`.

Cold starts (~25–30 s after 15 min idle) are mitigated by an UptimeRobot ping on
`/health` — see [`ops/keepalive.md`](ops/keepalive.md). Observability and alert
wiring: [`ops/observability.md`](ops/observability.md), [`ops/alerts.md`](ops/alerts.md).

> Versioning note: the product release tag is **v1.0.0** (extension manifest =
> `1.0.0`). The backend's `/health` `version` field reports `3.0.0`, which tracks
> the **SRS schema version** (v3.0), not the product release. The contract tests
> assert the presence of the field, not its value.

## Provider swap (§22.1)

```bash
LLM_PROVIDER=gemini       # default, free
LLM_PROVIDER=anthropic    # after implementing the stub — no other code changes
```

## Demo

_(Embed a short GIF or link to a recorded walkthrough here.)_

---

See `docs/ClaimTrace_Final_Engineering_Specification_v3.0.md` for the full spec
and `docs/CODEMAP.md` for a one-line index of every source file.
