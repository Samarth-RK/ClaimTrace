# ClaimTrace — Phase 7 Manual Test Guide

Step-by-step commands and clicks to verify every Phase 7 check locally on Windows
(PowerShell). Phase 7 = Chrome MV3 Extension Core. Backend is unchanged from Phase 6.

> Conventions: run backend commands from the repo root `C:\Claude\ClaimTrace`.
> Run extension commands from `C:\Claude\ClaimTrace\extension`.
> The project venv is `.venv` (use `.\.venv\Scripts\python.exe`).

---

## 0. Prerequisites

```powershell
# Backend deps (once)
cd C:\Claude\ClaimTrace
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# Extension deps (once)
cd C:\Claude\ClaimTrace\extension
npm install
```

You will also need:
- Google Chrome.
- A populated `.env` at repo root (`GEMINI_API_KEY`, `SERPER_API_KEY`,
  `ALLOWED_EXTENSION_ORIGIN`, `LLM_PROVIDER=gemini`).
- `extension/.env` with `VITE_BACKEND_URL` (see §3).

---

## 1. Backend regression — nothing broke (must pass first)

```powershell
cd C:\Claude\ClaimTrace
.\.venv\Scripts\python.exe -m pytest tests/unit/ tests/integration/ tests/contract/ -q
```

**Expected:** `107 passed` (1 deprecation warning is fine). If anything fails, stop and
fix before continuing — Phase 7 changed no backend code, so a failure here is unrelated.

---

## 2. TypeScript is clean (gate: tsc --noEmit exits 0)

```powershell
cd C:\Claude\ClaimTrace\extension
npm run typecheck
```

**Expected:** no output errors, exit code 0.

```powershell
echo $LASTEXITCODE   # expect 0
```

---

## 3. Set the backend URL, then build (gate: vite build + dist structure)

```powershell
cd C:\Claude\ClaimTrace\extension

# Create extension/.env (gitignored). For a local backend use:
Set-Content -Path .env -Value "VITE_BACKEND_URL=http://localhost:8000" -Encoding utf8
# For the deployed backend instead:
# Set-Content -Path .env -Value "VITE_BACKEND_URL=https://<your>.onrender.com" -Encoding utf8

npm run build
```

**Expected:** Vite prints `✓ built in …` and emits `dist/`.

Verify the structure (gate):

```powershell
Get-ChildItem dist -Recurse | ForEach-Object {
  $_.FullName.Replace("$PWD\dist\","dist/")
}
```

**Expected to include:**
```
dist/manifest.json
dist/background.js
dist/content.js
dist/sidebar/index.html
dist/sidebar/sidebar-<hash>.js
```

> Note: `VITE_BACKEND_URL` is baked in at build time. If you change `.env`, rebuild.

---

## 4. Load the extension and pin its ID

1. Open `chrome://extensions`.
2. Toggle **Developer mode** (top-right).
3. Click **Load unpacked** → select `C:\Claude\ClaimTrace\extension\dist`.
4. Copy the **Extension ID** shown on the card (32 lowercase letters).
5. Put it in the backend `.env` at repo root:
   ```
   ALLOWED_EXTENSION_ORIGIN=chrome-extension://<your-extension-id>
   ```
6. (If testing against Render) set the same value in the Render dashboard.

> Without step 5, the backend returns **403 forbidden_origin** to the extension (NFR-15).

---

## 5. Start the backend (for local testing)

```powershell
cd C:\Claude\ClaimTrace
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000
```

Sanity check in another terminal:

```powershell
curl http://localhost:8000/health        # {"status":"ok","version":"3.0.0"}
```

> If you rebuilt the extension after editing `ALLOWED_EXTENSION_ORIGIN`, also reload the
> extension from `chrome://extensions` (click the circular reload icon on its card).

---

## 6. Manual smoke test (covers AC-13, AC-14, FR-3, FR-8)

Navigate to `https://en.wikipedia.org/wiki/Inflation`.

| #   | Action                                                 | Expected (spec ref)                                                                         |
|-----|--------------------------------------------------------|---------------------------------------------------------------------------------------------|
| 6.1 | Select 2–3 sentences from the article body             | Sidebar iframe slides in on the right **within ~300 ms** (FR-5, AC-13)                      |
| 6.2 | Wait up to ~10 s                                       | Raw `VerificationResult` JSON appears in the sidebar with a `"verdicts"` key (Phase 7 stub) |
| 6.3 | Observe the article layout                             | Page text/columns are **unchanged** — no reflow, no horizontal scrollbar (FR-6, AC-14)      |
| 6.4 | Click anywhere on the article (outside the sidebar)    | Sidebar closes (FR-8)                                                                       |
| 6.5 | Re-open, then press **Escape**                         | Sidebar closes (FR-8)                                                                       |
| 6.6 | Select fewer than 20 characters                        | **No** sidebar; a bottom-right toast: "select at least 20 characters" (FR-3)                |
| 6.7 | Select > 2000 characters                               | **No** sidebar; toast: "please select a shorter passage" (FR-3)                             |
| 6.8 | Right-click a selection → **"Verify with ClaimTrace"** | Same behaviour as 6.1 (FR-4b)                                                               |

