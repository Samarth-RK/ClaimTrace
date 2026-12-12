# Architecture guide

A readable tour of ClaimTrace Agentic. [DESIGN.md](DESIGN.md) is the exhaustive contract
(names, formulas, defaults, test IDs); this guide explains how the parts fit and links to
the DESIGN section for each detail. If the two disagree, DESIGN wins.

## 1. The big picture

A user highlights text in Chrome. The extension sends it to a FastAPI service. A
**deterministic Python orchestrator** runs six **LLM agents** in a fixed order. Each agent is
a small tool-calling loop that ends when the model calls its `submit_*` tool. Between the
agents, plain Python code does everything that must not depend on a model: credibility,
recency, scoring, source selection, metrics, the advisory rule, the VERIFIED floor and
confidence calibration. The result is one verdict per claim:

`VERIFIED`, `FALSE`, `DISPUTED`, `MISLEADING_CONTEXT` or `UNVERIFIABLE`.

The model decides the verdict (Option 2, LEARNINGS L-08). Code checks and bounds it.

```
 Chrome extension ──POST /api/verify/stream (SSE)──►  service/  (origin, rate limit, cache, run gate)
                                                          │
                                                          ▼
                              orchestrator/pipeline.py :: run_verification()
   intake (det) ─► ClaimExtractor ─► per claim, in parallel:
        seed searches (det) ─► Researcher ─► fetch pages (det) ─► filter + cap (det)
        ─► EvidenceAnalyst ─► score + top-5 (det) ─► conflict gate (det) ─► [ConflictAuditor]
   barrier ─► [CrossClaimAuditor]
   per claim: metrics + advisory (det) ─► fast path? ─► VerdictJudge ─(once)─► re-research ─► judge
   assembly (det): VERIFIED floor, calibrated confidence, reasoning chain ─► VerificationResult
```

`det` = deterministic code, no LLM. DESIGN §2.1 has the full component diagram and §2.2 the
types that flow between stages.

## 2. The agent runtime

Every agent runs on one small loop, `runtime/loop.py::run_agent` (DESIGN §6.5). No agent
framework is used.

- An agent is an `AgentSpec`: system prompt, tools, one terminal tool (`final_tool`), turn and
  tool-call caps, a timeout, an output token limit and an `on_failure` default (DESIGN §6.3).
- A **tool** is a typed async function. Its arguments are a pydantic model; the JSON Schema the
  model sees is generated from it in strict form (DESIGN §6.2). Constraints strict mode does
  not support are moved into the description and still enforced by pydantic (AUDIT-AGT-F-01).
- A **terminal tool** (`submit_claims`, `submit_evidence`, `submit_assessment`, …) validates
  the model's answer in code. Valid → the loop ends and the payload is the agent's output.
  Invalid → the model gets an error result that says exactly what was wrong, and tries again.

One turn of the loop:

1. Reserve an LLM call from the request budget. No budget → the agent fails with
   `budget_exhausted`.
2. Call the provider with the full, append-only history and the same tool list every turn
   (stable prefix for prompt caching).
3. If the reply calls a terminal tool and it validates, return it.
4. Otherwise run the non-terminal tool calls (concurrently, capped) and append every result.
5. A reply with no tool call gets a nudge. A reply cut off at the output limit is not executed;
   the cap rises once by 1.5× (AUDIT-AGT-F-10).

On the last allowed turn (turn cap, tool cap, too many nudges, or budget near exhaustion) the
loop **forces** the final tool: with a forced `tool_choice` where the model supports it, or
with an appended "call `<tool>` now" instruction where it does not (Sonnet 5.5 and Opus 5.5
reject forced tool choice; DESIGN D-11). Some validation rules relax on the final turn: the
agent drops or neutralises bad items instead of failing (DESIGN §0 wp3-a4).

`run_agent` never raises (except on cancellation). Every failure becomes an `AgentFailure`
with a reason, which maps to exactly one error flag (DESIGN §6.6). The agent's `on_failure`
returns a conservative default, often a partial result.

Every step emits a **trace event** (`agent_started`, `llm_call`, `tool_call`, `tool_result`,
`validation_error`, `agent_finished`, …) through `tracing.py::TraceEmitter` (DESIGN §6.7,
§7.3). A timed-out or cancelled agent still closes all of its events (AUDIT-COR-M-2).

## 3. The six agents

