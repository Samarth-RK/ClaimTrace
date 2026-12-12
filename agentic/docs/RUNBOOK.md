# Runbook

Running ClaimTrace Agentic locally, deploying it to Render, and keeping it healthy.
Keys: [SETUP_KEYS.md](SETUP_KEYS.md). Measuring accuracy: [EVAL_PLAYBOOK.md](EVAL_PLAYBOOK.md).

All server commands run from `agentic/`. Settings come from the process environment first,
then `./.env`.

## 1. Local setup

Python 3.11 or 3.12. Node 20 for the extension.

PowerShell:

```powershell
cd agentic
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
```

Git Bash on Windows:

```bash
cd agentic
python -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev]"
```

Linux / macOS:

```bash
cd agentic
python3 -m venv .venv
.venv/bin/python -m pip install -e ".[dev]"
```

The examples below write `python` for the venv interpreter.

## 2. Running the server

```bash
python -m claimtrace_agent
```

This runs uvicorn on `0.0.0.0:$PORT` (default 8000) with proxy headers and without access
logs. Before serving, it prints any configuration problems to stderr:

```text
ClaimTrace configuration problems (2):
  - ANTHROPIC_API_KEY is not set but ...
  - no usable search backend key: ...
  /ready will answer 503 until these are fixed (see .env.example).
```

In `ENV=dev` the server still starts with problems (and `/ready` answers 503). In `ENV=prod`
it refuses to start (section 4).

Check it:

```bash
curl http://localhost:8000/health
curl http://localhost:8000/ready
```

`/health` → `{"status":"ok","version":"2.0.0","schema_version":"agentic-1"}`.
`/ready` → 200 `{"status":"ready",...}` or 503 with `checks` (`config`, `llm`, `search`) and a
`reason` naming the first problem, for example:

```json
{"status":"not_ready","version":"2.0.0","checks":{"config":false,"llm":false,"search":false},
 "reason":"config: ANTHROPIC_API_KEY is not set but ... (+1 more config problem(s) in the config_problem log lines)"}
```

Verify something:

```bash
curl -s -X POST http://localhost:8000/api/verify \
  -H "Content-Type: application/json" \
  -d '{"highlighted_text":"Lake Q in Country Z is the deepest freshwater lake in the region.","source_url":"https://example.org/demo"}'
```

PowerShell (`curl` is an alias there, so use `Invoke-RestMethod`):

```powershell
$body = '{"highlighted_text":"Lake Q in Country Z is the deepest freshwater lake in the region.","source_url":"https://example.org/demo"}'
Invoke-RestMethod -Method Post -Uri http://localhost:8000/api/verify -ContentType "application/json" -Body $body
```

The streaming endpoint is `POST /api/verify/stream` with the same body (use `curl -N`).

### Offline demo (no keys)

The demo answers the two texts in `eval_data/demo/demo_texts.json` with scripted LLM replies
and recorded search results. Any other text returns `no_claims`.

Git Bash / POSIX:

```bash
LLM_PROVIDER_FAST=scripted LLM_PROVIDER_SMART=scripted \
SCRIPTED_FIXTURE_PATH=eval_data/demo/script.json \
SNAPSHOT_MODE=replay SNAPSHOT_SET=demo SNAPSHOT_DIR=eval_data/snapshots \
python -m claimtrace_agent
```

PowerShell:

```powershell
$env:LLM_PROVIDER_FAST = "scripted"; $env:LLM_PROVIDER_SMART = "scripted"
$env:SCRIPTED_FIXTURE_PATH = "eval_data/demo/script.json"
$env:SNAPSHOT_MODE = "replay"; $env:SNAPSHOT_SET = "demo"; $env:SNAPSHOT_DIR = "eval_data/snapshots"
.venv\Scripts\python -m claimtrace_agent
```

Or uncomment the "offline demo" block at the end of `.env`. The first demo text gives all five
verdicts (c1 VERIFIED, c2 MISLEADING_CONTEXT, c3 FALSE, c4 DISPUTED, c5 UNVERIFIABLE) with a
judge-requested re-research, an intra-claim conflict and a cross-claim conflict. The second
("Lake Q …") shows automatic re-research and a fast-path UNVERIFIABLE. Remove the `$env:`
variables (or open a new shell) before going live.

## 3. The Chrome extension

### Build

```bash
cd extension
npm ci
npm run build          # tsc + vite build (sidebar, options, background) + content script
```

Output: `extension/dist/`. `npm run dev` rebuilds on change. To bake in a different default
backend, copy `extension/.env.example` to `extension/.env` and set `VITE_API_BASE` before
building.

### Load it

1. Open `chrome://extensions`, turn on **Developer mode**.
2. **Load unpacked** → select `agentic/extension/dist`.
3. Copy the extension **ID** shown on the card.
4. In `agentic/.env` set `ALLOWED_EXTENSION_ORIGIN=chrome-extension://<that id>` and restart the
   server. Without this, every request from the sidebar fails with 403 `forbidden_origin`
   (requests without an `Origin` header, such as curl, are allowed).

