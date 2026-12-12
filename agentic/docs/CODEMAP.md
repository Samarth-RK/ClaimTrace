# Code map

One line per source file under `src/`, `scripts/` and `extension/src/`. "§" refers to
[DESIGN.md](DESIGN.md). Tests mirror this layout under `tests/` (Python) and
`extension/tests/` (vitest). Keep this file updated when a file is added or changes role.

## `src/claimtrace_agent/`

| File | What it is | DESIGN |
|---|---|---|
| `__init__.py` | Package marker, `__version__ = "2.0.0"` | §4 |
| `__main__.py` | `python -m claimtrace_agent`: prints config problems, runs uvicorn on `$PORT` | §20.4, §15.3 |
| `config.py` | `Settings` (env + `.env`), `get_settings`, `settings_fingerprint`, `startup_validation` | §15 |
| `errors.py` | Exception hierarchy (`ConfigError`, `SearchError`, `AllBackendsFailed`, `SnapshotMiss`, `FetchBlocked`) | §10.6 |
| `logging_setup.py` | JSON logging, redaction filter, `scrub_text` (secrets, URLs, validated IPs; wp8.5) | §16.1 |
| `pricing.py` | Per-model USD prices, `estimate_cost`; unknown models cost 0 | §4.1 |
| `tracing.py` | `TraceEmitter`, `TraceSink`, `TraceCollector`: the only path for trace events | §6.7 |

### `models/`

| File | What it is | DESIGN |
|---|---|---|
| `models/__init__.py` | Re-exports every public model | §7 |
| `models/common.py` | Enums: verdicts, bases, stances, error flags, degradations, request error codes, stages | §7.1 |
| `models/llm.py` | Provider-neutral chat request/response, tool specs, usage | §7.2 |
| `models/trace.py` | `TraceEvent`, event payloads, `TraceSummary` | §7.3 |
| `models/domain.py` | `Claim`, `SourceRecord`, `EvidenceBundle`, `ScoredSource`, `ClaimVerdict`, `VerificationResult`, … | §7.4 |
| `models/api.py` | `VerifyRequest`, `ErrorEnvelope`, health/ready responses | §7.5 |

### `runtime/` (agent loop)

| File | What it is | DESIGN |
|---|---|---|
| `runtime/__init__.py` | Re-exports the runtime API | §6 |
| `runtime/schema.py` | Pydantic model → strict JSON Schema for tools (unsupported keywords moved to descriptions) | §6.2 |
| `runtime/tool.py` | `Tool`, `ToolContext`, `ToolOutput`, `ToolValidationError` | §6.2 |
| `runtime/agent.py` | `AgentSpec`, `AgentContext`, `AgentResult`, `AgentFailure` | §6.3 |
| `runtime/budget.py` | `RequestBudget`: call, token and deadline budget shared by a request | §6.4 |
| `runtime/loop.py` | `run_agent`: the tool-calling loop, forcing, nudges, failure mapping | §6.5, §6.6 |

### `providers/` (LLM access)

| File | What it is | DESIGN |
|---|---|---|
| `providers/__init__.py` | Package marker | §5 |
| `providers/base.py` | `ChatProvider` protocol, capabilities, `ProviderError` | §5.1 |
| `providers/ratelimit.py` | RPM token bucket, `retry_with_backoff`, `ProviderLimiter` | §5.6 |
| `providers/anthropic_provider.py` | Anthropic Messages API; the only module importing `anthropic` | §5.4 |
| `providers/openai_compat_provider.py` | Groq/OpenAI/OpenRouter/Ollama; the only module importing `openai` | §5.5 |
| `providers/scripted.py` | `ScriptedProvider` and `DemoScriptedProvider` for tests and the offline demo | §5.7 |
| `providers/cassette.py` | `CassetteProvider`: exact LLM record/replay (eval level 3) | §5.8 |
| `providers/registry.py` | `ProviderRegistry`: one provider per tier per process, plus one per `AGENT_MODEL_*` override (wp8.3) | §5.3, §5.6 |

### `agents/` and `prompts/`

