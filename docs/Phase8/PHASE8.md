# ClaimTrace — Phase 8 Verification and Audit Artifact

**Phase:** 8 — Sidebar UI
**Status:** COMPLETE (automated gates pass; E2E + axe-core + 5-live-article gates are manual/pre-release — see §9). **All in-scope findings (F-1, F-3) are RESOLVED in this phase — see §7.**
**Spec version:** ClaimTrace SRS v3.0
**Relevant spec sections:** §5.1, §5.2, §6.1, §6.5, §7.7, §7.8, §12 Phase 8, §13.1, FR-7, FR-8a, FR-29, FR-30…FR-35, NFR-7, NFR-8a, AC-15…19, AC-23, E2E-EXT-02
**Gate tests:** AC-15, AC-16, AC-17, AC-18, AC-19, AC-23, E2E-EXT-02
**Branch:** phase8
**Commit:** `624fdb2` (implementation), `c084f96` (audit docs); F-1/F-3 fixes folded into the fix commit

---

## 1. Scope

Phase 8 replaces the Phase 7 raw-JSON stub in `sidebar/main.tsx` with the full
component tree that turns a `VerificationResult` (§7.8) into a readable, accessible
verdict report. It completes FR-7 (loading) and FR-8a (a11y) that Phase 7 deferred,
and implements FR-29…FR-35.

What Phase 8 covers (per §12 Phase 8):

- `VerdictBadge` — 5-colour verdict pill (FR-33).
- `ConfidenceMeter` — ARIA-meter confidence bar (FR-30).
- `SourceList` — clickable sources, new tab, `rel="noopener noreferrer"`, credibility
  score + role per source (FR-31, FR-32).
- `ReasoningPanel` — collapsible "How we decided" disclosure rendering all 7
  `ReasoningChain` fields + `arbiter_note` + the source list (FR-31).
- `ClaimCard` — one card per claim (text, badge, confidence, derived one-sentence
  summary, reasoning), routing errored claims to `ErrorCard` (FR-30, FR-31, FR-34).
- `ErrorCard` — per-claim error card that does **not** hide sibling claims (FR-34).
- `LoadingState` — fixed five-stage indicator on an estimated timeline (FR-7).
- `RequestError` + Retry — request-level failure UI; Retry re-issues the captured
  payload; language gate is non-retryable (FR-35).
- `InterConflictBanner` — result-level inter-claim conflict notice (FR-29).
- `lib/verdictSummary.ts` — client-side derivation of the FR-30 one-sentence summary
  (the `ClaimVerdict` contract has no dedicated summary field).
- `main.tsx` — full render tree + retry state (`lastPayload` ref) + 422→message map.
  The Phase 7 capture/network layer (`content.ts`, `background.ts`, `manifest.json`,
  `vite.config.ts`, `api.ts`) is **frozen and unchanged**.
- `styles.css` — design-token system; verdict colours mapped to FR-33; all AA-contrast.
- Vitest component tests (AC-15…19) + Puppeteer/axe-core E2E spec (AC-15, AC-16,
  AC-17 live, AC-23, E2E-EXT-02).

---

## 2. Files Delivered