The ID stays the same while you load from the same folder.

### Use it

Select 20-2000 characters on a page, right-click **Verify with ClaimTrace** (or click the
toolbar button). The sidebar opens, streams the agent trace and then shows the verdicts.
Esc closes it.

### Options

Right-click the toolbar icon → **Options** (or the Details page → Extension options). Set the
backend URL (stored as `apiBase` in `chrome.storage.sync`) and use the health probe to check
it. Precedence: Options value → build-time `VITE_API_BASE` → `http://localhost:8000`. An
`http://` URL is accepted only for localhost, 127.0.0.1 and [::1]; use `https://` for a
deployed backend.

### Mock backend for UI work

```bash
cd extension
npm run mock-sse -- --port 8000 --delay 120 --mode ok
```

Modes: `ok`, `error`, `fail-stream`, `rate-limit`, `all-failed`. It serves the fixtures in
`extension/tests/fixtures/` and answers any origin.

## 4. Deploying to Render

`agentic/render.yaml` describes the service: Docker runtime, `rootDir: agentic`,
`dockerfilePath: ./Dockerfile`, `dockerContext: .`, free plan, health check `/ready`,
`ENV=prod`, `TRUST_PROXY_HEADERS=true`, `TRUSTED_PROXY_HOPS=1` and the default timeouts.
Secrets are `sync: false`: set them in the dashboard, never in the file.

**The repo root also has a `render.yaml`, and it describes the v1 service.** A Blueprint
created with the default file path reads that root file and deploys v1, not this service. Do
not edit the root file; use one of these two routes instead:

1. **Blueprint with a custom file path.** When you create the Blueprint, set its Blueprint
   file path to `agentic/render.yaml` instead of the default `render.yaml`. Render then creates
   the `claimtrace-agentic` web service from this file. (Render documents a configurable
   Blueprint path; the exact form field may be labelled differently in your dashboard.)
2. **A Web Service created by hand.** Create a new Web Service from the same repository and
   set:
   - Root directory: `agentic`
   - Runtime / language: Docker
   - Dockerfile path `./Dockerfile` and build context `.`, both relative to the root directory
     (that is, `agentic/Dockerfile` and `agentic/`)
   - Health check path: `/ready`
   - The non-secret variables from `agentic/render.yaml` (`ENV=prod`,
     `TRUST_PROXY_HEADERS=true`, `TRUSTED_PROXY_HOPS=1`, the LLM and timeout values) plus the
     secrets below.

   A hand-made service does not follow later edits to `agentic/render.yaml`; copy changes
   across yourself.

Neither route has been exercised against a live Render account while writing this guide.
After the first deploy, check the build log shows `agentic/Dockerfile` being built.

### Environment variables to set in the dashboard

| Variable | Value |
|---|---|
| `ANTHROPIC_API_KEY` | your key (or `OPENAI_COMPAT_API_KEY` for the groq profile) |
| `SERPER_API_KEY` | your key; `TAVILY_API_KEY` / `BRAVE_API_KEY` optional |
| `ALLOWED_EXTENSION_ORIGIN` | `chrome-extension://<extension id>` |
| `IP_HASH_SALT` | a long random string |
| `METRICS_TOKEN` | a long random string |

Generate random strings, for example:

```bash
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

### Prod guards

With `ENV=prod`, `create_app` raises `ConfigError` and the service does not start when any
configuration problem exists. Besides the key checks, prod adds:

- `ALLOWED_EXTENSION_ORIGIN is the placeholder (required in prod)`
- `IP_HASH_SALT is required in prod`
- `METRICS_TOKEN is required in prod (/metrics would otherwise be public)`
- `EXPOSE_INTERNAL_TRACE must be false in prod`

The deploy log shows `ConfigError: <problem>; <problem>; ...` and one `config_problem` JSON
line per problem. (Verified locally with `ENV=prod` and the three variables unset.)

### Docker locally

```bash
docker build -t claimtrace-agentic .
docker run --rm -p 8000:8000 --env-file .env claimtrace-agentic
```

The image installs the package, copies `eval_data/` (so the offline demo works inside it) and
runs as a non-root user. (Not verified while writing this guide: the Docker daemon was not
running.)

### After deploying

1. `curl https://<service>.onrender.com/ready` → 200.
2. Set the extension's Options URL to `https://<service>.onrender.com`.
3. Verify one short text from the extension.
4. `curl -H "Authorization: Bearer <METRICS_TOKEN>" https://<service>.onrender.com/metrics`.

Render's free plan sleeps after inactivity; the first request after a sleep waits for a cold
start. `TRUSTED_PROXY_HOPS=1` assumes Render's edge appends exactly one `X-Forwarded-For`
entry. The security audit could not test this against a live deployment, so check that the
rate limit counts per client after the first deploy.

## 5. Observability

### Logs

One JSON object per line on stdout. Main events (DESIGN §16.3):

