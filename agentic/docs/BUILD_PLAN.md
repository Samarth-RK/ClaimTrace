# ClaimTrace Agentic: build plan

> Companion to `DESIGN.md` (the authoritative contract) and `LEARNINGS.md`. This file splits
> the build into work packages (WPs) with **strict file ownership**: every file in `agentic/`
> has exactly one owner. A WP never edits a file it does not own. If a contract in
> `DESIGN.md` is wrong or missing, the WP stops, records the gap in its hand-off notes, and
> the planner amends `DESIGN.md` §0 before anyone works around the gap.

## 1. Sequencing

```
            ┌──────────── WP2 deterministic + search + tools ────────────┐
            │                                                              │
WP1 core ───┼──── WP3 agents + prompts + orchestrator (needs WP2 to pass) ─┼──► WP7 integration,
 (alone)    ├──── WP4 service (fake runner until WP3 lands) ───────────────┤    hardening, CI,
            ├──── WP5 extension (API contract only) ───────────────────────┤    demo, README
            └──── WP6 eval + golden port (fake runner until WP3 lands) ────┘
```

1. **Phase A: WP1 alone.** No other WP starts until WP1's acceptance gate is green. Its
   models, runtime, provider protocol and config are the shared foundation.
2. **Phase B: WP2–WP6 in parallel.** Each WP codes against the signatures in `DESIGN.md`:
   - WP3 imports WP2 modules by their DESIGN paths. WP3's unit tests for agents use
     ScriptedProvider and may run before WP2 merges only where they need no WP2 code; its
     integration tests (`IT-ORC-*`) are gated on WP2 having merged.
   - WP4 and WP6 test against an injected fake runner (DESIGN §14.8, §13.4). Their
     real-pipeline checks move to WP7.
   - WP5 depends only on the JSON contract (§7.3–7.5, §14).
3. **Phase C: WP7.** It starts once WP2–WP6 have merged. It wires and proves the full system
   offline and owns everything cross-cutting.

Merge order inside phase B is WP2 → WP3, then WP4, WP5 and WP6 in any order. A WP is "merged"
when its gate (its §2 acceptance criteria and verify commands) passes on top of the current tree.

## 2. Global rules for every WP

- Python ≥ 3.11 syntax only (no 3.12-only features such as `type X = …` statements).
- `mypy --strict` clean and `ruff` clean on owned files.
- Each function carries a `# DESIGN §x.y` reference comment. Where logic is ported from v1, it
  also carries the v1 path (`C:\Claude\ClaimTrace\app\…`, read-only).
- No network in tests (DESIGN §18 global rules). No secrets in files. Never log user text
  (DESIGN §16.1).
- Imports respect `.importlinter` (DESIGN §19). Consumers import full module paths (subpackage
  `__init__.py` files are docstring-only, owned by WP1).
- Test IDs from DESIGN §18 are binding. Each test function name starts with its lower-cased ID.
  Extra tests are welcome.
- Venv: `agentic/.venv`. Install: `python -m pip install -e ".[dev]"` from `agentic/`.
- **Do not commit** unless the user asks. Do not touch anything outside `agentic/`.

## 3. Work packages

### WP1: Core (models, config, runtime, providers, tracing, logging)

**Owns:**
- `pyproject.toml`, `.env.example`, `.importlinter`, `.gitignore`
- `src/claimtrace_agent/__init__.py`, `config.py`, `errors.py`, `logging_setup.py`,
  `tracing.py`, `pricing.py`
- `src/claimtrace_agent/models/{__init__,common,llm,trace,domain,api}.py`
- `src/claimtrace_agent/runtime/{__init__,schema,tool,agent,budget,loop}.py`
- `src/claimtrace_agent/providers/{__init__,base,ratelimit,anthropic_provider,openai_compat_provider,scripted,cassette,registry}.py`
- **Every other subpackage `__init__.py`**, docstring-only:
  `deterministic/`, `evidence/`, `search/`, `tools/`, `prompts/`, `agents/`, `orchestrator/`,
  `service/`, `eval/`
