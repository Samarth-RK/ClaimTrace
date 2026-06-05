# §14.2 — Prometheus-compatible metrics exposition.
from prometheus_client import Counter, Histogram, generate_latest

# Total verification requests, labelled by HTTP status
requests_total = Counter(
    "claimtrace_requests_total",
    "Total verification requests",
    ["status"],
)

# End-to-end request duration histogram (seconds)
request_duration_seconds = Histogram(
    "claimtrace_request_duration_seconds",
    "Verification request duration in seconds",
    buckets=[0.5, 1.0, 2.5, 5.0, 7.5, 10.0, 15.0, 30.0],
)

# LLM token usage, labelled by direction (input/output) and provider
llm_tokens_total = Counter(
    "claimtrace_llm_tokens_total",
    "Total LLM tokens consumed",
    ["direction", "provider"],
)

# In-process LRU cache performance
cache_hits_total = Counter("claimtrace_cache_hits_total", "Cache hits")
cache_misses_total = Counter("claimtrace_cache_misses_total", "Cache misses")

# Verdict distribution
verdict_total = Counter(
    "claimtrace_verdict_total",
    "Verdicts emitted by type",
    ["verdict"],
)

# Per-agent error counts
agent_errors_total = Counter(
    "claimtrace_agent_errors_total",
    "Agent-level errors",
    ["agent"],
)


def get_metrics() -> str:
    """Return current Prometheus text-format exposition."""
    return generate_latest().decode("utf-8")
