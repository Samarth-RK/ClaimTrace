# Phase 0 Manual Test Guide

This guide walks you through every manual check you can run to confirm Phase 0 is working correctly.
No prior knowledge of the codebase is needed — just follow each section top to bottom.

---

## Before You Start

### Step 1 — Create and activate a virtual environment

A virtual environment keeps project packages isolated from your system Python.
Always do this first, once per machine.

```bash
# Create the venv (only needed once)
python -m venv .venv

# Activate it — run this every time you open a new terminal
# On Windows (PowerShell / cmd):
.venv\Scripts\activate

# On Windows (Git Bash / WSL):
source .venv/Scripts/activate

# On Mac / Linux:
source .venv/bin/activate
```

When the venv is active, your terminal prompt will show `(.venv)` at the start.
All commands in this guide assume the venv is active.

### Step 2 — Install dependencies

```bash
pip install -r requirements.txt
```

This installs everything inside `.venv`, not globally on your machine.

### Step 3 — Set up your `.env` file

```bash
cp .env.example .env
```

Open `.env` and fill in your keys:

```
LLM_PROVIDER=gemini
GEMINI_API_KEY=<your key from aistudio.google.com>
SERPER_API_KEY=<your key from serper.dev>
ALLOWED_EXTENSION_ORIGIN=chrome-extension://placeholder
```

---

## 1. Check That the Models Load

**What this tests:** The core data contracts (`Claim`, `RankedSource`, `VerificationResult`, etc.) all import without errors.

```bash
python -c "from app.models import *; print('OK')"
```

**Expected output:**

```
OK
```

If you see an `ImportError` or `ValidationError`, something in `app/models.py` is broken and nothing else will work.

---

## 2. Check That the App Loads

**What this tests:** FastAPI, all middleware, and all route definitions load without crashing.

```bash
python -c "from app.main import app; print('OK')"
```

**Expected output:**

```
OK
```

---

## 3. Start the Development Server

**What this tests:** The full startup sequence — including environment variable validation.

```bash
uvicorn app.main:app --reload --port 8000
```

**Expected output (in terminal):**

```
INFO:     Uvicorn running on http://127.0.0.1:8000
INFO:     Application startup complete.
```

> **Note:** If your `.env` is missing a required key, the server will start but `/ready` will return 503. See section 5 below.

Keep this running in one terminal and use a second terminal for the checks below.

---

## 4. Health Endpoint

**What this tests:** The server process is alive. This endpoint always returns 200 — even if env vars are missing.

```bash
curl http://localhost:8000/health
```

**Expected output:**

```json
{"status": "ok", "version": "3.0.0"}
```

| What to check        | Expected value     |
| -------------------- | ------------------ |
| HTTP status code     | 200                |
| `status` field       | `"ok"`             |
| `version` field      | `"3.0.0"`          |

---

## 5. Readiness Endpoint

**What this tests:** All required environment variables are present and valid.

```bash
curl http://localhost:8000/ready
```

**If env vars are correct — expected output:**

```json
{"status": "ready", "version": "3.0.0"}
```

**If a required env var is missing — expected output:**

```json
{"status": "not_ready", "reason": "SERPER_API_KEY is required but not set. ..."}
```

| Scenario                        | HTTP status | `status` field  |
| ------------------------------- | ----------- | --------------- |
| All env vars present and valid  | 200         | `"ready"`       |
| A required env var is missing   | 503         | `"not_ready"`   |
| Unknown `LLM_PROVIDER` value    | 503         | `"not_ready"`   |

To test the failing case deliberately, temporarily rename your `.env` file, restart the server, and hit `/ready` again.

---

## 6. Verify Endpoint (Stub)

**What this tests:** The `/api/verify` route exists but is not implemented yet (Phase 6 will implement it).

```bash
curl -X POST http://localhost:8000/api/verify \
  -H "Content-Type: application/json" \
  -d '{"url": "https://example.com", "highlighted_text": "test"}'
```

**Expected output:**

```json
{"error": "not_implemented", "request_id": "<some-uuid>"}
```

| What to check    | Expected value        |
| ---------------- | --------------------- |
| HTTP status code | 501 (Not Implemented) |
| `error` field    | `"not_implemented"`   |
| `request_id`     | A UUID string         |

---

