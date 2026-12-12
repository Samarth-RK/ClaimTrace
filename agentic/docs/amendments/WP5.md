# WP5 (Chrome extension): hand-off notes and amendment requests

No DESIGN contract was changed. The extension codes against §7.3–§7.5 and §14. Its fixtures
(`extension/tests/fixtures/*.json`) were validated against WP1's Pydantic models
(`VerificationResult`, `TraceEvent` and every §7.3 payload model). Each fixture round-trips
through `model_dump_json()` with an identical key set.

## Choices made inside DESIGN's latitude
1. **The backend is called from the sidebar, not from the background worker.** §17.1 places
   `verifyStream`/`verifyJson` in `sidebar/api.ts`. The background worker only routes: context
   menu or toolbar action → `chrome.scripting.executeScript(content.js)` → `CT_VERIFY_SELECTION`.
   The server therefore sees `Origin: chrome-extension://<id>`, which must equal
   `ALLOWED_EXTENSION_ORIGIN` (§14.1).
2. **The backend URL can be overridden at runtime.** The Options page stores it in
   `chrome.storage.sync["apiBase"]`. Precedence: the Options-page value, then the build-time
   `VITE_API_BASE`, then `http://localhost:8000`. This uses the `storage` permission already
   listed, and adds no permissions.
3. **Two manifest keys were added without new permissions.** `action` provides a toolbar
   click that verifies the current selection. `options_ui` provides the settings page.
   `content_scripts` is absent, so the content script is injected on demand (activeTab).
4. **Esc closes the sidebar, per §17.1.** v1 deliberately had no Esc shortcut.

## Questions / requests for WP4 (service) and the planner
- **Q1 (WP4): wire completeness.** The TS types assume that every defaulted field is present
  in the JSON, that is, `model_dump(mode="json")` without `exclude_none`/`exclude_defaults`. Please
  keep it that way for `/api/verify`, the `result` frame and `trace` frames.
- **Q2 (WP4): `error` frame.** The extension expects the `ErrorEnvelope` shape, including
  `retry_after_seconds`. It derives the status from the code (§14.4 map).
- **Q3 (planner, optional): literal vs implied for MISLEADING_CONTEXT.** `ClaimVerdict` does not
  carry `literal_core` or `implied_conclusion`. The UI derives the "literally stated" line from
  `metrics.core_support_score` / `core_contradiction_score`, and the "what it implies" line
  from `missing_context`. If both strings were added to `ClaimVerdict` (additive), the UI could
  quote them directly.
- **Q4 (WP1/WP3, optional): `fetch_page` trace preview.** `args_preview` holds only `source_id`,
  because the tool takes ids. The reducer labels fetch chips with domains learned from
  `sources_selected`. Fetches that happen before selection show the bare id until then.
  Including `domain` in the preview would label them immediately.