- `tests/conftest.py` (shared fixtures: `settings_factory`, `scripted_provider`, `fixed_now`,
  `trace_emitter`, `load_fixture`), `tests/unit/core/**`, `tests/fixtures/schema/**`

**Provides** (exact signatures in DESIGN):
- every model in §7;
- `Settings`, `get_settings`, `settings_fingerprint`, `startup_validation` (§15);
- the exceptions in §10.6;
- `TraceEmitter` and `TraceSink` (§6.7);
- `estimate_cost`, `MODEL_PRICES_USD_PER_MTOK` (§4.1);
- `to_tool_schema`, `Tool`, `ToolOutput`, `ToolContext`, `ToolValidationError`, `AgentSpec`,
  `AgentContext`, `AgentResult`, `AgentFailure`, `AgentFailureReason`, `AgentRunStatus`,
  `RequestBudget`, `run_agent`;
- `ChatProvider`, `ProviderCapabilities`, `ProviderError`, `ProviderErrorKind`,
  `AsyncTokenBucket`, `retry_with_backoff`, `AnthropicProvider`, `OpenAICompatProvider`,
  `ScriptedProvider` + `ScriptStep` + `tool_call_response`/`multi_tool_response`/`text_response`,
  `CassetteProvider`, `ProviderRegistry`, `get_registry`, `set_registry`;
- `configure_logging`, `RedactionFilter`, `hash_text`, `salted_hash` (§4.1, §16.1).

**Consumes:** nothing in the package.

**Acceptance:**
- all §18.1 tests pass (UT-MDL-01..07, UT-SCH-01..02, UT-RT-01..18, UT-PRV-01..12,
  UT-TRC-01, UT-CFG-01..06, LOG-02, UT-PRC-01);
- `python -c "import claimtrace_agent.models, claimtrace_agent.runtime, claimtrace_agent.providers.registry"` works;
- `lint-imports` passes on the skeleton (all subpackages exist);
- `.env.example` lists every variable in §15.1 with a placeholder or default, and the four
  profiles from §15.2 as commented blocks.

**Verify:**
```
ruff check src tests && ruff format --check src tests && mypy src && lint-imports --config .importlinter
pytest tests/unit/core -q
```

**Notes:**
- Provider tests inject fake SDK clients (DESIGN §5.4). Never use respx for `anthropic`.
- `run_agent` is the riskiest module. Implement §6.5 literally, including the "every tool_call id
  answered" rule and the append-only history.

---

### WP2: Deterministic logic, evidence ledger, search, tools

**Owns:**
- `src/claimtrace_agent/deterministic/{domains,recency,scoring,selection,metrics,verdict_rules,text,urls}.py`
- `src/claimtrace_agent/evidence/ledger.py`
- `src/claimtrace_agent/search/{base,serper,tavily,brave,service,snapshot,fetch}.py`
- `src/claimtrace_agent/tools/{research,credibility}.py`
- `tests/unit/deterministic/**`, `tests/unit/search/**`, `tests/unit/tools/**`,
  `tests/fixtures/search/**` (backend response JSON, HTML pages)

**Provides:**
- §12 functions and constants, including `DOMAIN_TABLE`, `CredibilityResult`,
  `VERDICT_PRIORITY` and `CREDIBILITY_EXCLUDE_BELOW`;
- `EvidenceLedger`, `ResearchScratch` (§11.2);
- `SearchBackend`, `SerperBackend`, `TavilyBackend`, `BraveBackend`, `SearchService`,
  `build_search_service(settings, http) -> SearchService`, `parse_published_date`,
  `SnapshotStore`, `PageFetcher`, `build_page_fetcher(settings, http) -> PageFetcher`
  (§11, §13.3);
- `make_web_search_tool`, `make_fetch_page_tool`, `make_credibility_tool`,
  `run_seed_searches`, `prefetch_windows`, `WebSearchArgs`, `FetchPageArgs`,
  `CredibilityArgs` (§8.2).

**Consumes:** WP1 models, `config.Settings`, `errors`, `runtime.tool`, `tracing`.

**Acceptance:**
- all §18.2 tests pass;
- `DOMAIN_TABLE` matches v1 `app/utils/domain_tiers.py` exactly (a port test compares entry
  counts and 20 spot values, transcribed into the test);