| Agent | Default tier | Tools | Output |
|---|---|---|---|
| ClaimExtractor | smart | `submit_claims` | ≤ 6 claims |
| Researcher | fast | `web_search`, `fetch_page`, `lookup_source_credibility`, `submit_evidence` | evidence bundle |
| EvidenceAnalyst | smart | `submit_assessment` | stance + core stance + quote per source, one context assessment |
| ConflictAuditor | smart | `web_search`, `fetch_page`, `submit_conflict_audit` | intra-claim conflict result |
| CrossClaimAuditor | fast | `submit_cross_conflicts` | conflicting source pairs across claims |
| VerdictJudge | smart | `submit_verdict`, `request_more_research` | verdict or a research request |

Tiers map to `LLM_MODEL_FAST` (default `claude-haiku-5-5`) and `LLM_MODEL_SMART` (default
`claude-sonnet-5-5`). Every agent's tier is configurable with `AGENT_TIER_*`, and one agent can get a model of its own with `AGENT_MODEL_<AGENT>` (wp8.3).

### ClaimExtractor (DESIGN §8.1)

- **Job:** split the cleaned text into standalone, checkable claims. For each claim it gives a
  type, a `verbatim_span` copied from the text, a `literal_core` (the checkable fact),
  an optional `implied_conclusion` (what the text draws from the fact) and a checkability hint.
  Overstated or cherry-picked claims are split into a narrow true core and the overstated
  conclusion (§9.2).
- **Guardrails:** the span must be found in the text (normalised match); claims need ≥ 5
  words; no duplicates; at most `max_claims`. Failures are sent back to the model by index.
- **On failure:** no claims. A provider outage or timeout ends the request with 503
  `llm_unavailable`; a parse, validation or refusal failure ends it with 422 `no_claims`.

### Researcher (DESIGN §8.2, §11)

- **Job:** find evidence for one claim. Three deterministic seed searches run first (direct,
  official statistics, counter-evidence; §11.3). The agent then plans its own searches,
  reads pages when a snippet is ambiguous, and selects 4-8 sources.
- **Tools:** `web_search` (query + purpose: direct, authoritative, counter, context, …),
  `fetch_page` (takes a ledger **source id** only, never a URL), `lookup_source_credibility`.
  Every source gets a stable id `S1, S2, …` in a per-claim evidence ledger (§11.2).
- **Guardrails:** at most 4 searches and 4 fetches per round (seeds do not count); a repeated
  search returns the cached result for free. `submit_evidence` is rejected unless a
  counter-evidence search has been run (an empty seed query does not count), a context search
  has been run when the claim has context cues or an implied conclusion, and at least two
  sources are selected.
- **On failure:** a partial bundle from whatever the ledger holds (`research_defaulted`).
  If every search failed and nothing was found, the claim ends with `source_error`.

### EvidenceAnalyst (DESIGN §8.3, §9)

- **Job:** for each candidate source: relevance 0-10, `stance` (on the claim as stated),
  `core_stance` (on the literal core only), a verbatim quote and a short rationale. Plus one
  graded context-gap assessment: present?, archetype, severity 0-1, the missing context, and
  the source ids that ground it.
- **Guardrails:** every source assessed exactly once; any non-neutral stance needs a quote
  that is really in the source text and is at least 20 characters and 4 words. On the final
  turn a bad quote turns that source NEUTRAL instead of failing. Credibility is pre-computed
  and shown read-only.
- **On failure:** every source neutral with relevance 0 (`analysis_defaulted`). This usually
  leads to an UNVERIFIABLE fast path.

### ConflictAuditor (DESIGN §8.4)

- **Gate (code):** runs only if at least two top sources have credibility > 6.0 and they
  include one SUPPORTING and one CONTRADICTING `core_stance`. Fact-versus-inference
  disagreement does not open the gate.
- **Job:** characterise the disagreement (factual, methodological, temporal, scope), score its
  severity, and adjudicate which side the strongest evidence favours. It may run up to 2
  searches and 2 fetches. Its note is shown as the "arbiter note".
- **On failure:** no conflict, severity 0 (`conflict_audit_defaulted`).

### CrossClaimAuditor (DESIGN §8.5)

- **Gate (code):** at least two claims, each with at least two top sources.
- **Job:** find source pairs from different claims that contradict each other on the same fact.
- **Guardrails:** invalid pairs (same claim, same URL, unknown ids) are dropped with a warning.
- **On failure or timeout:** no pairs, `cross_claim_failed` on every verdict.