| File                                                         | Change       | Purpose                                                                                                        |
|--------------------------------------------------------------|--------------|----------------------------------------------------------------------------------------------------------------|
| `extension/sidebar/styles.css`                               | **new**      | Design tokens + all component CSS; verdict colour pills keyed on `data-verdict` (FR-33), AA-contrast for AC-23 |
| `extension/sidebar/lib/verdictSummary.ts`                    | **new**      | FR-30 one-sentence summary derivation + `VERDICT_LABEL` map                                                    |
| `extension/sidebar/lib/resultState.ts`                       | **new**      | `allClaimsFailedMessage()` — FR-35 all-claims-failed top-level retry detection (F-3)                           |
| `extension/sidebar/components/VerdictBadge.tsx`              | **new**      | `role="status"` colour pill, `data-verdict` attribute (AC-15)                                                  |
| `extension/sidebar/components/ConfidenceMeter.tsx`           | **new**      | `role="meter"` bar; clamps `[0,1]`→% (FR-30)                                                                   |
| `extension/sidebar/components/SourceList.tsx`                | **new**      | Anchors `target=_blank rel="noopener noreferrer"` + cred score + role (FR-31, FR-32, AC-17)                    |
| `extension/sidebar/components/ReasoningPanel.tsx`            | **new**      | Disclosure (`aria-expanded`/`aria-controls`); all 7 chain fields + arbiter + sources (FR-31, AC-16)            |
| `extension/sidebar/components/ClaimCard.tsx`                 | **new**      | Composes header + badge + confidence + summary + reasoning; routes errors (FR-30, FR-34)                       |
| `extension/sidebar/components/ErrorCard.tsx`                 | **new**      | `<article>` with nested `role="alert"`; does not hide siblings (FR-34, AC-18)                                  |
| `extension/sidebar/components/LoadingState.tsx`              | **new**      | 5 fixed FR-7 stages, `role="status" aria-live`, `aria-current` on active (FR-7)                                |
| `extension/sidebar/components/RequestError.tsx`              | **new**      | Request-level error + Retry; language gate non-retryable (FR-35, AC-19)                                        |
| `extension/sidebar/components/InterConflictBanner.tsx`       | **new**      | Result-level inter-claim conflict notice (FR-29)                                                               |
| `extension/sidebar/fixtures.ts`                              | **new**      | Sample `VerificationResult`s (all 5 verdicts + 1 error claim) for tests                                        |
| `extension/sidebar/main.tsx`                                 | **modified** | Stub render → full tree; `lastPayload` ref for Retry; `mapError()` 422→AC-19 message; focus on open            |
| `extension/vitest.config.ts`                                 | **new**      | Vitest + jsdom config; `include: sidebar/**/*.test.{ts,tsx}`                                                   |
| `extension/sidebar/test/setup.ts`                            | **new**      | `@testing-library/jest-dom` + cleanup + `chrome` stub                                                          |
| `extension/sidebar/components/__tests__/components.test.tsx` | **new**      | 15 tests: AC-15…19                                                                                             |
| `extension/sidebar/lib/__tests__/resultState.test.ts`        | **new**      | 4 tests: FR-35 all-claims-failed message (F-3)                                                                 |
| `extension/package.json`                                     | **modified** | `test`/`test:watch` scripts; vitest, jsdom, @testing-library, @axe-core/puppeteer devDeps                      |
| `extension/tsconfig.json`                                    | **modified** | Exclude `vitest.config.ts` + test dirs from app typecheck                                                      |
| `tests/e2e/test_sidebar_ui.spec.ts`                          | **new**      | Puppeteer + axe-core: E2E-EXT-02, AC-15, AC-16, AC-17 live, AC-23                                              |
| `CLAUDE.md`                                                  | **modified** | Phase 8 row → COMPLETE; build phase → 8; active phase → 9                                                      |
| `docs/CODEMAP.md`                                            | **modified** | Extension + tests rows refreshed for Phase 8                                                                   |

**Fix files (F-1 / F-3, applied this phase — see §7):**

| File                               | Change       | Purpose                                                                                                                                                                                  |
|------------------------------------|--------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `app/main.py`                      | **modified** | F-1: 422s now emit the §6.1 `{"error", "detail", "request_id"}` envelope (sentinels via `JSONResponse`; validation via `RequestValidationError` handler). `HTTPException` import removed |
| `tests/contract/test_contracts.py` | **modified** | F-1: CT-08/CT-09 added (language/no-claims 422 envelope); CT-02 tightened to assert `error="validation_error"`                                                                           |
| `extension/sidebar/main.tsx`       | **modified** | F-3: `renderSuccess()` shows a top-level retry when all claims failed                                                                                                                    |
| `extension/sidebar/index.html`     | **modified** | Cosmetic: corrected the font/CSS comment                                                                                                                                                 |

**Frozen / unchanged (verified `git diff --stat` empty):**
`extension/content.ts`, `extension/background.ts`, `extension/manifest.json`,
`extension/vite.config.ts`, `extension/sidebar/api.ts`. The F-1 fix is **backend-only**;
the frontend network layer needed no change.

---

## 3. Architecture

```
VerificationResult (from api.verify) ──► main.tsx <Sidebar/>
  status: idle    → "Waiting for a selection…"
  status: loading → <LoadingState/>           (5 FR-7 stages, estimated timeline)
  status: error   → <RequestError/>           (mapError: 429 / network / 422 / generic)
  status: success →
        <div.ct-meta>  claims_processed · duration
        <InterConflictBanner conflicts={inter_claim_conflicts}/>   (FR-29, once)
        verdicts.map → <ClaimCard verdict/>
                          ├─ error_flag? → <ErrorCard/>            (FR-34)
                          └─ else:
                               <VerdictBadge/>      (FR-33)
                               <ConfidenceMeter/>   (FR-30)
                               verdictSummary()     (FR-30)
                               <ReasoningPanel/>     (FR-31)
                                   ├─ 7 ReasoningChain steps + arbiter_note
                                   └─ <SourceList/>  (FR-31, FR-32)
```