## 7. Metrics Endpoint

**What this tests:** Prometheus metrics are being collected and exposed.

```bash
curl http://localhost:8000/metrics
```

**Expected output:** Plain text starting with lines like:

```
# HELP claimtrace_requests_total Total HTTP requests
# TYPE claimtrace_requests_total counter
...
```

You do not need to understand the Prometheus format — as long as you see `# HELP` and `# TYPE` lines, it is working.

---

## 8. Run the Unit Tests

**What this tests:** All 19 Phase 0 unit tests covering models, domain tiers, and recency scoring.

```bash
pytest tests/unit/ -v
```

**Expected output:**

```
19 passed in X.XXs
```

Each test name maps to a specific spec requirement:

| Test file                     | What it covers                                            | Tests |
| ----------------------------- | --------------------------------------------------------- | ----- |
| `test_models.py`              | Pydantic model validation — required fields, constraints  | 6     |
| `test_domain_tiers.py`        | Domain credibility lookup — known domains, unknown domain | 5     |
| `test_recency.py`             | Recency scoring — historical, estimated, weight vectors   | 8     |

---

## 9. Run Tests With Coverage

**What this tests:** Same 19 tests, but also checks that overall code coverage is at least 35%.

```bash
pytest tests/unit/ --cov=app --cov-fail-under=35 -v
```

**Expected output ends with:**

```
Required test coverage of 35% reached. Total coverage: 35.XX%
19 passed in X.XXs
```

> Phase 0 intentionally sits at ~35% coverage because most pipeline agents are not implemented yet. Coverage will rise as phases are completed.

---

## 10. Import Boundary Check

**What this tests:** No agent, utility, or orchestrator file is importing vendor AI SDKs (`google-generativeai`, `anthropic`) directly. Only the two provider files are allowed to do that.

```bash
lint-imports --config .importlinter
```

**Expected output:**

```
Contracts: 2 kept, 0 broken.
```

| Contract name                              | What it enforces                                           |
| ------------------------------------------ | ---------------------------------------------------------- |
| Vendor LLM SDKs only in providers          | Agents, orchestrator, prompts cannot import `google`       |
| Vendor LLM SDKs only in providers (utils)  | Utility files like cache, ratelimit cannot import `google` |

If you see `BROKEN` next to any contract, a vendor SDK import has leaked outside the provider layer.

---

## 11. Lint Check

**What this tests:** Code style — unused imports, wrong import order, formatting.

```bash
ruff check app/ tests/
```

**Expected output:**

```
All checks passed!
```

Then verify formatting:

```bash
ruff format --check app/ tests/
```

**Expected output:**

```
X files already formatted
```

---

## 12. Type Check

**What this tests:** Type annotations are consistent — no type mismatches that would cause runtime errors.

```bash
mypy app/ --ignore-missing-imports
```

**Expected output ends with:**

```
Success: no issues found in XX source files
```

---

## Quick Reference — All Checks at a Glance

Run these one after the other from the project root. Each should pass before you move to Phase 1.

| #  | Command                                             | What passes looks like                    |
| -- | --------------------------------------------------- | ----------------------------------------- |
| 1  | `python -c "from app.models import *; print('OK')"` | Prints `OK`                               |
| 2  | `python -c "from app.main import app; print('OK')"` | Prints `OK`                               |
| 3  | `curl http://localhost:8000/health`                 | `{"status": "ok"}`                        |
| 4  | `curl http://localhost:8000/ready`                  | `{"status": "ready"}`                     |
| 5  | `curl -X POST /api/verify` (see section 6)          | HTTP 501, `"not_implemented"`             |
| 6  | `curl http://localhost:8000/metrics`                | Lines starting with `# HELP`             |
| 7  | `pytest tests/unit/ -v`                             | `19 passed`                               |
| 8  | `pytest tests/unit/ --cov=app --cov-fail-under=35`  | `35%+ coverage, 19 passed`               |
| 9  | `lint-imports --config .importlinter`               | `2 kept, 0 broken`                        |
| 10 | `ruff check app/ tests/`                            | `All checks passed!`                      |
| 11 | `ruff format --check app/ tests/`                   | `X files already formatted`              |
| 12 | `mypy app/ --ignore-missing-imports`                | `Success: no issues found`                |
