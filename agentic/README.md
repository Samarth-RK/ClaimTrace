# ClaimTrace Agentic (v2)

ClaimTrace Agentic checks factual claims in text you highlight in Chrome. A FastAPI service
splits the text into up to six checkable claims. For each claim, LLM agents search the web,
read pages, assess the evidence and decide a verdict:

`VERIFIED` · `FALSE` · `DISPUTED` · `MISLEADING_CONTEXT` · `UNVERIFIABLE`

A Chrome MV3 extension shows the verdicts and a live trace of what the agents did.

This is version 2.0.0, a rebuild of v1 (the fixed pipeline in the repo root) as a
tool-calling agent system. It lives entirely in `agentic/`.

## Architecture in 60 seconds

```
 Chrome extension (sidebar)
        │  POST /api/verify/stream  (SSE: live trace events, then the result)
        ▼
 FastAPI service ── origin check · body limit · rate limit · cache · run gate
        │
        ▼
 Orchestrator (deterministic Python; decides the order, never the verdict)
   intake: clean text, language gate ........................... det
   ClaimExtractor ──► claims (literal core + implied conclusion)  agent
   per claim, in parallel:
     seed searches (direct / official / counter) ............... det
     Researcher ──► web_search, fetch_page, lookup_credibility    agent
     page windows, credibility filter, cap ..................... det
     EvidenceAnalyst ──► stance, core stance, quote, context gap  agent
     composite score, top-5, opposing slot, conflict gate ...... det
     ConflictAuditor (only if credible sources disagree)         agent
   CrossClaimAuditor (only if ≥ 2 claims with sources)           agent
   per claim: metrics + advisory rule + fast path ............. det
     VerdictJudge ──► verdict, or one request for more research   agent
   assembly: VERIFIED floor, calibrated confidence ............. det
        │
        ▼
 runtime/ (one small tool-calling loop for every agent: budgets, forced final turn, trace)
 providers/ (Anthropic · OpenAI-compatible: Groq/OpenAI/OpenRouter/Ollama · scripted · cassette)
 search/ (Serper → Tavily → Brave fallback, snapshot record/replay, SSRF-guarded fetcher)
```

Agents choose what to search and how to read the evidence. Code computes everything that must
not depend on a model: credibility, recency, scores, source selection, metrics, the advisory
rule, the VERIFIED floor and confidence. The judge decides the verdict; code checks it against
hard rules and may only downgrade a weak VERIFIED to UNVERIFIABLE.

Full guide: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). Contract: [docs/DESIGN.md](docs/DESIGN.md).

## How v2 differs from v1

| | v1 | v2 |
|---|---|---|
| Research | Fixed queries, one pass | Researcher agent plans searches; counter-evidence search mandatory; context search mandatory when cues fire; judge can ask for one more round |
| MISLEADING_CONTEXT | One stance per source, binary context flag (2/6 on the golden set) | Literal core vs implied conclusion, two stances per source, graded and grounded context gap, judge rules that enforce it |
| Conflicts | Arbiter overrules the judge after the fact | ConflictAuditor adjudicates (with search) before the judge |
| Measurement | Single live runs, ±8-12 pp noise | Snapshot record/replay, frozen evidence bundles, N-run statistics, contamination guard |
| Transparency | Result only | Live SSE trace of every search, page, agent and decision |
| LLM | Gemini / Groq free tiers | Anthropic by default (Haiku 5.5 + Sonnet 5.5), any OpenAI-compatible endpoint |

Kept from v1: the five verdicts, Option-2 judge with the VERIFIED floor, deterministic
credibility, distinct error flags, the error envelope, privacy rules, cache and rate limit.
Every lesson and its v2 answer: [docs/LEARNINGS.md](docs/LEARNINGS.md).

## Features

- Six tool-calling agents on a minimal in-house runtime (no agent framework).
- Deterministic guardrails: credibility tiers, recency, composite score, top-5 with a reserved
  opposing slot, advisory rule, fast path, VERIFIED floor, calibrated confidence.
- Validated outputs: verbatim spans and quotes are checked against the text; source ids must
  exist; verdict and basis must agree; consistency rules C1-C6 correct the judge.