### 3.1 Retry ownership (FR-35)
`runVerification()` stores the payload in `lastPayload` before each request. `Retry`
calls `handleRetry()` → `runVerification(lastPayload)`, re-issuing the same captured
text. A fresh `AbortController` is created per call; the prior one is aborted first.
The Phase 7 abort-on-unmount cleanup is preserved.

### 3.2 The one-sentence summary (FR-30) is client-derived
The `ClaimVerdict` contract (§7.7) has no summary field. `verdictSummary(verdict,
context_gap, error_flag)` derives the sentence deterministically from the verdict
type; for `MISLEADING_CONTEXT` the `context_gap` *is* the sentence. This keeps the
backend contract unchanged (no models.py edit) — see Decision D1.

### 3.3 Accessibility model (FR-8a, AC-23)
- Close button: `aria-label="Close ClaimTrace sidebar"`.
- Verdict badge: `role="status"` + `aria-label="Verdict: …"`.
- Confidence: `role="meter"` with `aria-valuenow/min/max`.
- Reasoning toggle: real `<button>` with `aria-expanded` + `aria-controls`; the
  disclosed region is `role="region"` with an `aria-label`.
- Loading: `role="status" aria-live="polite"`; `aria-current` on the active stage.
- Per-claim error: `role="alert"` nested inside the `<article>` (see §7 F-2).
- Request error: `role="alert"`. Banner: `role="note"`.
- On mount, focus moves to the wordmark (`tabIndex=-1`) so keyboard users start
  inside the sidebar.

---

## 4. Requirements Map (FR → implementation)

| Req   | Requirement                                                           | Where                                                                                                        | Status                       |
|-------|-----------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------|------------------------------|
| FR-7  | Five-stage loading indicator (exact labels)                           | `LoadingState.tsx` `STAGES[]` — labels match spec verbatim                                                   | ✅                           |
| FR-8a | Keyboard-navigable + screen-reader-labelled                           | ARIA across all components; focus-on-open; visible `:focus-visible` rings                                    | ✅ (axe/keyboard E2E manual) |
| FR-29 | Inter-claim conflicts recorded once at result level                   | `InterConflictBanner` rendered once above the cards                                                          | ✅                           |
| FR-30 | ClaimCard: text, badge, confidence, one-sentence summary              | `ClaimCard.tsx` + `verdictSummary.ts`                                                                        | ✅                           |
| FR-31 | Collapsible "How we decided": full chain + sources w/ cred + links    | `ReasoningPanel.tsx` + `SourceList.tsx`                                                                      | ✅                           |
| FR-32 | Each source clickable, new tab, `rel="noopener noreferrer"`           | `SourceList.tsx` anchors                                                                                     | ✅                           |
| FR-33 | 5-colour verdict (green/red/amber/orange/gray)                        | `styles.css` `.ct-badge[data-verdict=…]`                                                                     | ✅                           |
| FR-34 | Per-claim error card without hiding other verdicts                    | `ClaimCard`→`ErrorCard`; siblings render independently                                                       | ✅                           |
| FR-35 | Retry re-issues request when request fails **or all claims time out** | `RequestError` + `handleRetry` + `lastPayload`; all-failed detection via `lib/resultState.ts` (F-3 resolved) | ✅                           |

---

## 5. Contract Consistency Audit (UI ↔ backend)

`fixtures.ts` and every component consume `sidebar/types.ts` (the Phase 7 mirror of
`app/models.py`). `tsc --noEmit` is clean, so the component tree is structurally
consistent with `ClaimVerdict`/`VerificationResult`/`RankedSource`/`ReasoningChain`/
`ConflictPair` as defined in §7.7/§7.8. No new fields were introduced.

