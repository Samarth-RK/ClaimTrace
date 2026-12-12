# Setting up API keys

This guide takes you from no keys to a passing live smoke test. After that, go to
[EVAL_PLAYBOOK.md](EVAL_PLAYBOOK.md).

Run every command from the `agentic/` directory. The service, the smoke test and the eval
CLI all read `.env` from the current directory, and relative paths such as
`eval_data/snapshots` resolve from there too.

## 1. What you need

| Key | Required? | Used for |
|---|---|---|
| `ANTHROPIC_API_KEY` | Required with the default profile (both tiers on `anthropic`) | All six agents |
| `OPENAI_COMPAT_API_KEY` (alias `GROQ_API_KEY`) | Required only if a tier uses `openai_compat` | Groq, OpenAI, OpenRouter or a local Ollama |
| `SERPER_API_KEY` | At least one search key is required | Primary search backend |
| `TAVILY_API_KEY` | Optional | Second backend in the fallback chain |
| `BRAVE_API_KEY` | Optional | Third backend in the fallback chain |
| `ALLOWED_EXTENSION_ORIGIN`, `IP_HASH_SALT`, `METRICS_TOKEN` | Required only when `ENV=prod` | Deployment (see [RUNBOOK.md](RUNBOOK.md)) |

The rules come from `config.startup_validation()` (DESIGN §15.3):

- Each provider kind used by a tier needs its key. `scripted` needs no key.
- At least one of the three search keys must be set for a backend listed in
  `SEARCH_BACKENDS`, unless `SNAPSHOT_MODE=replay`.
- A value that still contains `REPLACE_ME` counts as unset.
- A blank value (`TAVILY_API_KEY=`) counts as unset. Backends without a key are skipped.

The minimum live setup is one Anthropic key plus one Serper key.

## 2. Where to get each key

Prices and free tiers change. Check each provider's own pricing page before you spend money.
This project does not record their current prices.

| Service | Sign-up / keys | Notes |
|---|---|---|
| Anthropic | <https://console.anthropic.com/> → API keys | Key starts with `sk-ant-`. Billing must be set up for real calls. |
| Serper | <https://serper.dev/> | Google results API. Header `X-API-KEY`. |
| Tavily | <https://tavily.com/> | Key usually starts with `tvly-`. |
| Brave Search API | <https://brave.com/search/api/> | Header `X-Subscription-Token`. |
| Groq | <https://console.groq.com/> | Key starts with `gsk_`. OpenAI-compatible endpoint. |
| OpenAI | <https://platform.openai.com/> | Use any tool-calling chat model your key can use. |
| OpenRouter | <https://openrouter.ai/> | Use a `vendor/model` id with tool support. |
| Ollama (local) | <https://ollama.com/> | No key. Set `OPENAI_COMPAT_API_KEY=ollama` (any non-empty value). |

Free-tier notes from v1 (`docs/LEARNINGS.md` L-24). These are observations from 2026, not
current terms:

- Gemini's free tier allowed about 20 requests a day. v2 does not support Gemini.
- Groq's free tier allowed about 100k tokens a day per key. One agentic claim uses roughly
  10-40k tokens, so a full 25-claim run does not fit in one free Groq day.

### Cost estimate (estimate, not a measurement)

DESIGN §5.6 (from the agent-design audit, `docs/audit/AGENTIC_AUDIT.md` §3) estimates about
9 LLM calls per single-claim golden item:

| Smart-tier model | Per claim | Per 25-claim eval run | Plausible range per run |
|---|---|---|---|
| `claude-sonnet-5-5` (default) | ≈ $0.14 | ≈ $3.5 | $2-6 |
| `claude-opus-5-5` (opt-in) | ≈ $0.27 | ≈ $7 | $4-12 |

Thinking tokens on the smart tier are the biggest unknown. `MAX_TOKENS_PER_REQUEST` (600k)
caps one request at about $1.2-2.5 on Sonnet. Measure the real figure with the smoke test
and the pilot run in the playbook.

Cost is computed from `src/claimtrace_agent/pricing.py`. It knows `claude-opus-5-5`,
`claude-sonnet-5-5`, `claude-haiku-5-5` and `llama-3.3-70b-versatile`. **Any other model is
reported as $0.00**, so cost figures for OpenAI, OpenRouter or Ollama models are not real.

## 3. Create `.env`

`.env` is git-ignored. Never commit it.

POSIX / Git Bash:

```bash
cd agentic
cp .env.example .env
```

PowerShell:

```powershell
cd agentic
Copy-Item .env.example .env
```

Then edit `.env`.

### Default profile (Anthropic + Serper)

