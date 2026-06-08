# Running & Checking ClaimTrace (quick guide)

A short, step-by-step guide to run the backend, load the extension, and confirm
the whole thing works. Commands assume Windows; use `.venv/Scripts/activate`
(PowerShell: `.venv\Scripts\Activate.ps1`). On macOS/Linux use `.venv/bin/activate`.

---

## 1. One-time setup

```bash
# Backend deps (in a virtualenv)
python -m venv .venv
source .venv/Scripts/activate
pip install -r requirements.txt

# Config: copy and fill in keys
cp .env.example .env
```

Edit `.env` and set at minimum:
- `GEMINI_API_KEY=` your Google AI Studio key
- `SERPER_API_KEY=` your serper.dev key
- `ALLOWED_EXTENSION_ORIGIN=chrome-extension://<your-extension-id>` (you get the
  id in step 4 — use a placeholder for now)
- `GEMINI_MODEL=gemini-2.5-flash` (already the default; **do not use 2.0** — it has
  no free quota). `gemini-2.5-flash-lite` is faster if you hit rate limits.

> Running **locally**? The default §13.2 timeouts are tuned for deployed Render
> (low latency). Against remote APIs they can be tight and drop evidence. Set
> generous budgets in `.env` (already listed there, commented) — e.g.
> `SERPER_SOFT_TIMEOUT_S=10`, `PER_CLAIM_HARD_TIMEOUT_S=90`, `RANKING_SOFT_TIMEOUT_S=15`,
> `CONTEXT_SOFT_TIMEOUT_S=15`, `INTRA_SOFT_TIMEOUT_S=15`, `VERDICT_JUDGE_TIMEOUT_S=20`.

---

## 2. Run the backend

```bash
python -m uvicorn app.main:app --port 8000 --log-level info
```

Health checks (in another terminal):
```bash
curl http://localhost:8000/health     # {"status":"ok","version":"3.0.0"}
curl http://localhost:8000/ready       # {"status":"ready",...}  (validates keys present)
curl http://localhost:8000/metrics | grep claimtrace_requests_total
```

---

## 3. Test the API directly (no extension needed)

The `Origin` header must match `ALLOWED_EXTENSION_ORIGIN` in your `.env`:

```bash
curl -s -X POST http://localhost:8000/api/verify \
  -H "Origin: chrome-extension://<your-extension-id>" \
  -H "Content-Type: application/json" \
  -d '{"highlighted_text":"The Eiffel Tower is located in Paris, France.","source_url":"https://example.com"}' \
  --max-time 120
```

Expected: a JSON `VerificationResult` with `verdicts[]` — e.g. `VERIFIED` with
cited `sources`. Try a false claim (e.g. "The Great Wall of China is the only
man-made structure visible from the Moon with the naked eye.") → expect `FALSE`.

> Repeating the **same** text returns `cache_hit:true` (cached). Change the text
> or restart uvicorn to force a fresh run.

---

## 4. Build and load the Chrome extension

```bash
cd extension
npm install
npm run build          # outputs extension/dist
```

In Chrome: `chrome://extensions` → enable **Developer mode** → **Load unpacked** →
select `extension/dist`. Copy the **Extension ID** shown on the card and put it in
the backend `.env` as `ALLOWED_EXTENSION_ORIGIN=chrome-extension://<that-id>`, then
**restart uvicorn** (step 2).

---

## 5. End-to-end check in the browser

1. Open any article page (e.g. a Wikipedia or news page).
2. Highlight a sentence that states a fact.
3. The ClaimTrace sidebar opens on the right, shows the loading stages, then
   renders per-claim verdict cards (verdict badge, confidence, sources, reasoning).
4. Verify the sidebar resolves to one of: verdict cards, an error card, a
   request-error with Retry, or the "no claims / English-only" message — never a
   hang.

---

## 6. Run the test suites

```bash
# Backend (fast, fully mocked — no API keys needed)
python -m pytest tests/unit tests/integration tests/contract tests/security -q
#   → 135 passed

# Frontend
cd extension && npm run test && npm run typecheck && cd ..
#   → 22 passed, tsc clean

# Lint / types / import boundary
ruff check app/ tests/ && mypy app/ --ignore-missing-imports
lint-imports --config .importlinter
```

Live, pre-release gates (need a deployed staging URL + real keys) — see
`docs/Phase9/phase9_manual_test_guide.md`:
```bash
PERF_BASE_URL=$STAGING   python -m pytest tests/performance -q
GOLDEN_BASE_URL=$STAGING python scripts/run_golden.py
STAGING_URL=$STAGING PROD_URL=$PROD python scripts/release_checklist.py
```

---

## 7. Quick troubleshooting

| Symptom | Cause / fix |
|---|---|
| `503 {"error":"llm_unavailable"}` | LLM provider unreachable (quota/outage). Check `GEMINI_MODEL=gemini-2.5-flash` (2.0 has no free quota); wait if rate-limited; or set `GEMINI_RPM_LIMIT` lower. |
| `403 {"error":"forbidden_origin"}` | The request `Origin` ≠ `ALLOWED_EXTENSION_ORIGIN`. Fix the header / `.env` and restart. |
| `422 {"error":"no_claims"}` | The text had no verifiable factual claim — try a more factual sentence. |
| `422 {"error":"language_not_supported"}` | Non-English input (English only in V1). |
| `429 {"error":"rate_limit_exceeded"}` | >20 requests/hour from your IP. Wait or raise `RATE_LIMIT_PER_HOUR`. |
| All verdicts `UNVERIFIABLE`, 0 sources, logs say "soft timeout" | Local latency exceeding the timeout budgets — raise the `*_TIMEOUT_S` vars (step 1). |
| `/ready` returns 503 | A required env var is missing — read the `reason` field. |

For a deeper status snapshot and the diagnosis history, see
`docs/Phase9/HANDOFF.md`.