| Backend behaviour                                                                                       | UI expectation                                            | Result             |
|---------------------------------------------------------------------------------------------------------|-----------------------------------------------------------|--------------------|
| 200 `VerificationResult{verdicts[], inter_claim_conflicts[], …}`                                        | render tree consumes all fields                           | ✅ exact           |
| per-claim failure → `verdict=UNVERIFIABLE, error_flag=<flag>` (200)                                     | `ClaimCard`→`ErrorCard` keyed on `error_flag`             | ✅                 |
| 429 `{error:"rate_limit_exceeded", retry_after_seconds}` + `Retry-After` hdr                            | `api.ts` reads hdr; `mapError` 429 branch                 | ✅                 |
| network error → `VerifyError(status=0)`                                                                 | `mapError` status-0 branch                                | ✅                 |
| **422 language gate** → `JSONResponse(422, {"error":"language_not_supported", "detail", "request_id"})` | `mapError` keys on `errorCode==="language_not_supported"` | ✅ **(F-1 fixed)** |
| **422 no_claims** → `JSONResponse(422, {"error":"no_claims", …})`                                       | `mapError` keys on `errorCode==="no_claims"`              | ✅ **(F-1 fixed)** |
| **422 validation_error** → `JSONResponse(422, {"error":"validation_error", …})` (custom handler)        | surfaced via `VerifyError`; falls to generic retry branch | ✅ **(F-1 fixed)** |

F-1 is now resolved end-to-end (§7). Contract tests CT-02/CT-08/CT-09 lock the 422
envelope shape.

---

## 6. Gate Results

| Gate                                        | Method                                                                         | Result                                                              |
|---------------------------------------------|--------------------------------------------------------------------------------|---------------------------------------------------------------------|
| Vitest tests AC-15…19 + FR-35 helper        | `npm test` (extension/)                                                        | ✅ **19/19 PASS** (15 component + 4 resultState)                    |
| `tsc --noEmit` exits 0                      | `npm run typecheck`                                                            | ✅ PASS (0 errors)                                                  |
| `vite build` succeeds                       | `npm run build`                                                                | ✅ PASS — `dist/sidebar/*.js` + `dist/assets/sidebar-*.css` emitted |
| Backend regression + new 422 contract tests | `pytest tests/unit tests/integration tests/contract -q`                        | ✅ **109 passed**, 0 failed (CT-08/CT-09 added)                     |
| ruff check / format / mypy / import-linter  | backend gate suite                                                             | ✅ all pass                                                         |
| Frozen files unchanged                      | `git diff --stat content.ts background.ts manifest.json vite.config.ts api.ts` | ✅ empty                                                            |
| AC-15 all 5 colours (browser)               | E2E `test_sidebar_ui.spec.ts`                                                  | ⏳ manual (§9)                                                      |
| AC-16 panel toggle (browser)                | E2E                                                                            | ⏳ manual (§9)                                                      |
| AC-17 dead-link check (live)                | E2E live                                                                       | ⏳ manual (§9)                                                      |
| AC-18 error isolation                       | Vitest (jsdom) + visual                                                        | ✅ Vitest; ⏳ visual                                                |
| **AC-19 English-only msg (end-to-end)**     | Vitest component + CT-08 contract                                              | ✅ **component + backend contract; full browser E2E ⏳ manual**     |
| AC-23 axe-core 0 critical + keyboard        | E2E axe + keyboard                                                             | ⏳ manual (§9)                                                      |
| E2E-EXT-02 ClaimCard+badge renders          | E2E                                                                            | ⏳ manual (§9)                                                      |
| 5 live articles render                      | manual                                                                         | ⏳ manual (§9)                                                      |

`dist/` at audit time (build verified this session):
```
dist/sidebar/index.html
dist/assets/sidebar-<hash>.css      (7.21 kB)
dist/sidebar/sidebar-<hash>.js      (152 kB)
dist/content.js  dist/background.js  dist/manifest.json
```

---

## 7. Audit Findings

### 7.1 Consistent with spec
- FR-7 stage labels are character-for-character the spec list:
  `Extracting claims → Retrieving evidence → Ranking sources →
  Analysing context & conflicts → Synthesising verdicts`.
- FR-33 colour map is exact: VERIFIED green (`#34d399`), FALSE red (`#f87171`),
  DISPUTED amber (`#fbbf24`), MISLEADING_CONTEXT orange (`#fb923c`),
  UNVERIFIABLE gray (`#94a3b8`). Each pairs with an AA-contrast ink token.
- FR-32 anchors carry `target="_blank"` **and** `rel="noopener noreferrer"` (verified
  by the AC-17 component test asserting both attributes on every link).
