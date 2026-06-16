# ClaimTrace — Phase 7 Verification and Audit Artifact

**Phase:** 7 — Chrome Extension Core
**Status:** COMPLETE (automated gates pass; E2E gate is a manual/pre-release step — see §9)
**Spec version:** ClaimTrace SRS v3.0
**Relevant spec sections:** §2.1, §5.1, §5.2, §6.1, §6.5, §7.1–§7.8, §12 Phase 7, §15.5, §20, FR-1…FR-8a, FR-4b, NFR-14, NFR-15, NFR-16, NFR-18, NFR-19, NFR-20, AC-13, AC-14
**Gate tests:** AC-13, AC-14, E2E-EXT-01…06, E2E-API-01, E2E-API-05
**Branch:** phase7
**Commit:** `26ba4f7` (implementation); this audit folded into the audit commit

---

## 1. Scope

Phase 7 delivers the **Chrome MV3 extension core** — the client half of ClaimTrace.
It is the first phase where a real browser captures user text and issues a live
`POST /api/verify` against the Phase 6 backend.

What Phase 7 covers (per §12 Phase 7):

- MV3 manifest with `activeTab` + `contextMenus` only, inline-script-blocking CSP,
  sidebar exposed via `web_accessible_resources`.
- `mouseup` capture (150 ms debounced) **and** the right-click "Verify with
  ClaimTrace" context-menu path — both routed through one validation pipeline.
- HTML strip + whitespace normalisation, 20–2000 char length gate with inline toasts.
- Synchronous sidebar **iframe injection** (≤ 300 ms), fully CSS-isolated from the host.
- Origin-validated `postMessage` bridge between content script and sidebar, with a
  `SIDEBAR_READY` handshake before the verify payload is sent.
- Outside-click + `Escape` close, with fetch cancellation owned by the sidebar's
  `AbortController`.
- A typed `fetch` wrapper (`api.ts`) and a frontend type mirror (`types.ts`) of the
  backend `VerificationResult`.
- A Vite multi-entry MV3 build (`content.js`, `background.js`, `sidebar/`).
- Puppeteer E2E spec covering AC-13/AC-14 and the live-API checks.

**Explicitly deferred to Phase 8 (Sidebar UI)** — and therefore *not* defects here:
the FR-7 five-stage loading indicator, full FR-8a ARIA / keyboard navigation, the
FR-30…FR-35 component tree (ClaimCard, VerdictBadge, ConfidenceMeter, SourceList,
ReasoningPanel, ErrorCard, Retry). Phase 7's `main.tsx` is a deliberate stub that
renders the raw `VerificationResult` JSON to prove the round-trip works.

---

## 2. Files Delivered

| File                                    | Change        | Purpose                                                                                                                                                     |
|-----------------------------------------|---------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `extension/manifest.json`               | **rewritten** | MV3, `permissions: ["activeTab","contextMenus"]`, no `host_permissions`, CSP `script-src 'self'; object-src 'none';`, sidebar in `web_accessible_resources` |
| `extension/background.ts`               | **new**       | Context-menu registration on install + relay to active tab via `chrome.tabs.sendMessage`                                                                    |
| `extension/content.ts`                  | **new**       | Capture → validate → strip → inject iframe → postMessage bridge → close behaviour                                                                           |
| `extension/sidebar/index.html`          | **new**       | React 18 mount shell; no inline scripts (CSP-safe)                                                                                                          |
| `extension/sidebar/main.tsx`            | **new**       | SIDEBAR_READY handshake, VERIFY_REQUEST listener, AbortController lifecycle, idle/loading/success/error state machine, Phase 7 stub render                  |
| `extension/sidebar/api.ts`              | **new**       | Typed `verify()` fetch wrapper, `VerifyError`, Idempotency-Key, signal propagation, no PII logging                                                          |
| `extension/sidebar/types.ts`            | **new**       | Frontend mirror of `VerificationResult` + nested types + postMessage contract types                                                                         |
| `extension/vite.config.ts`              | **new**       | MV3 multi-entry build (content/background flat, sidebar HTML SPA); `VITE_BACKEND_URL` define                                                                |
| `extension/tsconfig.json`               | **new**       | Strict TS for extension code; `types: ["chrome","vite/client"]`                                                                                             |
| `extension/tsconfig.node.json`          | **new**       | Node-typed config for `vite.config.ts` (see §8 Decision 1)                                                                                                  |
| `extension/package.json`                | **new**       | React 18 deps + `dev`/`build`/`typecheck` scripts                                                                                                           |
| `extension/.env.example`                | **new**       | `VITE_BACKEND_URL` template (real `.env` gitignored)                                                                                                        |
| `tests/e2e/test_extension_core.spec.ts` | **new**       | E2E-EXT-01…06, E2E-API-01, E2E-API-05 (Puppeteer)                                                                                                           |
| `CLAUDE.md`                             | **modified**  | Phase 7 row → COMPLETE; build phase → 7; active phase → 8                                                                                                   |