- Per-request budgets: LLM calls, tokens, deadline; per-agent turn and tool caps.
- Failure isolation: every failure has one error flag or degradation; other claims continue.
- Search fallback chain (Serper → Tavily → Brave) with partial results.
- SSRF-safe page fetching with DNS pinning and bounded decompression.
- Prompt-injection hardening: untrusted text in tags, forged tags neutralised, id-only fetches.
- Privacy: no user text, queries, URLs, IPs or keys in logs.
- Streaming API with a live agent trace; JSON API; result cache with in-flight dedup.
- Prometheus metrics, readiness checks with actionable reasons, prod startup guards.
- Eval harness: N runs, four snapshot levels, per-class and confusion reports, flip rate,
  cost and latency, keep-rule comparison, contamination guard.
- Offline demo with no keys: all five verdicts, re-research and conflicts.
- Chrome MV3 extension: no host permissions, live trace panel, options page.

## Quick start

Requires Python 3.11+ (3.12 in Docker) and, for the extension, Node 20. Run everything from
`agentic/`.

### Install

```powershell
# PowerShell
cd agentic
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
```

```bash
# Git Bash on Windows (use .venv/bin/python on Linux/macOS)
cd agentic
python -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev]"
```

### Offline demo (no keys)

```powershell
# PowerShell
$env:LLM_PROVIDER_FAST = "scripted"; $env:LLM_PROVIDER_SMART = "scripted"
$env:SCRIPTED_FIXTURE_PATH = "eval_data/demo/script.json"
$env:SNAPSHOT_MODE = "replay"; $env:SNAPSHOT_SET = "demo"
.venv\Scripts\python -m claimtrace_agent
```

```bash
# Git Bash / POSIX
LLM_PROVIDER_FAST=scripted LLM_PROVIDER_SMART=scripted \
SCRIPTED_FIXTURE_PATH=eval_data/demo/script.json SNAPSHOT_MODE=replay SNAPSHOT_SET=demo \
.venv/Scripts/python -m claimtrace_agent
```

In another terminal:

```bash
curl http://localhost:8000/ready
curl -s -X POST http://localhost:8000/api/verify -H "Content-Type: application/json" \
  -d '{"highlighted_text":"Lake Q in Country Z is the deepest freshwater lake in the region.","source_url":"https://example.org/demo"}'
```

The demo only knows the texts in `eval_data/demo/demo_texts.json`; anything else returns
`no_claims`. The first text returns all five verdicts.

### Live

```bash
cp .env.example .env          # PowerShell: Copy-Item .env.example .env
# edit .env: ANTHROPIC_API_KEY and SERPER_API_KEY (leave TAVILY/BRAVE empty if unused)
.venv/Scripts/python scripts/smoke_live.py     # exit 0 = ready
.venv/Scripts/python -m claimtrace_agent
```

Step-by-step: [docs/SETUP_KEYS.md](docs/SETUP_KEYS.md). Then measure accuracy:
[docs/EVAL_PLAYBOOK.md](docs/EVAL_PLAYBOOK.md).

### Extension

```bash
cd extension
npm ci
npm run build
```

Load `extension/dist` as an unpacked extension in `chrome://extensions`, then set
`ALLOWED_EXTENSION_ORIGIN=chrome-extension://<extension id>` in `.env` and restart the server.
Details: [docs/RUNBOOK.md](docs/RUNBOOK.md) section 3.

## Deploying to Render

`agentic/render.yaml` describes this service (Docker runtime, root directory `agentic`, health
check `/ready`). **The `render.yaml` at the repo root is the v1 service**, so a Blueprint created
with the default file path deploys v1. Either set the Blueprint file path to
`agentic/render.yaml` when you create the Blueprint, or create a Web Service by hand with root
directory `agentic/` and the Docker runtime. Secrets, prod guards and the exact settings:
[docs/RUNBOOK.md](docs/RUNBOOK.md) section 4.

## Repo map