- `deterministic/` imports no httpx or socket (lint-imports).

**Verify:**
```
ruff check src/claimtrace_agent/{deterministic,evidence,search,tools} tests/unit/{deterministic,search,tools}
mypy src && lint-imports --config .importlinter
pytest tests/unit/deterministic tests/unit/search tests/unit/tools -q
```

**Notes:** port the v1 formulas literally. The only deliberate changes are the ones marked
**CHANGED** in §12. Read each v1 source file before porting it.

---

### WP3: Agents, prompts, orchestrator

**Owns:**
- `src/claimtrace_agent/prompts/{versions,common,extractor,researcher,analyst,conflict_auditor,cross_claim_auditor,judge}.py`
- `src/claimtrace_agent/agents/{env,extractor,researcher,analyst,conflict_auditor,cross_claim_auditor,judge}.py`
- `src/claimtrace_agent/orchestrator/{deps,pipeline,claim_flow,assemble}.py`
- `tests/unit/agents/**`, `tests/integration/orchestrator/**`, `tests/fixtures/scripts/**`
  (ScriptedProvider step files)

**Provides:**
- `AgentEnv`, `tier_for` (§8.0);
- `run_extractor`/`ExtractionOutcome`, `run_researcher`, `run_analyst`, `run_conflict_auditor`,
  `run_cross_claim_auditor`, `run_judge`/`JudgeInput` (§8.1–8.6);
- the `SYSTEM_PROMPT` and `render_task` of each prompt module, and `PROMPT_VERSION`;
- `Deps`, `build_default_deps`, `aclose_deps`, `run_verification` (§10.1);
- `build_trace_summary` (§4.1).

**Consumes:** WP1 (runtime, providers.registry, models, tracing, config, pricing) and WP2
(deterministic, evidence, search types, tools).

**Acceptance:**
- all §18.3 tests pass (UT-EXT, UT-RES, UT-ANA, UT-CA, UT-XC, UT-JDG, UT-PRM, IT-ORC-01..16);
- every agent's `on_failure` returns the default documented in §8;
- no golden-set text appears in any prompt (EV-02 is owned by WP6, but WP3 runs it locally
  before hand-off);
- each prompt module's docstring lists the v1 prompt it was derived from.

**Verify:**
```
ruff check src/claimtrace_agent/{prompts,agents,orchestrator} tests/unit/agents tests/integration/orchestrator
mypy src && lint-imports --config .importlinter
pytest tests/unit/agents tests/integration/orchestrator -q
```

**Notes:**
- Prompts are the label spec. Port v1 wording from `app/agents/*.py` and restructure it per §8,
  using invented examples only.
- Keep `SYSTEM_PROMPT` byte-stable (UT-PRM-01) so prompt caching works.
- `assemble.py` holds all ClaimVerdict construction, so no other module builds one.

---

### WP4: Service

**Owns:**
- `src/claimtrace_agent/__main__.py`
- `src/claimtrace_agent/service/{app,routes,sse,middleware,ratelimit,concurrency,cache,metrics,errors}.py`
- `Dockerfile`, `render.yaml`
- `tests/contract/**`, `tests/security/**`, `tests/unit/service/**`,
  `tests/fixtures/contract/**` (including `models_fields.json` and its generator script
  `tests/fixtures/contract/gen_models_fields.py`)

**Provides:**
- `create_app` (§14.8) and the module-level `app`;
- `main()` (uvicorn on `$PORT`);
- the endpoints in §14.1–14.5;
- `ResultCache`, `RateLimiter`, `RunGate`;
- `record_run(result, events)`;
- the error map.

**Consumes:**
- WP1: models, config, tracing, logging_setup, errors.
- WP3: `Deps`, `build_default_deps` and `run_verification`, used only as **defaults**. Tests
  inject a fake runner and fake deps.
- WP2: `normalize_host` and `normalize_for_match` for the cache key.

**Acceptance:**
- all §18.4 tests pass (CT-01..14, UT-SVC-01..05, SEC-01..03, LOG-01, LOG-03, LOG-04);
- LOG-01 runs against the fake runner here, and WP7 re-runs it against the real pipeline;
- the docker image builds locally if docker is available (optional), and
  `python -m claimtrace_agent` starts with the scripted profile.

