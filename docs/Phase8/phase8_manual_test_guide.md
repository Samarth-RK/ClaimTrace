# ClaimTrace — Phase 8 Manual Test Guide

Step-by-step commands and clicks to verify every Phase 8 check locally on Windows
(PowerShell). Phase 8 = Sidebar UI. The backend and the Phase 7 capture/network layer
are unchanged.

> Conventions: run backend commands from the repo root `C:\Claude\ClaimTrace`.
> Run extension commands from `C:\Claude\ClaimTrace\extension`.
> The project venv is `.venv` (use `.\.venv\Scripts\python.exe`).

---

## 0. Prerequisites

```powershell
# Backend deps (once)
cd C:\Claude\ClaimTrace
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# Extension deps (once) — installs vitest, jsdom, @testing-library, @axe-core/puppeteer
cd C:\Claude\ClaimTrace\extension
npm install
```

You will also need:
- Google Chrome.
- A populated `.env` at repo root (`GEMINI_API_KEY`, `SERPER_API_KEY`,
  `ALLOWED_EXTENSION_ORIGIN`, `LLM_PROVIDER=gemini`).
- `extension/.env` with `VITE_BACKEND_URL` (e.g. `http://localhost:8000`).

---

## 1. Backend regression — nothing broke (must pass first)

```powershell
cd C:\Claude\ClaimTrace
.\.venv\Scripts\python.exe -m pytest tests/unit/ tests/integration/ tests/contract/ -q
```

**Expected:** `109 passed` (1 deprecation warning is fine). Phase 8 added CT-08/CT-09
(the §6.1 422 error-envelope contract tests) and the F-1 backend fix in `app/main.py`.
To run just the 422 envelope checks: `... -m pytest tests/contract -q -k "ct_02 or ct_08 or ct_09"`.

---

## 2. Component tests (Vitest, jsdom) — AC-15…19

```powershell
cd C:\Claude\ClaimTrace\extension
npm test
```

**Expected:** `Test Files 2 passed`, `Tests 19 passed` (15 component + 4 `resultState`).
The component tests cover:
- **AC-15** — `VerdictBadge` renders all 5 verdicts with the correct `data-verdict`
  attribute (the CSS keys its colour on this attribute); 5 distinct values.
- **ConfidenceMeter** — `0.78`→`78%` with `role="meter"`; clamps `1.5`→`100`.
- **AC-17** — every `SourceList` anchor has `target="_blank"` + `rel="noopener
  noreferrer"` + an `http(s)` href.
- **AC-16** — `ReasoningPanel` is collapsed by default, expands to reveal all 7 chain
  fields, collapses again; arbiter note shows for DISPUTED.
- **AC-18** — an errored claim renders an `alert` error card; 5 valid + 1 error card
  all render as articles (sibling isolation).
- **AC-19** — `RequestError` shows the English-only message with **no** Retry button;
  retryable failures show Retry and fire `onRetry`.

The `resultState` tests cover **FR-35**: a top-level retry message when *all* claims
fail (timeout vs mixed), and `null` (normal card list) otherwise.

> The end-to-end AC-19 wiring (real 422 → English-only message) is now also locked by
> backend contract test **CT-08** (see §1). The component test proves the rendering;
> CT-08 proves the backend emits `error="language_not_supported"`.

---

## 3. TypeScript + build gates

```powershell
cd C:\Claude\ClaimTrace\extension
npm run typecheck      # tsc --noEmit
npm run build          # tsc --noEmit && vite build && copy manifest
```

**Expected:**
- `typecheck` exits 0, no output.
- `build` emits `dist/sidebar/index.html`, `dist/assets/sidebar-<hash>.css`,
  `dist/sidebar/sidebar-<hash>.js`, plus `dist/content.js`, `dist/background.js`,
  `dist/manifest.json`.

---

## 4. Confirm the Phase 7 layer is frozen

```powershell
cd C:\Claude\ClaimTrace
git diff --stat extension/content.ts extension/background.ts `
  extension/manifest.json extension/vite.config.ts extension/sidebar/api.ts
```

**Expected:** no output (these files are unchanged in Phase 8).

---

## 5. Load the unpacked extension

1. Build (§3) so `extension/dist/` is current.
2. Chrome → `chrome://extensions` → enable **Developer mode**.
3. **Load unpacked** → select `C:\Claude\ClaimTrace\extension\dist`.
4. Copy the assigned **Extension ID**.
5. Put it in the repo-root `.env`:
   `ALLOWED_EXTENSION_ORIGIN=chrome-extension://<THE_ID>`
6. Start the backend:
   ```powershell
   cd C:\Claude\ClaimTrace
   .\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000
   ```
7. After any `dist/` rebuild, click the **reload** icon on the ClaimTrace card.

---

## 6. Visual gate — 5 live articles (§12 Phase 8)

For each of five page types — a news story, a Wikipedia page, a blog post, a
stats/government page, a social post — select 2–3 factual sentences and confirm:

- [ ] **LoadingState (FR-7):** all five stages appear and advance:
      `Extracting claims → Retrieving evidence → Ranking sources →
      Analysing context & conflicts → Synthesising verdicts`.
- [ ] **One ClaimCard per claim (FR-30):** claim text, a coloured verdict badge,
      a confidence percentage, and a one-sentence summary.
- [ ] **VerdictBadge colours (FR-33, AC-15):** VERIFIED green, FALSE red,
      DISPUTED amber, MISLEADING_CONTEXT orange, UNVERIFIABLE gray.