| File | What it is | DESIGN |
|---|---|---|
| `agents/__init__.py` | Package marker | §8 |
| `agents/env.py` | `AgentEnv`, `tier_for`, run-summary helper | §8.0 |
| `agents/extractor.py` | ClaimExtractor: spec, `submit_claims`, `run_extractor` | §8.1 |
| `agents/researcher.py` | Researcher: spec, `submit_evidence`, `run_researcher` | §8.2 |
| `agents/analyst.py` | EvidenceAnalyst: spec, `submit_assessment`, `run_analyst` | §8.3, §9 |
| `agents/conflict_auditor.py` | ConflictAuditor: spec, `submit_conflict_audit`, `run_conflict_auditor` | §8.4 |
| `agents/cross_claim_auditor.py` | CrossClaimAuditor: spec, `submit_cross_conflicts`, `run_cross_claim_auditor` | §8.5 |
| `agents/judge.py` | VerdictJudge: spec, `submit_verdict` (H1-H4, C1-C6), `request_more_research`, `run_judge` | §8.6 |
| `prompts/__init__.py` | Package marker | §8 |
| `prompts/versions.py` | `PROMPT_VERSION` (`p2.1.0`) | §8.0 |
| `prompts/common.py` | Shared preamble, untrusted-data delimiters, render helpers | §8.0 |
| `prompts/extractor.py` | ClaimExtractor system prompt and task | §8.1 |
| `prompts/researcher.py` | Researcher system prompt and task | §8.2 |
| `prompts/analyst.py` | EvidenceAnalyst system prompt and task | §8.3 |
| `prompts/conflict_auditor.py` | ConflictAuditor system prompt and task | §8.4 |
| `prompts/cross_claim_auditor.py` | CrossClaimAuditor system prompt and task | §8.5 |
| `prompts/judge.py` | VerdictJudge system prompt and task: the de-facto label spec | §8.6, §9 |

### `tools/`, `evidence/`, `search/`

| File | What it is | DESIGN |
|---|---|---|
| `tools/__init__.py` | Package marker | §8.2 |
| `tools/research.py` | `web_search`, `fetch_page` tools; seed searches; prefetch of windows | §8.2, §11.3, §11.4 |
| `tools/credibility.py` | `lookup_source_credibility` tool (read-only, deterministic) | §8.2 |
| `evidence/__init__.py` | Package marker | §11.2 |
| `evidence/ledger.py` | `EvidenceLedger` (source ids S1…, dedup, query records), `ResearchScratch` | §11.2 |
| `search/__init__.py` | Package marker | §11 |
| `search/base.py` | `SearchBackend` protocol, result post-processing | §11.1 |
| `search/serper.py` | Serper backend | §11.1 |
| `search/tavily.py` | Tavily backend | §11.1 |
| `search/brave.py` | Brave backend | §11.1 |
| `search/service.py` | `SearchService`: fallback chain + snapshot record/replay | §11.1, §13.3 |
| `search/snapshot.py` | `SnapshotStore`: level-1 search and fetch snapshots | §13.3 |
| `search/fetch.py` | `PageFetcher`: SSRF guard, DNS pinning, bounded decompression, page window | §11.4 |

### `deterministic/` (no I/O, no LLM)

| File | What it is | DESIGN |
|---|---|---|
| `deterministic/__init__.py` | Package marker | §12 |
| `deterministic/domains.py` | Host normalisation and credibility resolver | §12.1 |
| `deterministic/recency.py` | Recency score | §12.2 |
| `deterministic/scoring.py` | Composite score, `build_scored_sources` | §12.3 |
| `deterministic/selection.py` | Credibility filter, cap, top-5, opposing slot | §12.6 |
| `deterministic/metrics.py` | `EvidenceMetrics`, core scores, context risk, conflict gate | §12.4, §9 |
| `deterministic/verdict_rules.py` | Advisory rule, fast path, VERIFIED floor, calibrated confidence, basis | §12.5, §9.3 |
| `deterministic/text.py` | HTML strip, language gate, cleaning, matching, windows, context cues, tag neutralising | §12.7 |
| `deterministic/urls.py` | Canonicalisation, tracking strip, SSRF checks | §12.8 |

### `orchestrator/`

| File | What it is | DESIGN |
|---|---|---|
| `orchestrator/__init__.py` | Package marker | §10 |
| `orchestrator/deps.py` | `Deps`, `build_default_deps`, `aclose_deps`, research-tool injection | §10.1 |
| `orchestrator/pipeline.py` | `run_verification`: the deterministic supervisor (T0-T7) | §10.1, §10.2 |
| `orchestrator/claim_flow.py` | Per-claim flow: research → fetch → filter → analyse → score → audit; re-research | §10.2, §10.3 |
| `orchestrator/assemble.py` | Verdict assembly, reasoning chain, `TraceSummary` | §10.4 |

### `service/`

| File | What it is | DESIGN |
|---|---|---|
| `service/__init__.py` | Package marker | §14 |
| `service/app.py` | `create_app` factory (logging, startup validation, CORS, lifespan); lazy module-level `app` | §14.8 |
| `service/routes.py` | `/api/verify`, `/api/verify/stream`, `/health`, `/ready`, `/metrics` | §14.1-§14.5 |
| `service/sse.py` | SSE encoder, bounded trace queue, stream runner | §14.3 |
| `service/middleware.py` | Request id, origin check, last-resort error envelope | §14.1, §14.4 |
| `service/ratelimit.py` | Per-IP sliding-window limiter, trusted-proxy client IP | §14.7 |
| `service/concurrency.py` | Run gate (semaphore + queue timeout) | §14.7 |
| `service/cache.py` | Result cache, negative entries, in-flight dedup | §14.6 |
| `service/metrics.py` | Prometheus registry and `record_run` | §16.2 |
| `service/errors.py` | Error code → (status, detail) map and handlers | §14.4 |