The placeholder `extension/content.js` / `extension/background.js` / `manifest.json`
from Phase 0 are superseded; the compiled `dist/content.js` + `dist/background.js` are
the loaded artifacts (the source is now TypeScript per the §12 "Vite MV3 React 18 build"
directive). `dist/` is gitignored.

No backend files changed in Phase 7.

---

## 3. Architecture

```
                       ┌─────────────────────────── host page ───────────────────────────┐
 user selects text →   │  content.ts (content script, isolated world)                     │
   or right-click      │   • mouseup (150 ms debounce)  • contextMenus relay              │
                       │   • stripHtmlAndNormalise → length gate (20–2000)                │
                       │   • injectSidebar()  ── position:fixed host <div> + <iframe> ──┐  │
                       └───────────────────────────────────────────────────────────────┼──┘
   background.ts                                                                         │
   (service worker)  ── onClicked → chrome.tabs.sendMessage(CONTEXT_MENU_VERIFY) ─────────┘
                                                                                         │
                          postMessage bridge (origin-validated both sides)               ▼
                       ┌──────────────────────────── sidebar iframe (chrome-extension://) ┐
                       │  main.tsx                                                         │
                       │   1. on mount → postMessage(SIDEBAR_READY) to parent             │
                       │   2. on VERIFY_REQUEST → api.verify(text, url, signal)           │
                       │   3. fetch POST /api/verify  ── Idempotency-Key, Origin auto ──► backend
                       │   4. render JSON stub (Phase 8 replaces with ClaimCard tree)     │
                       └───────────────────────────────────────────────────────────────┘
```

### 3.1 The handshake (why SIDEBAR_READY exists)

The content script cannot postMessage the payload until the iframe's React app is
mounted and listening. So the flow is:

1. `injectSidebar()` appends the iframe (synchronous; AC-13 budget).
2. The iframe loads, React mounts, `main.tsx` posts `SIDEBAR_READY` to `window.parent`.
3. `content.ts` receives `SIDEBAR_READY` (origin-checked) and only **then** calls
   `sendVerifyRequest()` with `VERIFY_REQUEST`.
4. `main.tsx` receives `VERIFY_REQUEST` (origin-checked) and fires `verify()`.

This removes the race where a payload is posted before the listener exists.

### 3.2 Ownership of the abort lifecycle

The content script owns the **DOM** lifecycle (inject/remove). The sidebar owns the
**fetch** lifecycle. `removeSidebar()` deletes the iframe → React unmounts → the
`useEffect` cleanup calls `abortRef.current.abort()` → the in-flight fetch is cancelled
(FR-8). The content script never touches the AbortController directly.

---

## 4. Requirements Map (FR / NFR → implementation)

