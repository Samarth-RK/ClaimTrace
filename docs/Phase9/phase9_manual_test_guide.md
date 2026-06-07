# Phase 9 — Manual Test Guide (Hardening & Ship)

Step-by-step commands to verify every Phase 9 gate locally and against staging.
Assumes the venv is active: `source .venv/Scripts/activate` (Windows) or
`source .venv/bin/activate` (Unix).

---

## 0. Baseline (must start green)

```bash
python -m pytest tests/unit tests/integration tests/contract -q
cd extension && npm run typecheck && npm run test && cd ..
git status   # expect: on main / phase9, clean except Phase 9 artifacts
```

---

## 1. Security suite (SEC-01…09)

```bash
python -m pytest tests/security -v
# Expect 8 passed: SEC-01,02,03,05,06,07,08,09.
# SEC-04 (sidebar origin guard) runs under Vitest:
cd extension && npm run test && cd ..
# Expect origin_validation.test.tsx → 3 tests pass.
```

What each proves:
- **SEC-01/02** — origin guard: `evil.com` → 403 `forbidden_origin`; pinned
  extension origin → 200.
- **SEC-03** — 21st request from one IP/hour → 429 with `Retry-After` header and
  `rate_limit_exceeded` body (AC-11). The test resets the rate-limiter buckets
  between cases via an autouse fixture so tests are independent.
- **SEC-05** — `<script>` in `highlighted_text` is accepted as literal data
  (200) and never echoed as an executable tag.
- **SEC-06** — a 50 KB body is rejected 422 **before** `run_pipeline` is called.
- **SEC-07** — `/openapi.json` exposes no `/env`,`/debug`,`/config`,`/secrets`.
- **SEC-08** — the judge prompt keeps injected user text in the USER message
  only, never the SYSTEM prompt (NFR-20).
- **SEC-09** — manifest permissions are exactly `{activeTab, contextMenus}`, no
  `host_permissions`, CSP has `script-src 'self'` and no `unsafe-inline/eval`.

---

## 2. §10 failure-case matrix

```bash
python -m pytest tests/integration/test_failure_cases.py -v
# Expect 11 passed (rows 1–10 + the rows-11–15 pointer sentinel).
```

Confirms graceful degradation for every §10 row: no-claims, non-English,
per-claim timeout isolation, search failure, the three distinct LLM error flags
(`llm_parse_error` / `llm_validation_error` / `llm_unavailable`), hallucinated-URL
removal, cross-reference non-fatality, and the <2-source UNVERIFIABLE path.

---

## 3. Lint / type / import boundary

```bash
ruff check app/ tests/
ruff format --check app/ tests/
mypy app/ --ignore-missing-imports
lint-imports --config .importlinter   # NFR-13a — vendor SDKs only in providers/
```

---

## 4. Build the extension and load it

```bash
cd extension && npm run build && cd ..
# chrome://extensions → Developer mode → Load unpacked → extension/dist
# Copy the Extension ID into the backend .env:
#   ALLOWED_EXTENSION_ORIGIN=chrome-extension://<id>
```

---

## 5. Performance (live staging — real LLM + Serper)

```bash
export PERF_BASE_URL=https://<staging>.onrender.com
export EXTENSION_ORIGIN=chrome-extension://<id>
python -m pytest tests/performance/test_performance.py -v
python tests/performance/load_test.py
# Expect: p50<3.5s, p95<7.5s, cold<10s, 5-concurrent clean (0×500),
#         20-concurrent ≥90% valid / p95<15s. Cost $0 within free-tier quota.
```

Without `PERF_BASE_URL` the perf tests **skip** (they never run against a random
localhost). Cost (§16.8): read `estimated_cost_usd`/quota from the structured logs
over the 10 runs and record the observed value ($0 on free tier).

---

## 6. Golden set (live staging)

```bash
export GOLDEN_BASE_URL=https://<staging>.onrender.com
python scripts/run_golden.py
# Expect: overall ≥85%, no verdict type <70%, not >3pts below previous run.
# Appends a dated entry to tests/golden_set/results_history.json.
```

The seeded `tests/golden_set/claims.json` has 16 claims spanning all 5 verdict
types (VERIFIED / FALSE / DISPUTED / MISLEADING_CONTEXT / UNVERIFIABLE).

---

## 7. E2E flows + 20-page stability (Puppeteer, headful)

```bash
export EXTENSION_DIST_PATH=./extension/dist
cd tests/e2e
npx jest test_flows.spec.ts --testTimeout=60000
npx jest test_stability.spec.ts --testTimeout=600000
cd ../..
# Expect: E2E-FLOW-01…04 verdict flows pass; E2E-FLOW-05/AC-12 → 0 unhandled
# exceptions across 20 pages (5 news / 5 wiki / 5 social / 5 blog).
```

---

## 8. Observability

```bash
curl -fsS $PERF_BASE_URL/metrics | grep claimtrace_requests_total
# Then drive one real request and re-check the counter increments:
#   claimtrace_requests_total{status="200"}, claimtrace_verdict_total{verdict=...}

# PII audit with a sentinel + live logs:
curl -s -X POST "$PERF_BASE_URL/api/verify" \
  -H "Origin: $EXTENSION_ORIGIN" -H "Content-Type: application/json" \
  -d '{"highlighted_text":"UNIQUE_SENTINEL_HIGHLIGHT_STRING_12345 unemployment fell to 3.7 percent","source_url":"https://example.com/secret-path"}' >/dev/null
render logs --service claimtrace --num 200 | python scripts/audit_log_pii.py
# Expect: "PII audit passed — no highlighted_text, raw IPs, or content fields"
```

Confirm the UptimeRobot `/health` monitor is green (see `ops/keepalive.md`).

---

## 9. The single certifying command (§16.10)

```bash
export STAGING_URL=https://<staging>.onrender.com
export PROD_URL=https://<prod>.onrender.com
python scripts/release_checklist.py
# Expect: "ALL RELEASE GATES PASSED — clear to ship v1.0.0"
curl -fsS $PROD_URL/health   # {"status":"ok","version":"3.0.0"}
```

> Note: `/health` reports `version: "3.0.0"` (SRS schema version). The product
> release tag is `v1.0.0`. See PHASE9.md §6 Known Limitations.