Set the two required keys. Leave the optional ones empty, not as `REPLACE_ME`:

```dotenv
ANTHROPIC_API_KEY=sk-ant-...your key...
SERPER_API_KEY=...your key...
TAVILY_API_KEY=
BRAVE_API_KEY=
```

Everything else can stay at its default. The model and tier settings are:

```dotenv
LLM_PROVIDER_FAST=anthropic
LLM_PROVIDER_SMART=anthropic
LLM_MODEL_FAST=claude-haiku-5-5
LLM_MODEL_SMART=claude-sonnet-5-5
AGENT_TIER_CLAIM_EXTRACTOR=smart
AGENT_TIER_RESEARCHER=fast
AGENT_TIER_EVIDENCE_ANALYST=smart
AGENT_TIER_CONFLICT_AUDITOR=smart
AGENT_TIER_CROSS_CLAIM_AUDITOR=fast
AGENT_TIER_VERDICT_JUDGE=smart
ANTHROPIC_EFFORT_FAST=low
ANTHROPIC_EFFORT_SMART=medium
```

There are two model slots, `fast` and `smart`. Each agent is mapped to one slot by its
`AGENT_TIER_*` variable.

### Per-agent model overrides

One agent can use a model of its own with `AGENT_MODEL_<AGENT>` (DESIGN §0 wp8.3):
`AGENT_MODEL_CLAIM_EXTRACTOR`, `AGENT_MODEL_RESEARCHER`, `AGENT_MODEL_EVIDENCE_ANALYST`,
`AGENT_MODEL_CONFLICT_AUDITOR`, `AGENT_MODEL_CROSS_CLAIM_AUDITOR`, `AGENT_MODEL_VERDICT_JUDGE`.
Blank or unset means the agent uses its tier's model.

```dotenv
AGENT_MODEL_VERDICT_JUDGE=claude-opus-5-5     # Opus for the judge only
```

- The override changes the model id only. The provider kind is still the agent's tier
  (`LLM_PROVIDER_FAST` / `LLM_PROVIDER_SMART`), so with `anthropic` the value must be a
  `claude-*` id; startup validation reports a mismatch
  (`AGENT_MODEL_VERDICT_JUDGE=... is not a claude-* model but LLM_PROVIDER_SMART=anthropic`).
- Overrides are part of the settings fingerprint, so eval runs record them, the result cache
  does not mix answers from different judges, and `eval run --resume` refuses a run started
  with other overrides.
- `scripts/smoke_live.py` makes one extra tiny call for each override model.

### Opus (opt-in)

```dotenv
LLM_MODEL_SMART=claude-opus-5-5
```

This moves every smart-tier agent (extractor, analyst, conflict auditor, judge) to Opus.
It roughly doubles the cost (table above). To move only the judge, use
`AGENT_MODEL_VERDICT_JUDGE=claude-opus-5-5` instead (previous section). `claude-opus-5-5` and `claude-sonnet-5-5` reject a
forced `tool_choice`; the runtime handles this through `ANTHROPIC_NO_FORCED_TOOL_CHOICE_MODELS`
(DESIGN D-11). Do not change that list unless a model's behaviour changes.

### Groq profile

```dotenv
LLM_PROVIDER_FAST=openai_compat
LLM_PROVIDER_SMART=openai_compat
LLM_MODEL_FAST=llama-3.3-70b-versatile
LLM_MODEL_SMART=llama-3.3-70b-versatile
GROQ_API_KEY=gsk_...your key...
LLM_RPM_LIMIT=30
CLAIM_CONCURRENCY=2
```

`OPENAI_COMPAT_BASE_URL` already defaults to `https://api.groq.com/openai/v1`. Keep
`OPENAI_COMPAT_STRICT_TOOLS=false` for Groq.

### OpenAI, OpenRouter or Ollama

```dotenv
LLM_PROVIDER_FAST=openai_compat
LLM_PROVIDER_SMART=openai_compat
OPENAI_COMPAT_BASE_URL=https://openrouter.ai/api/v1
LLM_MODEL_FAST=<a tool-calling model id>
LLM_MODEL_SMART=<a tool-calling model id>
OPENAI_COMPAT_API_KEY=...
```

Base URLs: OpenAI `https://api.openai.com/v1`, OpenRouter `https://openrouter.ai/api/v1`,
Ollama `http://localhost:11434/v1`. If the endpoint rejects a forced `tool_choice`, the
provider downgrades to `auto` and retries once. Set `OPENAI_COMPAT_FORCED_TOOL_CHOICE=false`
to skip the first rejected call.