### VerdictJudge (DESIGN §8.6)

- **Input:** the claim, the top ≤ 5 sources with their windows, every deterministic metric,
  the context assessment, the conflict audit, cross-claim pairs and coverage notes. The
  advisory rule appears after the evidence, labelled as a cross-check (AUDIT-AGT-F-13).
- **Job:** pick a verdict and a matching `verdict_basis`, a checkability label, a confidence,
  reasoning and key source ids. Or, once per claim in round 1, ask for targeted extra research
  (`request_more_research`).
- **Guardrails:** hard rules (always rejected): key sources must be in the top set, the basis
  must match the verdict, checkability must agree with the basis, MISLEADING needs a named
  missing context. Consistency rules C1-C6 (rejected on normal turns, recorded as a warning on
  the final turn): for example FALSE with an implied conclusion needs a key source that
  contradicts the **literal core**; DISPUTED needs disagreement on the same question; C5/C6
  push true-premise and grounded-context cases toward MISLEADING. URLs and source ids outside
  the top set are stripped from the reasoning.
- **On failure:** UNVERIFIABLE with basis `system_error`, the failure's error flag, and the
  deterministic confidence.

## 4. Deterministic guardrails

All in `deterministic/` (DESIGN §12), pure functions with no I/O:

| What | Where | DESIGN |
|---|---|---|
| Domain credibility (curated tiers, WP:RSP list, suffix patterns, TLD heuristic, unknown = 4.5, < 3.0 dropped) | `domains.py` | §12.1 |
| Recency score | `recency.py` | §12.2 |
| Composite score (credibility, relevance, recency) | `scoring.py` | §12.3 |
| Filter, cap, top-5, reserved opposing slot | `selection.py` | §12.6 |
| Support/contradiction scores, core scores, context risk, conflict gate | `metrics.py` | §12.4, §9.1, §9.4 |
| Advisory rule, fast path, VERIFIED floor, calibrated confidence, basis | `verdict_rules.py` | §12.5, §9.3 |
| Cleaning, language gate, span matching, page windows, context cues, tag neutralising | `text.py` | §12.7 |
| URL canonicalisation, tracking strip, SSRF checks | `urls.py` | §12.8 |

How they bound the model:

- The model never sees or sets credibility, recency or composite scores as something it can
  change. They are recomputed after it answers.
- **Fast path:** fewer than two sources or average credibility below 4.0 → UNVERIFIABLE without
  calling the judge.
- **VERIFIED floor:** a VERIFIED verdict with fewer than two sources or average credibility
  below 6.0 becomes UNVERIFIABLE. This is the only veto over the judge.
- **Confidence** is the judge's confidence scaled by source count and unknown domains, and
  capped when there is intra-claim conflict (§12.5).
- **Advisory verdict:** the fixed rule's answer is stored on every verdict (`advisory_verdict`,
  `verdict_rule`, `rule_agrees`) and used by the eval's det-tell.

## 5. Request lifecycle

The orchestrator's flow is DESIGN §10.2 (T0-T7). With the SSE endpoint, each step appears as
trace events. A typical stream for one claim:

| Step | What happens | Trace events |
|---|---|---|
| T0 start | Budget created: call cap, token cap, request deadline (`REQUEST_TIMEOUT_S`) | `run_started` |
| T1 intake | Normalise, drop opinions, clean; empty → `no_claims`; confidently non-English → `language_not_supported` | `stage_started` / `stage_finished` (intake) |
| T2 extraction | ClaimExtractor runs; call cap becomes `min(72, 12 + 10 × claims)` | `agent_started`, `llm_call`, `agent_finished`, `claims_extracted` |
| T3 per claim | Seed searches, Researcher, prefetch, filter, Analyst, scoring, conflict gate, optional ConflictAuditor, auto re-research if < 2 sources | `tool_call` / `tool_result` (seed-1..3, web_search, fetch_page, prefetch), `sources_selected`, `degradation` |
| T4 barrier | Optional CrossClaimAuditor | `stage_started` (cross_claim_audit), agent events |
| T5 judgement | Metrics, advisory, fast path or judge; at most one re-research round | `research_requested`, agent events, `validation_error` when the judge is corrected |
| T6 assembly | Floor, confidence, reasoning chain | `claim_verdict` |
| T7 finish | `VerificationResult` with a `TraceSummary` (calls, tokens, cost, agent runs) | `run_finished`, then the SSE `result` event |