- [ ] **Reasoning panel (FR-31, AC-16):** "How we decided" expands to show all seven
      reasoning steps (+ Arbiter when present) and the source list.
- [ ] **Sources (FR-31, FR-32, AC-17):** each source shows a credibility score + role;
      clicking opens the real URL in a **new tab**.
- [ ] **Inter-claim conflict banner (FR-29):** appears once at the top only when the
      result has `inter_claim_conflicts`.
- [ ] **Keyboard (FR-8a, AC-23):** Tab moves through close button → reasoning toggles →
      source links; focus rings are visible; Enter toggles the panel.
- [ ] **Close behaviour (Phase 7 intact):** the ✕ button, clicking outside, and Escape
      all close the sidebar.

---

## 7. Edge-case UX paths

| Scenario                           | How to trigger                                                                        | Expected                                                                                                      |
|------------------------------------|---------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------|
| **Per-claim error (FR-34, AC-18)** | Stop the backend mid-pipeline, or select text that yields a claim whose search fails  | The failed claim shows a red **error card** ("…for this claim.") while the other claims still render normally |
| **Rate limit (FR-35)**             | Send > `RATE_LIMIT_PER_HOUR` requests/hour from the same IP                           | "Too many requests — please wait before trying again." + "Please wait N seconds…" + **Retry** button          |
| **Network error**                  | Stop the backend, then verify a selection                                             | "No connection — check your network and retry." + **Retry**                                                   |
| **Retry (FR-35)**                  | On any retryable error screen, click **Retry**                                        | The same captured text is re-verified (no re-selection needed)                                                |
| **All claims time out (FR-35)**    | Throttle/stall the backend so every claim hits the per-claim timeout                  | A single top-level "Verification timed out — please try again." with **Retry** (not N error cards)            |
| **No claims**                      | Select an opinion-only passage ("I think this is the best film ever made, honestly.") | "No verifiable factual claims were found in your selection." — **no** Retry (non-retryable)                   |
| **Non-English (AC-19)**            | Select a long French/Spanish passage                                                  | "ClaimTrace currently supports English text only." — **no** Retry (non-retryable). Fixed end-to-end (F-1)     |

---

## 8. E2E + axe-core (browser, AC-15/16/17-live/23, E2E-EXT-02)

The E2E spec `tests/e2e/test_sidebar_ui.spec.ts` uses Puppeteer + `@axe-core/puppeteer`.
`tests/e2e/` has **no runner scaffold yet** (same as Phase 7) — set one up first:

```powershell
cd C:\Claude\ClaimTrace\tests\e2e
npm init -y
npm i -D puppeteer @axe-core/puppeteer jest ts-jest typescript @types/jest @types/node

$env:EXTENSION_DIST_PATH = "..\..\extension\dist"
$env:EXTENSION_ID = "<your-extension-id>"
$env:BACKEND_URL = "http://localhost:8000"     # or your Render URL

npx jest test_sidebar_ui.spec.ts --testTimeout=40000
```

**Expected:**
- **E2E-EXT-02** — at least one ClaimCard badge renders.
- **AC-15** — all five `data-verdict` values present; ≥ 5 distinct badge background
  colours computed.
- **AC-16** — first reasoning panel toggles `aria-expanded` false→true; region appears.
- **AC-23 (axe)** — 0 critical WCAG 2 A/AA violations (any criticals are printed).
- **AC-23 (keyboard)** — focus reaches an interactive element inside the frame.
- **AC-17 (live)** — runs a real verification against `BACKEND_URL` and HEAD-checks the
  returned source URLs (needs a reachable backend + API keys).

> Headful Chrome is required (`headless: false`) because MV3 extensions don't load in
> headless mode.

---

## 9. Resolved findings (was a known gap — now fixed)

- **F-1 (AC-19 / 422 envelope) — FIXED.** `app/main.py` now returns the §6.1
  `{"error", "detail", "request_id"}` body for all 422s (language / no-claims via
  `JSONResponse`; body validation via a `RequestValidationError` handler). The frontend
  (`api.ts` reads `body.error`) needed no change. Non-English now shows "ClaimTrace
  currently supports English text only." with no Retry. Locked by CT-02/CT-08/CT-09.
- **F-3 (FR-35 all-claims-failed retry) — FIXED.** `lib/resultState.ts` +
  `renderSuccess()` in `main.tsx` show a single top-level Retry when every claim failed.
  Locked by `lib/__tests__/resultState.test.ts`.

Deferred (non-urgent, Phase 9): extension eslint/prettier + CI job, the `tests/e2e/`
runner scaffold.

---

## 10. Phase 8 gate summary

| Gate                                    | Where  | Status                                |
|-----------------------------------------|--------|---------------------------------------|
| Vitest AC-15…19 + FR-35 helper (19)     | §2     | automated ✅                          |
| `tsc --noEmit`                          | §3     | automated ✅                          |
| `vite build`                            | §3     | automated ✅                          |
| Backend regression + 422 envelope (109) | §1     | automated ✅                          |
| Frozen Phase 7 layer                    | §4     | automated ✅                          |
| 5 live articles render                  | §6     | manual                                |
| Per-claim error isolation (AC-18)       | §7     | manual + Vitest ✅                    |
| AC-19 end-to-end (422 → English-only)   | §7, §9 | Vitest + CT-08 ✅; browser E2E manual |
| E2E-EXT-02, AC-15/16/17-live, AC-23     | §8     | manual (pre-release)                  |
