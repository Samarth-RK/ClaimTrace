# WP4 (service) amendments and clarifications

For the planner to fold into DESIGN §0 / §14. None removes a contract; all are service-local.

| # | Area | Change / clarification | Rationale |
|---|---|---|---|
| A-1 | §14.4 | Routing errors (404 unknown route, 405 wrong method) return an `ErrorEnvelope` with `error=validation_error` and the HTTP status kept (404/405), detail `"Request is invalid: no such route."` / `"... method not allowed."`. `/metrics` with a missing/wrong bearer token returns **401** with `error=forbidden_origin`, detail `"Not authorized."`. **Request to WP1:** add `not_found` and `unauthorized` to `RequestErrorCode`; WP4 will switch to them. | CT-04 forbids the default `{"detail": …}` body on every route, and `RequestErrorCode` (WP1-owned) has no fitting code. |
| A-2 | §14.5 | A 503 from `/ready` carries a `ReadyResponse` (`status="not_ready"`, `checks`, `reason`), not an `ErrorEnvelope`. `reason` is prefixed with the failing check (`config: …`, `llm: …`, `search: …`). The `llm` check result is computed once per app (settings are immutable) to avoid building SDK clients on every probe. | §14.5 vs the §14.4 "every non-2xx is an envelope" rule; the probe body is more useful. |
| A-3 | §14.7 | Order on both verify endpoints: body limit → JSON parse → `VerifyRequest` validation → `request_received` log → rate limit → cache lookup → in-flight follow → run gate. Invalid bodies do not consume rate-limit quota; the limit is still counted before the cache (v1 semantics). | Friendlier for the extension; abuse cost of a 422 is negligible. |
| A-4 | §14.4 | `Retry-After` header is sent whenever `retry_after_seconds` is set (429 and the 503s), not only for 429. | Header and field always agree. |
| A-5 | §14.6 | In-flight followers receive the leader's outcome even when it is not cacheable (e.g. `llm_unavailable`), marked `cache_hit=true` with their own `request_id`. If the leader is abandoned (its SSE client left), followers run the pipeline themselves (through the gate). Followers never take a gate slot while waiting. | Double-click dedup without a second run; no stranded followers. |
| A-6 | §14.1 | A client `X-Request-ID` is honoured only if it matches `^[A-Za-z0-9._-]{8,64}$`; otherwise a uuid4 hex is used. The origin check (403) applies to `/api/*` only; `/health`, `/ready`, `/metrics` ignore `Origin`. | Prevent header injection / log pollution; probes must work from anywhere. |
| A-7 | §16.1 | `create_app` sets the `httpx`, `httpcore`, `uvicorn.access` loggers to WARNING; `__main__` runs uvicorn with `access_log=False`, the Dockerfile with `--no-access-log`. | httpx INFO lines contain full request URLs (Brave puts the query in the URL); access lines contain raw client IPs. |
| A-8 | §14.3 | If the client disconnects before the stream body starts, a guarded `StreamingResponse` releases the gate slot and abandons the in-flight entry; `request_finished` is logged with status 499 for disconnects. `claimtrace_requests_total{endpoint="verify_stream"}` counts 200 when the stream starts. | Prevent leaked run-gate slots. |
| A-9 | §16.2 | `claimtrace_llm_calls_total.outcome` = the `llm_call` event's `stop_reason`; `claimtrace_search_backend_calls_total` is derived from `ClaimVerdict.queries` (`backend=None` → `backend="none", outcome="error"`). `record_run` is a method on `service.metrics.ServiceMetrics` (one private registry per app). | §16.2 leaves label values open. |

Test-layout note: `tests/contract`, `tests/security`, `tests/unit/service` each carry an identical
`conftest.py`; shared fakes live in `tests/fixtures/contract/svc_fakes.py` (loaded by path, since
`tests/` is not a package). CT-13 regenerates `models_fields.json` in-memory and fails if the
checked-in copy is stale (`python tests/fixtures/contract/gen_models_fields.py` to refresh).