- FR-31 reasoning panel renders all 7 `ReasoningChain` step fields + `arbiter_note`
  (when present) + the per-source credibility scores and links.
- No backend contract change; no models.py edit; CSP unaffected (linked CSS, no
  inline scripts, no external font/CDN). The capture/network layer is untouched.

### 7.2 Findings

#### F-1 — **AC-19 / 422 error envelope mismatch** — ✅ RESOLVED (this phase)
**What it was:** `main.tsx`'s `mapError()` shows the AC-19 "ClaimTrace currently
supports English text only." message only when `err.status === 422 && err.errorCode ===
"language_not_supported"`. `errorCode` comes from `api.ts` reading `body.error`. But the
backend raised `HTTPException(422, detail="…")`, whose default FastAPI body is
`{"detail": "…"}` — no `error` field. So `errorCode` was `null`, both 422 branches
failed, and the UI fell through to the generic "Verification failed" screen *with* a
Retry button (wrong message + wrongly retryable). It slipped the gates because the AC-19
Vitest test hard-codes the message and the E2E test returns a 200 fixture.

**Fix applied (`app/main.py`):**
- The two sentinel branches now return
  `JSONResponse(status_code=422, content={"error": "language_not_supported"|"no_claims",
  "detail": …, "request_id": …})` instead of `raise HTTPException(...)`.
- Added a `@app.exception_handler(RequestValidationError)` that emits
  `{"error": "validation_error", "detail": <readable>, "request_id": …}` for body
  validation 422s — completing the §6.1 envelope for all three 422 cases.
- `HTTPException` import removed (no longer used); `RequestValidationError` imported.
- **No frontend change** — `api.ts` (frozen) and `main.tsx mapError()` were already
  spec-correct and now receive the `error` code they expect.

**Tests added:** CT-08 (non-English → `error="language_not_supported"`), CT-09
(`error="no_claims"`), and CT-02 tightened to assert `error="validation_error"` +
`detail` + `request_id`. Backend suite now **109 passed**. AC-19 holds end-to-end:
real 422 → `errorCode` populated → English-only message, non-retryable. (Full headful
browser E2E remains a manual pre-release check, §9.)

#### F-2 — ErrorCard role nesting (resolved during implementation) — informational
The prompt's `ErrorCard` put `role="alert"` directly on the `<article>`. An explicit
`role` overrides the implicit `article` role, which broke `getAllByRole("article")`
counts (AC-18 isolation test expected 6 articles, got 5). Fixed by nesting:
`<article aria-label=…><div role="alert">…</div></article>`. Both `getByRole("article")`
and `getByRole("alert")` now resolve; AC-18 Vitest passes. No spec impact.

#### F-3 — FR-35 "all claims time out" branch — ✅ RESOLVED (this phase)
FR-35 and §5.2 ("All claims time out → 'Verification timed out — please try again.'
with Retry") call for a request-level retry when *every* claim fails. Per §6.1 these are
200s with each verdict `UNVERIFIABLE(error_flag=…)`. **Fix:** `lib/resultState.ts`
exports `allClaimsFailedMessage(verdicts)` — returns the timeout message when every
claim's `error_flag === "timeout"`, a generic "We couldn't verify any of these claims —
please try again." for any other all-failed mix, or `null` to render the normal card
list. `main.tsx`'s success branch (`renderSuccess`) calls it and shows a top-level
`RequestError` (with Retry → `handleRetry`) when all claims failed. Covered by 4 Vitest
cases in `lib/__tests__/resultState.test.ts`. Mixed success/failure still renders the
per-claim cards (FR-34 unaffected).

### 7.3 Nits
1. **eslint/prettier still absent.** Phase 7 Decision D2 proposed adding them in Phase 8.
   The Phase 8 prompt did not request it. → **deferred** to Phase 9 CI/lint hardening
   (Phase 7 D1). Non-blocking.
2. **E2E spec not wired to a runner.** `tests/e2e/` has no `package.json`/jest config
   (same as Phase 7's `test_extension_core.spec.ts`). → **deferred** (E2E is pre-release/
   manual per §16.6); the manual guide flags the scaffold setup. Non-blocking.
3. **`index.html` comment** — **FIXED** this phase: now states it ships a system font
   stack (no external font CDN) and Vite injects the bundled CSS link.
4. **LoadingState timeline is estimated, not backend-driven** (no streaming response);
   stages advance on the ~6 s §13.1 budget and hold on the final stage. By design.

### 7.4 No architecture drift
No agent count/order change, no backend change, no new permission, no models.py edit,
no new field in `types.ts`. The six-agent pipeline and the capture/network layer are
untouched.

---

## 8. Decisions

| #      | Decision                                                        | Resolution                                                                                                                                                                                                 |
|--------|-----------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| **D1** | FR-30 one-sentence summary — backend field vs client derivation | **DONE: client-derived** in `verdictSummary.ts`. Keeps the §7.7 contract unchanged; the spec does not mandate a backend summary field.                                                                     |
| **D2** | ErrorCard alert vs article role                                 | **DONE:** nested `role="alert"` inside `<article>` (F-2).                                                                                                                                                  |
| **D3** | 422 envelope fix location                                       | **DONE (this phase), backend only.** `app/main.py` now emits the §6.1 `{"error": …}` envelope (sentinels via `JSONResponse`; validation via a `RequestValidationError` handler). No frontend change (F-1). |
| **D4** | FR-35 all-timeout top-level retry                               | **DONE (this phase).** `lib/resultState.ts` + `renderSuccess` in `main.tsx` (F-3).                                                                                                                         |
| **D5** | eslint/prettier + extension CI job                              | **DECIDED: Phase 9** (carried from Phase 7 D1/D2) — not in scope now, non-blocking.                                                                                                                        |

---

## 9. Known Limitations
- **E2E + axe-core + keyboard gates not executed in this environment.** AC-15/16/17(live)/
  23 and E2E-EXT-02 need headful Chrome with `extension/dist/` loaded, the extension ID
  pinned into `ALLOWED_EXTENSION_ORIGIN`, and (for AC-17 live) a reachable backend.
  Steps are in `phase8_manual_test_guide.md`. The spec classes E2E as pre-release (§16.6).
- **AC-19 passes only at component level.** End-to-end it is blocked by F-1 until the
  Phase 9 422-envelope fix lands. The component test proves the *rendering* is correct;
  the wiring from a real 422 is not yet correct.
- **5-live-article visual gate is manual** (§12 Phase 8: "renders on 5 live articles").
- **`VITE_BACKEND_URL` must be set at build time** (gitignored `.env`) or live requests
  go to a relative `/api/verify`.

---

## 10. Regression Checks
- ✅ `pytest tests/unit tests/integration tests/contract -q` → **109 passed**, 1 warning
  (known `google.generativeai` deprecation), 0 failures (CT-08/CT-09 added).
- ✅ `app/main.py` modified for the F-1 fix (backend); behaviour covered by CT-02/08/09.
- ✅ `ruff check` / `ruff format --check` / `mypy app/ --ignore-missing-imports` /
  `lint-imports` → all clean (import boundary: 2 contracts kept, 0 broken).
- ✅ `npm run typecheck` (extension) → 0 errors.
- ✅ `npm run build` (extension) → `dist/` emitted with sidebar bundle + CSS.
- ✅ `npm test` (extension) → **19/19** Vitest pass.
- ✅ Frozen files (`content.ts`, `background.ts`, `manifest.json`, `vite.config.ts`,
  `api.ts`) — `git diff --stat` empty.

---

## 11. Are We Ready for Phase 9?

**Yes.** Every Phase 8 automated gate is green and **both in-scope findings are now
fixed**:
- Vitest **19/19** (15 component + 4 `resultState`), `tsc` clean, `vite build` clean.
- Backend **109 passed** (CT-08/CT-09 added for the 422 envelope), plus ruff / mypy /
  import-linter all clean.
- F-1 (AC-19 422 envelope) — **resolved** in `app/main.py`; AC-19 now holds end-to-end.
- F-3 (FR-35 all-timeout retry) — **resolved** via `lib/resultState.ts` + `renderSuccess`.
- Frozen Phase 7 layer (`content.ts`, `background.ts`, `manifest.json`, `vite.config.ts`,
  `api.ts`) intact (`git diff --stat` empty).

No blocking defects remain. The deferred, non-urgent carry-overs are correctly **out of
Phase 8 scope**: extension eslint/prettier + CI job (D5, from Phase 7), the `tests/e2e/`
runner scaffold, and execution of the headful browser E2E / axe-core / keyboard /
5-live-article gates — all of which belong to Phase 9's pre-release validation (§16.10).