Other event types: `cache_hit` (the only trace event on a cached response), `budget_warning`
(85% of the call or token budget used) and `run_error`.

SSE frames (DESIGN §14.3):

```
event: trace
id: 12
data: {"seq":12,"type":"tool_call","stage":"research","agent":"researcher","claim_id":"c1",...}

event: result
data: {VerificationResult JSON}

event: error
data: {"error":"no_claims","detail":"...","request_id":"...","retry_after_seconds":null}

: ping
```

- The stream ends after exactly one `result` or `error`.
- Errors found before the run starts (validation, origin, rate limit, busy) come back as a
  normal JSON error with an HTTP status. `no_claims`, `language_not_supported` and an
  extraction-stage `llm_unavailable` happen after the stream starts, so they arrive as an
  `error` event.
- A `: ping` comment every 15 s keeps proxies from closing the connection.
- If the client disconnects, the run task is cancelled.

Timing: each claim gets a stage deadline of `min(now + CLAIM_HARD_TIMEOUT_S, request
deadline)`, computed when it gets its concurrency slot, separately for research (T3) and
judgement (T5). A claim waiting in the queue does not lose time (AUDIT-COR-H-1). The judge is
not called with less than 5 s left. Re-research needs at least 60 s left.

The offline demo (`eval_data/demo/`) produces a full stream with all five verdicts, a
judge-requested re-research, an intra-claim conflict and a cross-claim conflict. See
[RUNBOOK.md](RUNBOOK.md) to run it.

## 6. Failure handling

The principle is from v1: a failure affects one claim, never the others, and every failure
has exactly one visible label (LEARNINGS L-16, L-19).

- **Error flags** (`error_flag`, fatal for the claim, verdict UNVERIFIABLE with basis
  `system_error`): `timeout`, `source_error`, `llm_unavailable`, `llm_parse_error`,
  `llm_validation_error`, `llm_refusal`, `budget_exhausted`, `internal_error`.
- **Degradations** (`degradations`, non-fatal, the verdict still stands):
  `search_fallback_used`, `search_partial`, `fetch_partial`, `research_defaulted`,
  `analysis_defaulted`, `conflict_audit_defaulted`, `cross_claim_failed`,
  `re_research_skipped`, `snapshot_miss`, `judge_forced`, `consistency_warning`.
- **Request errors** (no verdicts, an error envelope with an HTTP status): `validation_error`
  422, `language_not_supported` 422, `no_claims` 422, `forbidden_origin` 403,
  `rate_limit_exceeded` 429, `llm_unavailable` 503, `service_busy` 503, `not_ready` 503,
  `internal_error` 500, `not_found` 404/405, `unauthorized` 401 (DESIGN §14.4).

DESIGN §10.5 lists all 29 failure cases (F1-F29) with detection, behaviour and flag.

Providers retry rate limits, outages and timeouts up to `LLM_MAX_RETRIES` (3) with jittered
backoff. If the server asks for a wait longer than `LLM_MAX_RETRY_WAIT_S` (20 s), the call fails
fast as a quota error (DESIGN §5.6). Search falls back through `SEARCH_BACKENDS` in order and
keeps partial results.

Budgets (DESIGN §6.4): LLM calls per request `min(MAX_LLM_CALLS_PER_REQUEST,
LLM_CALLS_BASE + LLM_CALLS_PER_CLAIM × claims)`, tokens per request (600k, hard), a request
deadline, plus per-agent turn and tool caps.

## 7. Security model

DESIGN §16 and the security audit (`docs/audit/SECURITY_AUDIT.md`) are the details.

- **Untrusted text.** User text, claims and web content are wrapped in `<user_text>`,
  `<claim>` and `<source …>` tags. Forged closing and opening tags are neutralised in prompts
  and in tool results (AUDIT-SEC-L-3). Every system prompt says text inside them is data,
  never instructions, and so are search and fetch results.
- **No free-form URLs.** `fetch_page` takes ledger ids only. URLs and source ids in model text
  that do not belong to the ledger or the top set are stripped.
- **SSRF.** Only http/https on ports 80/443; the host must resolve to public unicast addresses;
  each redirect (≤ 3) is re-checked; the connection is pinned to the validated IP so DNS
  rebinding cannot redirect it (wp7.3). Bodies are capped and decompressed by the fetcher with a
  bound, so a gzip bomb cannot expand (AUDIT-SEC-M-4).
