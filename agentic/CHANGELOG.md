# Changelog

All notable changes to ClaimTrace Agentic (`agentic/`). v1 has its own changelog at the
repo root.

## 2.0.0 (2026-12-12)

First release of ClaimTrace Agentic: a rebuild of v1's fixed pipeline as six tool-calling LLM
agents under a deterministic orchestrator. Specification: `docs/DESIGN.md`. Lessons it acts
on: `docs/LEARNINGS.md`.

### Build (work packages WP1-WP7, `docs/BUILD_PLAN.md`)

- **WP1 core:** pydantic models, settings and startup validation, minimal agent runtime
  (tool loop, strict tool schemas, budgets, forced final turn), providers (Anthropic,
  OpenAI-compatible, scripted, cassette) with rate limiting and retries, trace emitter, JSON
  logging with redaction, pricing.
- **WP2 deterministic logic and search:** credibility resolver, recency, composite score,
  selection with opposing slot, metrics, advisory rule, VERIFIED floor, calibrated confidence,
  text and URL utilities; evidence ledger with source ids; Serper/Tavily/Brave with a fallback
  chain; snapshot record/replay; SSRF-guarded page fetcher; research tools.
- **WP3 agents and orchestrator:** ClaimExtractor, Researcher, EvidenceAnalyst,
  ConflictAuditor, CrossClaimAuditor, VerdictJudge with prompts (`PROMPT_VERSION`);
  `run_verification` with per-claim isolation, re-research, cross-claim audit and
  deterministic assembly. MISLEADING_CONTEXT redesign: literal core vs implied conclusion, two
  stances per source, graded and grounded context gap (DESIGN §9).
- **WP4 service:** `/api/verify`, `/api/verify/stream` (SSE), `/health`, `/ready`, `/metrics`;
  error envelope; origin check; body limit; per-IP rate limit; run gate; result cache with
  in-flight dedup; Dockerfile and `render.yaml`.
- **WP5 extension:** Chrome MV3 sidebar with a live agent trace panel, JSON fallback, options
  page for the backend URL; no host permissions.
- **WP6 eval harness:** golden set port (25 claims, dev/holdout split), N-run runner with
  resume, snapshot levels 0-3, report (accuracy, det-tell, per class, confusion, stability,
  cost, latency, reliability, recap), compare with keep-rule, contamination guard.
- **WP7 integration:** offline demo (all five verdicts, no keys), DNS pinning for page fetches,
  log scrubbing, `scripts/smoke_live.py`, provider conformance tests, CI workflow
  (`.github/workflows/agentic-ci.yml`).

### Audits and remediation (`docs/audit/`)

Three read-only audits of commit `d83222c`, then one remediation pass (commit `da49139`).
Each change is a `DESIGN.md` §0 row tagged `AUDIT-…`.

- **Security** (`SECURITY_AUDIT.md`, 13 findings). Fixed: spoofable `X-Forwarded-For` rate
  limit bypass (H-1); cached results leaking another user's URL (M-1); `max_claims` missing
  from the cache key (M-2); any page able to drive the sidebar, replaced by a nonce handshake
  (M-3); decompression bomb in page fetch (M-4); open `/metrics` in prod (L-1); 3-character
  grounding quotes (L-2); forged tags in tool results (L-3); full page URL and plain-http
  backend in the extension (L-4); internal trace allowed in prod (I-1).
- **Correctness** (`CORRECTNESS_AUDIT.md`, 11 findings, all fixed). One slow claim no longer
  times out the others (H-1, per-stage deadlines); fetch snapshots are claim-correct (M-1);
  traces close every agent and tool call on timeout and cancellation (M-2); orchestrator tests
  for every failure-matrix row (M-3); scripted providers always yield (M-4); six low findings.
- **Agent design** (`AGENTIC_AUDIT.md`, 20 findings, 19 fixed). Strict-schema keywords moved
  to descriptions (F-01); MISLEADING claims no longer pushed to DISPUTED or FALSE by the conflict
  gate, judge rules, extractor or topic tie-breaker (F-02, F-03, F-04, F-12, F-13); history
  caching (F-05, F-14); timeouts and call budget retuned (F-06, F-07); default smart model
  changed from Opus 5.5 to Sonnet 5.5, Opus opt-in (F-08); few-shot examples rewritten and a
  template-twin contamination check added (F-09); `max_tokens` handling (F-10); untrusted tool
  results (F-11); search dedup (F-15); schema descriptions and prompt fixes (F-16 to F-18);
  served-model attribution and provider/model mismatch check (F-19).
- `PROMPT_VERSION` is now `p2.1.0`.

Test suite after remediation: 741 pytest tests, 123 vitest tests; ruff, mypy strict and 5
import-linter contracts clean.

### Polish (DESIGN §0 wp8.1-wp8.5)

- **Windows console (wp8.1):** `eval compare` and `eval report` no longer crash with
  `UnicodeEncodeError` on cp1252 consoles; stdout/stderr use `errors="replace"` and characters
  the console cannot show print as ASCII (`->`). Markdown on disk stays UTF-8.
- **Resume (wp8.2):** `eval run --resume RUN_DIR` restores the recorded options from
  `config.json` and refuses conflicting flags (pacing flags may change) or a changed settings
  fingerprint; the `resume with:` hint now repeats every option of the original run.
- **Per-agent models (wp8.3):** `AGENT_MODEL_<AGENT>` overrides one agent's model on its tier's
  provider (e.g. `AGENT_MODEL_VERDICT_JUDGE=claude-opus-5-5`); recorded in the settings
  fingerprint, validated at startup, checked by `smoke_live`.
- **`.env.example`:** the default profile is described as Sonnet 5.5 smart tier with Opus
  opt-in; `ANTHROPIC_API_KEY` is stated as required (the `ant auth login` hint is gone);
  `METRICS_TOKEN` is marked required in prod.
- **smoke_live (wp8.4):** unset or placeholder keys are SKIPPED (placeholder) without a live
  call.
- **Log scrubber (wp8.5):** only real IPv4/IPv6 addresses become `[ip]`; uvicorn's PID and bind
  address are readable again, client addresses are still scrubbed.
- **Docs:** snapshot README shows the `{text}` fetch format; DESIGN §8.3/§8.5 timeouts (60 s /
  30 s) and §20.4 Docker CMD (`--no-access-log`) match the code; `ContextGap.tsx` header
  re-encoded; README and RUNBOOK explain deploying `agentic/render.yaml` (custom Blueprint file
  path or a hand-made Docker Web Service with root `agentic/`), since the root `render.yaml`
  is v1.

Test suite after the polish pass: 774 pytest tests, 123 vitest tests.

### Deferred

- **F-20:** a single bad analyst quote still rejects the whole submission; partial acceptance
  needs a protocol change.
- **SEC M-3 (part):** `use_dynamic_url` for the sidebar resource is not set (needs a browser
  run to verify).
- **SEC I-2 (part):** calls already in flight can still overshoot the token cap by up to
  `CLAIM_CONCURRENCY` calls.
- **SEC I-3:** `/ready` reasons are unauthenticated (they name variables, not secrets).
- **SEC I-4:** no write timeout for slow SSE readers (memory stays bounded).

### Not yet validated live

No API keys were used during the build. Still open:

- F-01: the strict tool schemas against the real Anthropic API (first `smoke_live` run).
- Cost and latency per agent (estimates only: DESIGN §5.6, audit F-06).
- Accuracy on the golden set, and the effect of the MISLEADING fixes (F-02/F-03/F-04).
  Procedure: `docs/EVAL_PLAYBOOK.md`.
