# ops/observability.md — Metrics & dashboards (§14.2)

`GET /metrics` returns Prometheus text exposition (`text/plain; version=0.0.4`).
It is **not** CORS-exposed to the extension and is intended for the Render
metrics scraper / a Prometheus-compatible collector.

## Metrics emitted

These are the metric families actually defined in `app/metrics.py`:

| Metric                                | Type      | Labels                  | Wired?                                           |
|---------------------------------------|-----------|-------------------------|--------------------------------------------------|
| `claimtrace_requests_total`           | Counter   | `status` (200/422)      | ✅ incremented in `app/main.py` verify route     |
| `claimtrace_request_duration_seconds` | Histogram | —                       | ✅ observed per request                          |
| `claimtrace_cache_hits_total`         | Counter   | —                       | ✅ on cache hit                                  |
| `claimtrace_cache_misses_total`       | Counter   | —                       | ✅ on cache miss                                 |
| `claimtrace_verdict_total`            | Counter   | `verdict`               | ✅ one inc per emitted verdict                   |
| `claimtrace_llm_tokens_total`         | Counter   | `direction`, `provider` | ⏳ defined; provider-level wiring is future work |
| `claimtrace_agent_errors_total`       | Counter   | `agent`                 | ⏳ defined; per-agent wiring is future work      |

> Honesty note (§14.2): the request/cache/verdict counters and the latency
> histogram are wired and populate on live traffic. Token-usage and per-agent
> error counters are exposed (so dashboards can be built against stable names)
> but their increment sites are deferred to the §22 backlog. `/metrics` always
> renders every family name with `# HELP`/`# TYPE` lines, so the release-gate
> check `grep -q claimtrace_requests_total` passes from the first request.

## Dashboard panels

- **Request volume + status split** — `claimtrace_requests_total` by `status`
- **Latency** — p50/p95/p99 from `claimtrace_request_duration_seconds`
- **Cache hit rate** — `cache_hits_total / (cache_hits_total + cache_misses_total)`
- **Verdict distribution** — `claimtrace_verdict_total` by `verdict`
- **Error rate by type** — `claimtrace_agent_errors_total` (once wired)

On the free tier, "cost" is tracked as free-tier quota consumption (Gemini RPM /
Serper monthly credits) rather than dollars; marginal cost is $0 (§16.8 / NFR-9).

## Verification

```bash
curl -fsS https://<your-service>.onrender.com/metrics | grep claimtrace_requests_total
```
