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

**Expected:** `107 passed` (1 deprecation warning is fine). Phase 8 changed no backend
code, so a failure here is unrelated to Phase 8.

---

## 2. Component tests (Vitest, jsdom) — AC-15…19

```powershell
cd C:\Claude\ClaimTrace\extension
npm test
```

**Expected:** `Test Files 1 passed`, `Tests 15 passed`. The 15 cover:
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

> Note: the AC-19 component test renders `RequestError` directly with the message
> hard-coded. It proves the *rendering* is correct. The *wiring* from a real backend
> 422 is verified in §7 (and currently has a known gap — see §9 / PHASE8.md F-1).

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

| Scenario | How to trigger | Expected |
|---|---|---|
| **Per-claim error (FR-34, AC-18)** | Stop the backend mid-pipeline, or select text that yields a claim whose search fails | The failed claim shows a red **error card** ("…for this claim.") while the other claims still render normally |
| **Rate limit (FR-35)** | Send > `RATE_LIMIT_PER_HOUR` requests/hour from the same IP | "Too many requests — please wait before trying again." + "Please wait N seconds…" + **Retry** button |
| **Network error** | Stop the backend, then verify a selection | "No connection — check your network and retry." + **Retry** |
| **Retry (FR-35)** | On any retryable error screen, click **Retry** | The same captured text is re-verified (no re-selection needed) |
| **No claims** | Select an opinion-only passage ("I think this is the best film ever made, honestly.") | See §9 — currently shows the generic failure screen (known gap F-1) |
| **Non-English (AC-19)** | Select a long French/Spanish passage | See §9 — should show "ClaimTrace currently supports English text only." (known gap F-1) |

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

## 9. Known gap to be aware of while testing (PHASE8.md F-1)

The **non-English (AC-19)** and **no-claims** paths currently show the **generic**
"Verification failed — please try again." screen **with a Retry button**, instead of
the intended non-retryable English-only / no-claims message.

**Why:** the backend raises `HTTPException(422, detail="…")`, whose body is
`{"detail": "…"}`. The frontend keys on the response body's `error` field
(`errorCode === "language_not_supported"`), which is absent, so it falls through to the
generic branch. This is a **Phase 9 backend fix** (emit the §6.1 `{"error": …}`
envelope); the frontend needs no change. See `PHASE8.md` §7 F-1 and the Phase 9 task
list. Until then, treat AC-19 as verified at the component level (§2) only.

---

## 10. Phase 8 gate summary

| Gate | Where | Status |
|---|---|---|
| Vitest AC-15…19 | §2 | automated ✅ |
| `tsc --noEmit` | §3 | automated ✅ |
| `vite build` | §3 | automated ✅ |
| Backend regression (107) | §1 | automated ✅ |
| Frozen Phase 7 layer | §4 | automated ✅ |
| 5 live articles render | §6 | manual |
| Per-claim error isolation (AC-18) | §7 | manual + Vitest ✅ |
| AC-19 end-to-end | §7, §9 | **blocked by F-1 → Phase 9** |
| E2E-EXT-02, AC-15/16/17-live, AC-23 | §8 | manual (pre-release) |