```
agentic/
├─ src/claimtrace_agent/
│  ├─ agents/        the six agents (spec, terminal tool, run_* function)
│  ├─ prompts/       system prompts and task renderers; PROMPT_VERSION
│  ├─ runtime/       agent loop, tools, budgets, strict schemas
│  ├─ providers/     Anthropic, OpenAI-compatible, scripted, cassette; rate limits, registry
│  ├─ orchestrator/  run_verification, per-claim flow, verdict assembly
│  ├─ deterministic/ credibility, recency, scoring, selection, metrics, rules, text, URLs
│  ├─ tools/         web_search, fetch_page, lookup_source_credibility
│  ├─ evidence/      per-claim evidence ledger
│  ├─ search/        Serper/Tavily/Brave, fallback service, snapshots, page fetcher
│  ├─ service/       FastAPI app, routes, SSE, middleware, cache, rate limit, metrics
│  ├─ eval/          eval CLI, runner, statistics, reports, compare, bundle freeze
│  ├─ models/        pydantic models and enums
│  └─ config.py, tracing.py, logging_setup.py, pricing.py, errors.py
├─ scripts/          smoke_live.py, build_demo.py
├─ extension/        Chrome MV3 extension (React 18 + TypeScript + Vite)
├─ eval_data/        golden sets, snapshot sets, demo data, cassettes
├─ tests/            unit, integration, contract, security, offline end-to-end
├─ docs/             design, guides, audits, amendments
├─ Dockerfile, render.yaml, pyproject.toml, .importlinter, .env.example
```

Every file: [docs/CODEMAP.md](docs/CODEMAP.md).

## Tests and quality gates

The same gates run in CI (`.github/workflows/agentic-ci.yml` at the repo root, Python 3.11 and
3.12, Node 20). Everything is offline: no keys, no network.

```bash
ruff check src tests scripts
ruff format --check src tests scripts
mypy src
lint-imports --config .importlinter
python -m pytest tests -q
```

```bash
cd extension
npm ci
npx tsc --noEmit
npm run lint
npm test
npm run build
```

Use the venv's tools (`.venv/Scripts/ruff`, `.venv\Scripts\mypy`, …) if they are not on PATH.
Current state: 774 pytest tests and 123 vitest tests pass; ruff, mypy (strict) and 5
import-linter contracts are clean.

Useful subsets: `pytest tests/unit -q`, `pytest tests/integration -q`,
`pytest tests/unit/eval -q`, `pytest -m "not slow" -q`.

## Documentation

| Doc | For |
|---|---|
| [docs/SETUP_KEYS.md](docs/SETUP_KEYS.md) | Getting keys, writing `.env`, running the smoke test, troubleshooting |
| [docs/EVAL_PLAYBOOK.md](docs/EVAL_PLAYBOOK.md) | First live eval, reading reports, contamination rules, hypotheses |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | How the system works, agent by agent |
| [docs/RUNBOOK.md](docs/RUNBOOK.md) | Running locally, deploying to Render, observability, common issues |
| [docs/CODEMAP.md](docs/CODEMAP.md) | One line per source file |
| [docs/DESIGN.md](docs/DESIGN.md) | The authoritative specification (contracts, formulas, defaults, test IDs) |
| [docs/LEARNINGS.md](docs/LEARNINGS.md) | Lessons from v1 and how v2 applies them |
| [docs/BUILD_PLAN.md](docs/BUILD_PLAN.md) | How the build was split into work packages |
| [docs/audit/](docs/audit/) | Security, correctness and agent-design audits, with resolutions |
| [docs/amendments/](docs/amendments/) | Per-work-package amendment history (folded into DESIGN §0) |
| [eval_data/golden/README.md](eval_data/golden/README.md) | Golden set schema and growth procedure |
| [eval_data/snapshots/README.md](eval_data/snapshots/README.md) | Snapshot set layout |
| [CHANGELOG.md](CHANGELOG.md) | Release notes |

## Status

**Verified offline** (tests, scripted providers, recorded snapshots):

- The full pipeline, all six agents, every failure-matrix row, the service API and SSE stream,
  the extension, and the eval harness (run, report, compare, freeze and replay).
- The offline demo serves all five verdicts.
- Three audits (security, correctness, agent design) and a remediation pass: 40 of 44 findings
  fixed, 1 partly fixed, 3 deferred (see [CHANGELOG.md](CHANGELOG.md)).

**Not yet validated live** (no keys were available during the build):

- **F-01: strict tool schemas against the real Anthropic API.** The schemas were rewritten to
  avoid keywords strict mode does not support, but no real call has accepted them yet. The
  first `scripts/smoke_live.py` run checks this.
- **Cost and latency.** The ≈ $0.14 per claim (Sonnet) figure and the timeout defaults are
  estimates (DESIGN §5.6, audit F-06). Measure them with the smoke test and a pilot eval.
- **Accuracy, and MISLEADING_CONTEXT in particular.** The MISLEADING redesign and the
  F-02/F-03/F-04 fixes have never been measured on the golden set. There is no v2 accuracy
  number yet; v1's 76% came from a different pipeline.