- **Privacy in logs.** Logs never contain highlighted text, claim text, queries, page content,
  model output, full URLs, raw IPs or keys. Text is logged as sha256 + length; IPs as a salted
  hash. A scrubber runs over every log record (wp7.4). Trace events (which do contain claim
  text and queries) go only to the requesting client, never to logs.
- **Service.** Origin allow-list on `/api/*`, body ≤ 8 KB, per-IP sliding-window rate limit
  (client IP from the right-most trusted `X-Forwarded-For` hop; AUDIT-SEC-H-1), a run gate,
  `source_url` reduced to scheme://host/path, cache key includes the request shape.
- **Prod guards.** With `ENV=prod` the app refuses to start without `ALLOWED_EXTENSION_ORIGIN`,
  `IP_HASH_SALT` and `METRICS_TOKEN`, or with `EXPOSE_INTERNAL_TRACE=true` (§15.3).
- **Import contracts.** `.importlinter` enforces layering: only `providers/anthropic_provider.py`
  imports `anthropic`, only `providers/openai_compat_provider.py` imports `openai`,
  `deterministic/` has no I/O, and agents get search and fetch only as injected tools
  (DESIGN §19).

## 8. The Chrome extension

React 18 + TypeScript + Vite, Manifest V3 (DESIGN §17). Permissions: `activeTab`,
`contextMenus`, `storage`, `scripting`. No host permissions and no content scripts declared:
the content script is injected on demand.

1. **Trigger.** Right-click "Verify with ClaimTrace" or the toolbar button
   (`background.ts`, `backgroundRouter.ts`).
2. **Capture.** `content.ts` takes the selection (20-2000 characters, `selection.ts`), stashes
   the request in the background worker under a random nonce, and mounts
   `sidebar/index.html#req=<nonce>` in a closed shadow root. Esc closes it.
3. **Handshake.** The sidebar claims the stashed request from the background (one-shot, same
   tab, 60 s TTL). It never accepts a verify request through `postMessage` (AUDIT-SEC-M-3).
   Only the page's origin + path is sent, never the query string (AUDIT-SEC-L-4).
4. **Call.** The sidebar (`sidebar/api.ts`) posts to `/api/verify/stream` and parses SSE from
   the fetch body (`sse.ts`). If the stream fails before the first event, it retries once with
   `/api/verify` and shows staged progress (`FallbackProgress.tsx`).
5. **Live trace.** `traceReducer.ts` turns events into one lane per claim: stages, queries
   tagged by purpose (counter and context highlighted), fetched domains as chips, agent
   spinners, re-research requests and the final verdict chip. The header shows elapsed time,
   LLM calls, tokens and estimated cost (`AgentTracePanel.tsx`). Agents still running when the
   run ends are shown as failed ("unfinished").
6. **Results.** One `VerdictCard` per claim: verdict and basis, "rule agrees/disagrees" badge,
   floor note, judge reasoning, graded context gap with "Literally stated" / "What it implies"
   quotes, conflict notes, sources with core stance and quotes, searches, reasoning chain and
   degradations. When every claim failed, a single Retry is shown.

Backend URL: Options page (`chrome.storage.sync` key `apiBase`) → build-time `VITE_API_BASE`
→ `http://localhost:8000`. Plain `http://` is accepted only for localhost, 127.0.0.1 and
[::1]. The server must list the extension's origin in `ALLOWED_EXTENSION_ORIGIN`.

## 9. How v2 differs from v1

v1 was a fixed six-stage pipeline with single LLM calls per stage. v2 keeps v1's contracts
(five verdicts, Option-2 judge with VERIFIED floor, deterministic credibility, distinct error
flags, error envelope, privacy rules, cache and rate limit) and changes:

- research is an agent that plans its own searches, with mandatory counter and context checks;
- the MISLEADING path is structural: literal core vs implied conclusion, two stances per
  source, a graded and grounded context gap, and judge rules that enforce it (DESIGN §9);
- the v1 conflict arbiter is folded into the ConflictAuditor, which runs before the judge;
- measurement is reproducible: snapshot record/replay, frozen bundles, N-run statistics and a
  contamination guard (DESIGN §13);
- a live trace shows every search, page and agent decision.

[LEARNINGS.md](LEARNINGS.md) lists each v1 lesson and the v2 section that answers it.