---

## 7. Confirm the live POST fires (covers §6.1, NFR-15, NFR-16)

1. Right-click inside the sidebar → **Inspect** (opens DevTools for the iframe).
2. Go to the **Network** tab.
3. Trigger a verification (select text on the page).
4. Confirm:
   - `POST .../api/verify` → **Status 200** (or 422/429 for the edge cases below).
   - Request **Origin** header = `chrome-extension://<your-id>`.
   - Request has an **Idempotency-Key** header (a UUID).
   - Response JSON contains `{ "verdicts": [...], "request_id": "..." }`.
   - The request **body** contains `highlighted_text` — and it appears **nowhere** in the
     URL or console logs (NFR-12, NFR-20).

---

## 8. Edge-case checks (covers §5.2 / §10 UX paths)

| Trigger             | How                                                        | Expected sidebar text                                                              |
|---------------------|------------------------------------------------------------|------------------------------------------------------------------------------------|
| Rate limit          | Fire 21 verifications within an hour from the same IP      | "Too many requests — please wait before retrying." + retry seconds (429, AC-11)    |
| Non-English         | Select a long French/German passage                        | Verification fails with a 422 surfaced as an error line (`language_not_supported`) |
| No claims           | Select text with no falsifiable claims (e.g. pure opinion) | 422 surfaced as an error line (`no_claims`)                                        |
| Offline             | Stop the backend, then verify                              | "No connection — check your network and retry."                                    |
| Cross-origin iframe | Select text inside a cross-origin embed                    | Toast: "ClaimTrace can't read this selection." (FR-4a)                             |

---

## 9. Manifest / permission review (covers NFR-14, SEC-09)

```powershell
cd C:\Claude\ClaimTrace\extension
Get-Content dist\manifest.json
```

**Expected:**
- `"manifest_version": 3`
- `"permissions": ["activeTab", "contextMenus"]` — and **no** `host_permissions` key.
- `"content_security_policy".extension_pages` contains `script-src 'self'` and
  `object-src 'none'`, with **no** `unsafe-inline` / `unsafe-eval`.
- `web_accessible_resources` exposes `sidebar/index.html` + `sidebar/*`.

---

## 10. Automated E2E (optional; pre-release, needs headful Chrome + live backend)

These reproduce AC-13, AC-14 and the live-API checks via Puppeteer. They are a
pre-release gate (spec §16.6), not a per-commit check.

```powershell
# 1. Build the extension (section 3) and start the backend (section 5) first.
# 2. Install E2E deps (one time) — puppeteer + a test runner (jest/ts-jest) in tests/e2e.
cd C:\Claude\ClaimTrace\tests\e2e
npm install        # if a package.json is present here; otherwise create one with puppeteer + jest + ts-jest

# 3. Point the test at your build + backend + extension ID:
$env:EXTENSION_DIST_PATH = "C:\Claude\ClaimTrace\extension\dist"
$env:BACKEND_URL         = "http://localhost:8000"   # or your Render URL
$env:EXTENSION_ID        = "<your-extension-id>"

# 4. Run:
npx jest test_extension_core.spec.ts --testTimeout=30000
```

**Expected:** E2E-EXT-01…06 pass; E2E-API-01 (200, verdicts, < 7500 ms) and
E2E-API-05 (`/health` 200) pass.

> If `tests/e2e/` has no `package.json` yet, that scaffold (puppeteer + jest + ts-jest +
> a jest config) is set up here at first run — it is intentionally not part of the
> per-commit CI because it needs a real browser and a live backend.

---

## 11. Gate checklist (tick before declaring Phase 7 done)

- [ ] §1  backend: 107 passed
- [ ] §2  `npm run typecheck`: exit 0
- [ ] §3  `npm run build`: `dist/` has content.js, background.js, manifest.json, sidebar/
- [ ] §6.1 sidebar appears ≤ 300 ms (AC-13)
- [ ] §6.3 host layout unchanged (AC-14)
- [ ] §6.4/6.5 outside-click + Escape close (FR-8)
- [ ] §6.6 short selection → toast, no sidebar (FR-3)
- [ ] §6.8 context-menu path works (FR-4b)
- [ ] §7  POST /api/verify → 200, correct Origin + Idempotency-Key (§6.1)
- [ ] §9  manifest review: only activeTab + contextMenus (NFR-14)
- [ ] §10 (optional, pre-release) E2E suite green
