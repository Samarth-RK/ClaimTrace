# ops/alerts.md — Alert thresholds (§14.5)

Wire these via Render log-based alerts and/or Sentry (gated behind `SENTRY_DSN`,
which is read in `app/config.py`). Each alert references a metric from
`/metrics` (see `ops/observability.md`) or a structured log field (§14.1).

| Alert                | Condition                                                 | Window  | Source               |
|----------------------|-----------------------------------------------------------|---------|----------------------|
| **Error rate**       | `claimtrace_requests_total{status="5xx"}` / total > 5 %   | 10 min  | `/metrics`           |
| **p95 latency**      | `claimtrace_request_duration_seconds` p95 > 8 s           | 10 min  | `/metrics`           |
| **Cache collapse**   | cache hit-rate drops below 10 % during steady traffic     | 30 min  | `/metrics`           |
| **Readiness flap**   | `/ready` toggling 200 ↔ 503                               | 10 min  | health probe         |
| **Quota pressure**   | Gemini 429s sustained / Serper monthly credits near limit | rolling | logs                 |
| **Rate-limit spike** | sustained `rate_limit_exceeded` 429s from many IP hashes  | 10 min  | logs (`error` field) |

## Notes

- The free-tier stack has marginal cost $0; the "cost" alert is a **quota**
  alert (Gemini RPM, Serper monthly credits), not a dollar threshold. If a paid
  tier is ever enabled, add a rolling `estimated_cost_usd > $0.045` alert.
- Logs never contain `highlighted_text`, raw IPs, or page paths beyond host
  (NFR-11/NFR-12) — verified by `scripts/audit_log_pii.py`. Alerts must key on
  hashed/structured fields only.
- A 5xx alert should be **near-silence** in normal operation: per-claim failures
  are returned as 200 with an `error_flag` (§10), never as a 5xx.