**Verify:**
```
ruff check src/claimtrace_agent/service tests/contract tests/security tests/unit/service
mypy src && lint-imports --config .importlinter
pytest tests/contract tests/security tests/unit/service -q
```

**Notes:**
- SEC-01 needs WP2's PageFetcher. If WP2 has not merged, mark SEC-01 `xfail(strict=False)` with
  the reason "awaiting WP2", and WP7 removes the mark.
- Never emit FastAPI's default error body (CT-04).

---

### WP5: Chrome extension

**Owns:** everything under `extension/`, including `extension/tests/**` and
`extension/tests/fixtures/trace_stream.json` (hand-written from §7.3 and §14.3).

**Provides:** the MV3 build in `extension/dist/`, which is the sidebar UI of §17.

**Consumes:** the HTTP/SSE contract (§7.3–7.5, §14). It does not import Python code. It may
**read** v1's `C:\Claude\ClaimTrace\extension\` as a porting reference.

**Acceptance:**
- §18.5 tests pass (UT-UI-01..08);
- `tsc --noEmit`, eslint and the build are clean;
- `manifest.json` has no `host_permissions`;
- the trace panel works against the fixture stream in a manual check (`npm run dev` + mock server
  script `extension/scripts/mock-sse.mjs`, owned by WP5).

**Verify:**
```
cd extension && npm ci && npx tsc --noEmit && npx eslint src && npx vitest run && npm run build
```

---

### WP6: Eval harness and golden port

**Owns:**
- `src/claimtrace_agent/eval/{__main__,golden,runner,freeze,stats,report,compare}.py`
- `eval_data/golden/{claims_v1.json,claims_extra.json,README.md}`,
  `eval_data/snapshots/README.md`, `eval_data/cassettes/.gitkeep`
- `tests/unit/eval/**`, `tests/fixtures/eval/**` (DESIGN §0 wp6-a4)

**Provides:**
- the eval CLI (§13.4);
- `load_golden`, `GoldenClaim`;
- `run_eval(..., runner=run_verification)`, with the runner injectable;
- `freeze_bundles` / `load_bundles`;
- the stats, report and compare functions (§13.5–13.6);
- the contamination guard EV-02 (§13.7).

**Consumes:**
- WP1: models, config, providers.cassette.
- WP2: `SnapshotStore`, `normalize_for_match`.
- WP3: `run_verification` and `Deps` as defaults. Tests use a fake runner.
- WP3's prompt modules are read by EV-02. If WP3 has not merged, EV-02 skips with the reason
  "prompts not present", and WP7 makes it mandatory.

**Acceptance:**
- §18.6 tests pass;
- `claims_v1.json` is a faithful port of v1 `tests/golden_set/claims.json`: 25 rows, the class
  counts 6/6/5/4/4, and the `split` field per §13.2;
- report output matches the section order in §13.5.

**Verify:**
```
ruff check src/claimtrace_agent/eval tests/unit/eval && mypy src && lint-imports --config .importlinter
pytest tests/unit/eval -q
python -m claimtrace_agent.eval --help
```

---

### WP7: Integration, hardening, CI, demo, docs

**Owns:**
- `tests/integration/e2e_offline/**`
- `.github/workflows/agentic-ci.yml` at the repository root (DESIGN §0 wp7.9)
- `scripts/build_demo.py`, `scripts/smoke_live.py`
- `README.md`
- `eval_data/demo/**` (scripted-provider demo script, 5-claim demo text, expected results)
- `eval_data/snapshots/demo/**` (search and fetch snapshots for the demo)

**Provides:**
- the offline demo profile (§15.2) that runs with no API keys;
- E2E-01..04;
- the CI workflow (§20.3);
- a README covering setup, profiles, commands, architecture summary and doc links.

**Consumes:** everything, read-only.

**Acceptance:**
- E2E-01..04 pass;
- the full verify suite (§20.2) is green;
- all `xfail` and skip marks that WP4 and WP6 added "awaiting WPx" have been removed by
  asking their owners. WP7 does not edit those files itself: it files the request in its
  hand-off, or the owner WP is re-opened;