- `request_received {request_id, endpoint, text_sha256, text_len, source_host, ip_hash}`
- `request_finished {request_id, status, duration_ms, cache_hit, claims, verdicts, llm_calls, tokens, cost_usd}` or `{..., error}`
- `provider_retry {provider, model, kind, attempt, wait_s}` (WARNING)
- `config_problem {problem}` (WARNING)
- `agent_finished {...}` at DEBUG (`LOG_LEVEL=DEBUG`)

Logs never contain the highlighted text, claim text, queries, page text, model output, full
URLs, raw IPs or keys. A scrubber replaces URLs with `scheme://host[/redacted]` and IP-like
addresses with `[ip]`. Only strings that parse as real IPv4/IPv6 addresses are replaced
(wp8.5), so PIDs and ports stay readable: `Started server process [12345]`. The unspecified
bind address (`0.0.0.0`, `::`) always passes, and a loopback address passes as a URL host, so
`Uvicorn running on http://0.0.0.0:8000` is printed as is. Client addresses, loopback
clients included, are still scrubbed. Use `request_id` (also the `X-Request-ID` response header) to tie a log line to a
client report.

### Metrics

`GET /metrics` (Prometheus text). Bearer `METRICS_TOKEN` when set (required in prod); a wrong
or missing token → 401 `unauthorized`.

| Metric | Labels |
|---|---|
| `claimtrace_requests_total` | endpoint, status |
| `claimtrace_request_duration_seconds` (histogram) | endpoint |
| `claimtrace_cache_hits_total`, `claimtrace_cache_misses_total` | |
| `claimtrace_verdict_total` | verdict, basis |
| `claimtrace_rule_agreement_total` | agrees |
| `claimtrace_llm_calls_total` | agent, model, outcome |
| `claimtrace_llm_tokens_total` | model, kind |
| `claimtrace_tool_calls_total` | tool, outcome |
| `claimtrace_agent_runs_total` | agent, status |
| `claimtrace_degradations_total` | flag |
| `claimtrace_error_flags_total` | flag |
| `claimtrace_search_backend_calls_total` | backend, outcome |
| `claimtrace_sse_disconnects_total` | |
| `claimtrace_estimated_cost_usd_total` | |
| `claimtrace_runs_in_flight` (gauge) | |

Worth watching: `claimtrace_estimated_cost_usd_total` (spend), `claimtrace_error_flags_total`
(failing claims), `claimtrace_rule_agreement_total{agrees="false"}` (judge overriding the
rule), `claimtrace_requests_total{status="429"}` and `{status="503"}`.

### Trace

- Every `VerificationResult` carries `trace`: LLM calls, tool calls, token usage, estimated
  cost, per-agent runs, degradations and the models used. No free text.
- `POST /api/verify/stream` streams the public trace events live (DESIGN §14.3).
  Internal events are streamed only when both `EXPOSE_INTERNAL_TRACE=true` (forbidden in
  prod) and the request's `options.include_internal_trace` are set.
- Trace events are never written to logs.

## 6. Common issues

| Symptom | Cause | Fix |
|---|---|---|
| Sidebar shows "The ClaimTrace server rejected this extension…" (403 `forbidden_origin`) | `ALLOWED_EXTENSION_ORIGIN` does not match the extension ID | Set `chrome-extension://<id>` and restart |
| 429 `rate_limit_exceeded` | More than `RATE_LIMIT_PER_HOUR` (20) requests per client per hour | Wait `Retry-After` seconds, or raise the limit for local work |
| 503 `service_busy` | More than `MAX_CONCURRENT_RUNS` (4) runs, queue wait over 10 s | Retry; raise the limit if the provider RPM allows it |
| 503 `llm_unavailable` | The extractor's provider call failed (outage, quota, timeout) | Check `provider_retry` logs and the provider status; retry after 30 s |
| `/ready` 503 | A configuration problem | Read `reason`; fix as in SETUP_KEYS section 5 |
| Every claim `UNVERIFIABLE` with `timeout` | Smart-tier model slower than the stage budgets | Look at per-agent latency in an eval report; raise `*_TIMEOUT_S` consistently (each ≤ `CLAIM_HARD_TIMEOUT_S` ≤ `REQUEST_TIMEOUT_S`) |
| Every claim `UNVERIFIABLE` with `source_error` | All search backends failed | Check search keys and quotas; run the smoke test |
| Verdicts have `snapshot_miss` degradations | `SNAPSHOT_MODE` left on `replay` outside an eval | Set `SNAPSHOT_MODE=off` for live traffic |
| Trace panel never fills, results still appear | A proxy buffers SSE; the sidebar fell back to `/api/verify` | Expected fallback. Check the proxy keeps `text/event-stream` unbuffered |
| Same answer after changing a setting | Result cache (4 h, in memory) | Restart the server. The cache key changes automatically with models, tiers, prompt version and a few retrieval settings, not with every variable |
| `->` instead of `→` in eval CLI output on Windows | Console code page cannot show it; the CLI prints ASCII instead of crashing (wp8.1) | Optional: `$env:PYTHONUTF8 = "1"` for the exact characters; `report.md` is UTF-8 either way |
| Render deploy fails at startup with `ConfigError` | A prod guard | Set the variable named in the message |