You can mix kinds: for example `LLM_PROVIDER_FAST=openai_compat` with
`LLM_PROVIDER_SMART=anthropic`. The model id must match the kind (a `claude-*` id only on
`anthropic`).

### Budget profile

Put every agent on the fast tier:

```dotenv
AGENT_TIER_CLAIM_EXTRACTOR=fast
AGENT_TIER_RESEARCHER=fast
AGENT_TIER_EVIDENCE_ANALYST=fast
AGENT_TIER_CONFLICT_AUDITOR=fast
AGENT_TIER_CROSS_CLAIM_AUDITOR=fast
AGENT_TIER_VERDICT_JUDGE=fast
```

Process environment variables override `.env`. That is useful for one-off experiments:
`LLM_MODEL_SMART=claude-opus-5-5 python ...` (POSIX) or `$env:LLM_MODEL_SMART="claude-opus-5-5"`
(PowerShell, lasts for the session).

## 4. Run the smoke test

The smoke test checks a filled-in `.env` with one tiny real call per distinct model and per
search backend, then one short end-to-end verification. It costs a few cents at most. It
never prints key values.

POSIX / Git Bash:

```bash
.venv/Scripts/python scripts/smoke_live.py      # Windows venv from Git Bash
.venv/bin/python scripts/smoke_live.py          # Linux / macOS venv
```

PowerShell:

```powershell
.venv\Scripts\python scripts\smoke_live.py
```

Options:

```bash
python scripts/smoke_live.py --env-file .env.groq     # another dotenv file
python scripts/smoke_live.py --skip-verify            # skip the end-to-end verification
python scripts/smoke_live.py --text "Water boils at 100 degrees Celsius at sea level."
```

The default end-to-end text is "The Eiffel Tower is located in Paris, France."

### Reading the output

The script prints one row per check:

```text
STAGE   CHECK                              RESULT DETAIL
--------------------------------------------------------------------------
config  startup_validation                 PASS   no problems
llm     fast: anthropic/claude-haiku-5-5   PASS   stop=tool_use tool_calls=['ping'] tokens=... ...ms
llm     smart: anthropic/claude-sonnet-5-5 PASS   stop=tool_use tool_calls=['ping'] tokens=... ...ms
search  serper                             PASS   3 hits ...ms
search  tavily                             SKIP   TAVILY_API_KEY not set
search  brave                              SKIP   BRAVE_API_KEY not set
verify  end-to-end                         PASS   c1=VERIFIED; llm_calls=... tokens=... cost=$0.0... ...s
```

(Illustrative: the PASS rows were not captured live, because no keys were available when this
guide was written. The FAIL and SKIP rows in section 5 were captured.)

The stages, in order:

1. `config`: `startup_validation`. One FAIL row per problem.
2. `llm`: one request per distinct (provider, model): the two tiers, then one row per
   `AGENT_MODEL_*` override. A row with the same provider and model as an earlier row is SKIP.
   A row whose key is unset or still the `.env.example` placeholder is SKIP with
   `ANTHROPIC_API_KEY not set (no live call)` or
   `SKIPPED (placeholder): ANTHROPIC_API_KEY still holds the .env.example placeholder (no live call)`;
   no request is sent, and the config row reports the problem. Each request sends the `ping` tool **and** the real `submit_verdict` schema in
   strict form. This is the live check for audit finding F-01: if the API rejects the strict
   schema, this row fails with a `bad_request` error. A `refusal` stop reason is a FAIL.
3. `search`: one query ("Eiffel Tower height") per backend with a key. Zero hits is a FAIL. A
   placeholder key is SKIP (`SKIPPED (placeholder): ...`), not sent.
4. `verify`: one verification through the real pipeline. It is SKIP when any earlier check
   failed or when no live LLM is configured (scripted tiers, or unset/placeholder keys). It FAILs if any verdict carries an `error_flag`.
   The detail shows verdicts, LLM calls, tokens, estimated cost and wall time. Use it as your
   first real latency and cost reading.

### Exit codes

| Code | Meaning |
|---|---|
| 0 | Nothing failed and at least one live LLM tier passed. You are ready. |
| 1 | At least one check failed. |
| 2 | Nothing live was exercised (both tiers `scripted`). The script also prints `no live LLM provider is configured (both tiers scripted?) - nothing was exercised`. |

## 5. Troubleshooting

Each message below is the exact text the code prints (verified by running the smoke test
with no keys, with the `.env.example` placeholders, and with bad provider settings).

**`note: .env not found; using process environment only`**
You are not in `agentic/`, or `.env` does not exist. `cd agentic`, or pass `--env-file`.