### `eval/`

| File | What it is | DESIGN |
|---|---|---|
| `eval/__init__.py` | Package marker | §13 |
| `eval/__main__.py` | CLI: `run`, `report`, `compare`, `snapshot verify`, `golden stats/contamination`; ASCII-safe console output (wp8.1), `--resume` restores recorded options (wp8.2) | §13.4 |
| `eval/golden.py` | `GoldenClaim`, `load_golden`, splits, contamination guard | §13.2, §13.7 |
| `eval/runner.py` | `run_eval`: N runs × claims, resume, abort on repeated failures | §13.4 |
| `eval/freeze.py` | Evidence-bundle freeze/replay (level 2), snapshot-set verification | §13.3 |
| `eval/stats.py` | Accuracy mean/std, per class, confusion, flip rate, cost, latency | §13.5 |
| `eval/report.py` | `report.md` / `report.json`, history append, 5-part recap | §13.5 |
| `eval/compare.py` | Run comparison and keep-rule | §13.6 |

## `scripts/`

| File | What it is | DESIGN |
|---|---|---|
| `scripts/smoke_live.py` | Live-key smoke test: config, one call per model (incl. `AGENT_MODEL_*`), one query per backend; placeholder keys SKIPPED (wp8.4), one verification | §15.2, §0 wp7.8 |
| `scripts/build_demo.py` | Generates the offline demo (script, snapshots, texts, golden) under `eval_data/` | §0 wp7.7, §18.7 |

## `extension/src/`

| File | What it is | DESIGN |
|---|---|---|
| `background.ts` | MV3 service worker: context menu, toolbar action, request stash | §17.1 |
| `backgroundRouter.ts` | Background routing logic without chrome globals (testable) | §17.1 |
| `content.ts` | Selection capture, request stash under a nonce, sidebar iframe in a closed shadow root, Esc | §17.1 |
| `selection.ts` | Selection rules (20-2000 chars), origin + path of the page | §17.1 |
| `messages.ts` | Message types between background, content script and sidebar | §17.1 |
| `config.ts` | Backend URL resolution (Options → `VITE_API_BASE` → localhost), loopback-only http | §17.1 |
| `options/index.html`, `options/main.tsx` | Options page entry | §17.1 |
| `options/OptionsPage.tsx` | Backend URL override with a `/health` probe | §17.1 |
| `options/options.css` | Options page styles | §17.1 |
| `sidebar/index.html`, `sidebar/main.tsx` | Sidebar entry | §17.1 |
| `sidebar/App.tsx` | Sidebar app: handshake, stream, results, error states | §17 |
| `sidebar/api.ts` | `verifyStream` / `verifyJson` client with JSON fallback | §14.2-§14.4, §17.1 |
| `sidebar/sse.ts` | Fetch-based SSE parser | §14.3, §17.1 |
| `sidebar/types.ts` | TypeScript mirror of the wire models | §7, §14 |
| `sidebar/traceReducer.ts` | Pure reducer: trace events → per-claim lanes | §17.2 |
| `sidebar/resultState.ts` | User-facing error text, all-claims-failed message, summary | §14.4, §17.3 |
| `sidebar/styles.css` | Sidebar styles | §17.3 |
| `sidebar/components/AgentTracePanel.tsx` | Live trace panel | §17.2 |
| `sidebar/components/VerdictCard.tsx` | Claim card: verdict, basis, rule badge, floor note, reasoning, details | §17.1 |
| `sidebar/components/VerdictPill.tsx` | Verdict colour with a text label | §17.3 |
| `sidebar/components/SourceList.tsx` | Sources by stance, tier, core stance, quote | §7.4, §17.1 |
| `sidebar/components/ContextGap.tsx` | Graded context gap, literal vs implied quotes | §9, §17.1 |
| `sidebar/components/ConflictNote.tsx` | Intra-claim conflict and arbiter note; cross-claim banner | §8.4, §8.5 |
| `sidebar/components/ErrorBanner.tsx` | Request-level error with optional Retry | §17.3 |
| `sidebar/components/FallbackProgress.tsx` | Staged progress when the stream is unavailable | §17.2 |
| `sidebar/components/labels.ts` | Display labels for enum values | §7.1 |