- LOG-01 passes against the real pipeline in E2E;
- the demo runs with
  `ENV=dev LLM_PROVIDER_FAST=scripted … python -m claimtrace_agent` and the extension pointed
  at it.

**Verify:**
```
ruff check src tests && ruff format --check src tests && mypy src && lint-imports --config .importlinter
pytest -q
cd extension && npm ci && npx vitest run && npm run build
```

**Hand-off note:** CI lives at the repository root. WP7 was allowed to write
`.github/workflows/agentic-ci.yml` directly (path-filtered to `agentic/**`), so there is no
`agentic/ci/` copy (DESIGN §0 wp7.9).

## 4. File-ownership index (quick lookup)

| Path pattern | Owner |
|---|---|
| `pyproject.toml`, `.env.example`, `.importlinter`, `.gitignore` | WP1 |
| `src/claimtrace_agent/{__init__,config,errors,logging_setup,tracing,pricing}.py` | WP1 |
| `src/claimtrace_agent/{models,runtime,providers}/**` | WP1 |
| `src/claimtrace_agent/*/__init__.py` (all subpackages) | WP1 |
| `src/claimtrace_agent/{deterministic,evidence,search,tools}/*.py` (non-init) | WP2 |
| `src/claimtrace_agent/{prompts,agents,orchestrator}/*.py` (non-init) | WP3 |
| `src/claimtrace_agent/__main__.py`, `service/*.py` (non-init), `Dockerfile`, `render.yaml` | WP4 |
| `extension/**` | WP5 |
| `src/claimtrace_agent/eval/*.py` (non-init), `eval_data/{golden,cassettes}/**`, `eval_data/snapshots/README.md` | WP6 |
| `eval_data/demo/**`, `eval_data/snapshots/demo/**`, `scripts/**`, repo-root `.github/workflows/agentic-ci.yml`, `README.md`, `tests/integration/e2e_offline/**` | WP7 |
| `tests/conftest.py`, `tests/unit/core/**`, `tests/fixtures/schema/**` | WP1 |
| `tests/unit/{deterministic,search,tools}/**`, `tests/fixtures/search/**` | WP2 |
| `tests/unit/agents/**`, `tests/integration/orchestrator/**`, `tests/fixtures/scripts/**` | WP3 |
| `tests/{contract,security,unit/service}/**`, `tests/fixtures/contract/**` | WP4 |
| `tests/unit/eval/**`, `tests/fixtures/eval/**` | WP6 |
| `docs/**` | planner (amendments only) |

A WP may add `conftest.py` files only inside directories it owns. A shared helper needed by
several WPs goes into `tests/conftest.py` via a request to WP1, or is duplicated locally.

## 5. Cross-WP interface checkpoints

| Checkpoint | Producer → consumer | Checked by |
|---|---|---|
| Tool handler contract (`ToolContext.scratch` is a `ResearchScratch`) | WP2 → WP3 | UT-TL-01, IT-ORC-01 |
| `EvidenceLedger.to_bundle` / `dump` / `load` | WP2 → WP3, WP6 | UT-LED-02/03, EV-06 |
| `run_verification` signature and `RequestFailure` | WP3 → WP4, WP6 | CT-01 (fake), E2E-01 (real) |
| Trace event payload shapes (§7.3) | WP1/WP3 → WP4, WP5 | UT-RT-18, CT-11, E2E-02 |
| `VerificationResult` JSON | WP1 → WP4, WP5 | UT-MDL-06, CT-13 |
| `settings_fingerprint` | WP1 → WP4, WP6 | UT-CFG-06, CT-14 |

## 6. Definition of done (whole project)
- §20.2 is green locally and in CI.
- The offline demo works end to end (API, then SSE, then extension).
- `python -m claimtrace_agent.eval run --set claims_v1 --runs 3 --snapshot record` works with
  real keys. This step is manual and not required in CI. It produces a report with every §13.5
  section, and the first level-1 snapshot set is recorded for future comparisons.
- `DESIGN.md` §0 lists every contract amendment made during the build.