**`ANTHROPIC_API_KEY is not set but LLM_PROVIDER_FAST/LLM_PROVIDER_SMART=anthropic. Set it to a key from the Anthropic Console, or switch both tiers to openai_compat (groq profile in .env.example) or to scripted (offline demo profile).`**
Add the key. The llm rows show SKIP `ANTHROPIC_API_KEY not set (no live call)`.

**`ANTHROPIC_API_KEY still holds the .env.example placeholder but ...`**
The value still contains `REPLACE_ME`. Replace it. The llm rows show
`SKIPPED (placeholder): ...`; no call is made with the placeholder.

**`ProviderError: auth: AuthenticationError: 401 invalid x-api-key ...`**
The key reached Anthropic and was rejected. Copy it again from the console; check for
spaces or quotes around the value.

**`OPENAI_COMPAT_API_KEY (or GROQ_API_KEY) is not set but LLM_PROVIDER_FAST/LLM_PROVIDER_SMART=openai_compat. Set the key for OPENAI_COMPAT_BASE_URL=https://api.groq.com/openai/v1 (Groq, OpenAI or OpenRouter key; any non-empty value for a local Ollama).`**
Set `OPENAI_COMPAT_API_KEY` or `GROQ_API_KEY`. For Ollama any value works.

**`LLM_MODEL_FAST=claude-haiku-5-5 is an Anthropic model but LLM_PROVIDER_FAST=openai_compat; set the model id of your OpenAI-compatible endpoint (e.g. a Groq model)`**
You switched the provider but not the model. Set `LLM_MODEL_FAST` / `LLM_MODEL_SMART` too.

**`LLM_MODEL_SMART=... is not a claude-* model but LLM_PROVIDER_SMART=anthropic`**
The reverse mistake.

**`LLM_PROVIDER_FAST='groq' is not a provider kind; use LLM_PROVIDER_FAST=openai_compat and point OPENAI_COMPAT_BASE_URL at the service (Groq is the default base URL)`**
The kinds are `anthropic`, `openai_compat` and `scripted`. Groq, OpenAI, OpenRouter and
Ollama are all `openai_compat`.

**`no usable search backend key: set at least one of SERPER_API_KEY, TAVILY_API_KEY or BRAVE_API_KEY for a backend listed in SEARCH_BACKENDS=serper,tavily,brave (placeholders do not count), or use SNAPSHOT_MODE=replay with a recorded snapshot set`**
Set a search key, and make sure its backend is listed in `SEARCH_BACKENDS`.

**`SKIPPED (placeholder): SERPER_API_KEY still holds the .env.example placeholder (no live call)`** (search row) or
**`SERPER_API_KEY still holds the .env.example placeholder; set a real key or leave it empty to skip that backend`** (config row)
Set the key or empty the line.

**`SCRIPTED_FIXTURE_PATH is required when a tier uses the scripted provider`** /
**`SCRIPTED_FIXTURE_PATH does not point to a file`**
Only for the offline demo. Use `SCRIPTED_FIXTURE_PATH=eval_data/demo/script.json` and run from
`agentic/`.

**`... must be <= CLAIM_HARD_TIMEOUT_S`** / **`CLAIM_HARD_TIMEOUT_S must be <= REQUEST_TIMEOUT_S`** / **`... must be > 0`**
A timeout override is inconsistent. Per-agent timeouts must fit inside `CLAIM_HARD_TIMEOUT_S`
(150), which must fit inside `REQUEST_TIMEOUT_S` (180).

**llm row FAIL with `ProviderError: bad_request: ...` mentioning the schema or `strict`**
This is audit finding F-01 showing up live: the API rejected a tool schema. Every agent call
would fail the same way. Record the full detail line and stop; do not run an eval.

**llm row FAIL with `ProviderError: rate_limited` or `ProviderError: quota`**
`quota` means the server asked for a wait longer than `LLM_MAX_RETRY_WAIT_S` (20 s), so the
call failed fast. Check your plan's limits. Lower `LLM_RPM_LIMIT` and `CLAIM_CONCURRENCY`.

**verify row FAIL with `c1=UNVERIFIABLE[timeout]`**
The claim ran out of time. Note the wall time. If it is near `CLAIM_HARD_TIMEOUT_S`, the
smart tier is slower than the estimates. See the latency notes in
[EVAL_PLAYBOOK.md](EVAL_PLAYBOOK.md).

**verify row FAIL with `request failed: llm_unavailable`**
The extractor's provider call failed (503 path). Run again; if it repeats, check the llm rows.

## 6. Next step

When the smoke test exits 0, follow [EVAL_PLAYBOOK.md](EVAL_PLAYBOOK.md) from step 2.