| Req    | Requirement                                                                         | Where                                                                                         | Status                |
|--------|-------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------|-----------------------|
| FR-1   | Highlight any text on any page                                                      | `content_scripts matches ["<all_urls>"]` + `mouseup` listener                                 | ✅                    |
| FR-2   | Capture on `mouseup` ≤ 200 ms; 150 ms debounce                                      | `document.addEventListener("mouseup", …)`, `setTimeout(…, 150)`                               | ✅                    |
| FR-3   | Reject < 20 / > 2000 chars w/ inline msg; all-whitespace ignored silently           | `processText()` length gate + `showInlineMessage()`; `cleaned.length === 0` → silent return   | ✅                    |
| FR-4   | Strip HTML + normalise whitespace before send                                       | `stripHtmlAndNormalise()`                                                                     | ✅                    |
| FR-4a  | Same-origin iframe captured; cross-origin → "ClaimTrace can't read this selection." | `mouseup` handler reads `activeElement.contentWindow.getSelection()`, `catch` → inline msg    | ✅                    |
| FR-4b  | Right-click "Verify with ClaimTrace" → identical capture path                       | `background.ts` contextMenu + `content.ts onMessage` → `processText()`                        | ✅                    |
| FR-5   | Inject sidebar iframe ≤ 300 ms of valid capture                                     | `injectSidebar()` synchronous                                                                 | ✅                    |
| FR-6   | Sidebar fully isolated (own document, host CSS can't reach in)                      | `<iframe src=getURL(...)>`, all host styles inline on the host `<div>`                        | ✅                    |
| FR-7   | Five-stage loading indicator                                                        | **Phase 8** (stub shows "Verifying claims…")                                                  | ⏭ deferred            |
| FR-8   | Close on outside-click / Escape; abort in-flight                                    | `mousedown` outside + `keydown` Escape → `removeSidebar()`; abort via unmount                 | ✅                    |
| FR-8a  | Keyboard-navigable + screen-reader labelled                                         | Partial (close-button `aria-label`, iframe `role=dialog`/`aria-modal`); full a11y **Phase 8** | ⏭ deferred            |
| NFR-14 | Only `activeTab` + `contextMenus`; no host_permissions                              | `manifest.json permissions`                                                                   | ✅                    |
| NFR-15 | CORS pinned to extension origin (backend)                                           | backend `OriginCheckMiddleware` + `CORSMiddleware`; extension sends Origin automatically      | ✅ (backend, Phase 6) |
| NFR-16 | postMessage validates `event.origin` both sides                                     | `content.ts` + `main.tsx` both `if (event.origin !== EXTENSION_ORIGIN) return;`               | ✅                    |
| NFR-18 | CSP blocks inline scripts                                                           | `content_security_policy.extension_pages` (no `unsafe-inline`/`unsafe-eval`)                  | ✅                    |
| NFR-19 | 8 KB body limit / 422                                                               | backend (client also caps at 2000 chars)                                                      | ✅ (backend)          |
| NFR-20 | User text isolated as data; never in URL/log                                        | `api.ts` puts text in body only; no PII logging                                               | ✅                    |
| §6.5   | postMessage contract (VERIFY_REQUEST / CLOSE_SIDEBAR / SIDEBAR_READY)               | `types.ts` + both bridges                                                                     | ✅                    |
| §6.1   | `POST /api/verify {highlighted_text, source_url}` + Idempotency-Key                 | `api.ts verify()`                                                                             | ✅                    |

---

## 5. Contract Consistency Audit (frontend ↔ backend)

`types.ts` is a hand-maintained mirror (the sidebar is a separate Vite bundle and
cannot import `app/models.py`). Verified field-by-field against `app/models.py`:

| Backend model                                                      | Frontend interface                          | Result                                                 |
|--------------------------------------------------------------------|---------------------------------------------|--------------------------------------------------------|
| `VerifyRequest{highlighted_text, source_url}`                      | request body in `api.ts`                    | ✅ exact                                               |
| `VerificationResult` (8 fields)                                    | `VerificationResult`                        | ✅ exact (`timestamp: datetime`→`string` ISO, correct) |
| `ClaimVerdict` (9 fields)                                          | `ClaimVerdict`                              | ✅ exact                                               |
| `ReasoningChain` (8 fields)                                        | `ReasoningChain`                            | ✅ exact                                               |
| `RankedSource` (14 fields incl. `domain_unknown`)                  | `RankedSource`                              | ✅ exact                                               |
| `ConflictPair` (6 fields)                                          | `ConflictPair`                              | ✅ exact                                               |
| 429 `{error, retry_after_seconds, request_id}` + `Retry-After` hdr | `api.ts` reads `body.error` + `Retry-After` | ✅                                                     |
| 403 `{error: "forbidden_origin"}`                                  | surfaced via `VerifyError.errorCode`        | ✅                                                     |
| 422 `{detail: …}`                                                  | surfaced via status                         | ✅                                                     |

**Resolved (D3):** backend `RankedSource.domain_unknown: bool = False` is always present
in the serialised payload. The frontend type was initially `domain_unknown?: boolean`
(optional); it was tightened to required `domain_unknown: boolean` during this audit so
the mirror is now exact. `tsc --noEmit` remains clean.

---

## 6. Gate Results

| Gate                                  | Method                                                                               | Result                  |
|---------------------------------------|--------------------------------------------------------------------------------------|-------------------------|
| `tsc --noEmit` exits 0                | `npm run typecheck` (extension/)                                                     | ✅ PASS (0 errors)      |
| `vite build` produces correct `dist/` | `npm run build`                                                                      | ✅ PASS                 |
| `dist/` structure                     | `content.js`, `background.js`, `manifest.json`, `sidebar/index.html`, `sidebar/*.js` | ✅ all present          |
| Backend regression                    | `pytest tests/unit tests/integration tests/contract -q`                              | ✅ 107 passed, 0 failed |
| AC-13 sidebar ≤ 300 ms                | E2E-EXT-01                                                                           | ⏳ manual (see §9)      |
| AC-14 host layout unchanged           | E2E-EXT-03                                                                           | ⏳ manual (see §9)      |
| E2E-EXT-02/04/05/06                   | Puppeteer                                                                            | ⏳ manual (see §9)      |
| E2E-API-01 / E2E-API-05               | Puppeteer + live Render                                                              | ⏳ manual (see §9)      |

`dist/` contents at audit time:
```
dist/manifest.json
dist/background.js
dist/content.js
dist/sidebar/index.html
dist/sidebar/sidebar-<hash>.js
```

---

## 7. Audit Findings

### 7.1 Consistent with spec
- Manifest permissions are *exactly* `["activeTab","contextMenus"]` — satisfies NFR-14
  and the SEC-09 manifest review. No `host_permissions` key exists.
- CSP `script-src 'self'; object-src 'none';` contains no `unsafe-inline`/`unsafe-eval`
  (NFR-18); `index.html` uses only an external `type="module"` script (CSP-safe).
- Origin validation present on **both** receivers (NFR-16, §6.5). The one outbound
  `"*"` targetOrigin (sidebar→parent `SIDEBAR_READY`) is safe: it carries no data and
  the receiver (`content.ts`) validates `event.origin === EXTENSION_ORIGIN` before acting.
- Both capture paths (mouseup, context menu) funnel through the single `processText()`
  validation gate — FR-4b's "identical capture path" requirement is met literally.
- Sidebar isolation is via a real iframe with its own document; the host `<div>` uses
  `position: fixed` and never mutates `document.body` (FR-6, AC-14 by construction).

### 7.2 Findings / nits (non-blocking)
1. **`domain_unknown` optional vs required** in `types.ts` — **RESOLVED** during this audit
   (D3): tightened to required `boolean` for an exact mirror.
2. **CI does not yet build/typecheck the extension.** Spec §19 says the `typecheck`
   job should run `tsc --noEmit` for the extension and the `build` job should run
   `vite build`; `lint` should run eslint/prettier. The current `.github/workflows/ci.yml`
   is Python-only. The extension currently passes both locally, but nothing *enforces*
   it on push. → Decision D1 (§8).
3. **No eslint/prettier config for the extension.** Spec §19 lint job references them.
   Not created in Phase 7 (the prompt did not ask for it). → Decision D2 (§8).
4. **`vite.config.ts` is excluded from `npm run typecheck`.** It is typed by
   `tsconfig.node.json` but the `typecheck` script only invokes the app `tsconfig.json`
   (which excludes it). So a type error *in the vite config itself* would surface only at
   build time, not at `npm run typecheck`. Minor.
5. **E2E spec is not wired into any runner.** It needs headful Chrome + a deployed
   backend + its own `npm install` in `tests/e2e/` (puppeteer, jest). This matches
   spec §16.6 (E2E = pre-release, real LLM), so it is correct that it is out of the
   per-commit CI — but it does mean AC-13/AC-14 are verified manually, not in CI.

### 7.3 No architecture drift
No agent count/order change, no backend change, no new permission beyond the two the
spec authorises. Rule 7 (no architecture drift) holds.

---

## 8. Decisions Required

| #      | Decision                                                 | Options                                                           | Recommendation                                                                                                                          |
|--------|----------------------------------------------------------|-------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------|
| **D1** | Enforce extension `tsc`/`vite build` in CI (spec §19)?   | (a) Add an `extension` CI job now; (b) defer to Phase 9 hardening | **DECIDED: defer to Phase 9.** Build is verified locally; Phase 8 touches the same files; the Phase 9 hardening phase wires the CI job. |
| **D2** | Add eslint/prettier config for the extension (spec §19)? | (a) Add now; (b) add in Phase 8                                   | **DECIDED: Phase 8** — added alongside the real component tree where linting pays off most.                                             |
| **D3** | Tighten `domain_unknown` to required in `types.ts`?      | (a) make required `boolean`; (b) leave optional                   | **DECIDED + DONE:** tightened to required `boolean` during this audit; `tsc --noEmit` clean.                                            |
| **D4** | E2E gate (AC-13/14, E2E-EXT/API) execution               | Manual pre-release run vs. block phase                            | **Accept as manual** — consistent with Phase 6's Render-gated ACs (AC-1/AC-2 were "on Render"). Run before Phase 9 ship.                |

None of these block starting Phase 8.

---

## 9. Known Limitations

- **E2E not run in this environment.** AC-13, AC-14, E2E-EXT-01…06, E2E-API-01/05
  require a headful Chrome with the unpacked extension loaded and a reachable backend
  (local `uvicorn` or the Render URL) with `ALLOWED_EXTENSION_ORIGIN` set to the loaded
  extension's ID. The spec classes these as pre-release/manual (§16.6). The manual test
  guide (`phase7_manual_test_guide.md`) gives the exact steps.
- **Extension ID is not yet pinned.** It is assigned by Chrome on "Load unpacked".
  After loading `extension/dist/`, copy the ID into `ALLOWED_EXTENSION_ORIGIN`
  (`.env` / Render) — without this the backend returns 403 to the extension (NFR-15).
- **`VITE_BACKEND_URL` must be set at build time.** `extension/.env` is gitignored;
  copy `.env.example` and set the backend URL before `npm run build`, else `api.ts`
  logs an error and requests go to a relative `/api/verify`.
- **Phase 8 UI not present.** Success renders raw JSON; loading shows a single line;
  no five-stage indicator, no retry button, no per-claim cards yet.

---

## 10. Regression Checks

- ✅ `pytest tests/unit tests/integration tests/contract -q` → **107 passed**, 1 warning
  (the known `google.generativeai` deprecation), 0 failures.
- ✅ No backend source files were modified in Phase 7 (extension + test + docs only).
- ✅ `npm run typecheck` (extension) → 0 errors.
- ✅ `npm run build` (extension) → `dist/` emitted with all required artifacts.
- ✅ import-linter boundary unaffected (no Python imports added).

---

## 11. Are We Ready for Phase 8?

**Yes.** The Phase 7 automated gates (TypeScript clean, Vite build clean, zero backend
regressions, exact frontend↔backend contract) all pass. The remaining gates (AC-13/14
and the E2E suite) are manual/pre-release by spec design and are documented with
runnable steps in the manual test guide. Phase 8 (Sidebar UI) builds directly on the
`main.tsx` stub and the `types.ts`/`api.ts` already in place — it replaces the stub
render with the FR-30…FR-35 component tree and completes FR-7 and FR-8a.

Open the four decisions in §8 at your convenience; none are blocking.
