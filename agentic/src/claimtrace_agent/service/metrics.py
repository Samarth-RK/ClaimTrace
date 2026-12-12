"""Prometheus metrics with a private CollectorRegistry (DESIGN §16.2).

v1 reference: C:\\Claude\\ClaimTrace\\app\\metrics.py. Recording happens in the service layer from
the final outcome + collected trace events (`record_run`), so orchestrator code stays
metrics-agnostic.
"""

from collections.abc import Sequence

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, generate_latest
from prometheus_client.exposition import CONTENT_TYPE_LATEST

from claimtrace_agent.models.domain import RequestFailure, VerificationResult
from claimtrace_agent.models.llm import Usage
from claimtrace_agent.models.trace import TraceEvent, TraceEventType

DURATION_BUCKETS = (1, 5, 10, 20, 30, 45, 60, 90, 120, 180)
CONTENT_TYPE = CONTENT_TYPE_LATEST
_TOKEN_KINDS = ("input", "output", "cache_read", "cache_write")


def _usage_by_kind(usage: Usage) -> dict[str, int]:
    return {
        "input": usage.input_tokens,
        "output": usage.output_tokens,
        "cache_read": usage.cache_read_tokens,
        "cache_write": usage.cache_write_tokens,
    }


class ServiceMetrics:  # DESIGN §16.2
    # DESIGN §16.2 — one private registry per app (tests build many apps)
    def __init__(self) -> None:
        r = self.registry = CollectorRegistry(auto_describe=True)
        self.requests = Counter("claimtrace_requests_total", "Requests", ["endpoint", "status"], registry=r)
        self.duration = Histogram(
            "claimtrace_request_duration_seconds",
            "Request duration",
            ["endpoint"],
            buckets=DURATION_BUCKETS,
            registry=r,
        )
        self.cache_hits = Counter("claimtrace_cache_hits_total", "Cache hits", registry=r)
        self.cache_misses = Counter("claimtrace_cache_misses_total", "Cache misses", registry=r)
        self.verdicts = Counter("claimtrace_verdict_total", "Verdicts", ["verdict", "basis"], registry=r)
        self.rule_agreement = Counter(
            "claimtrace_rule_agreement_total", "Judge vs advisory rule agreement", ["agrees"], registry=r
        )
        self.llm_calls = Counter(
            "claimtrace_llm_calls_total", "LLM calls", ["agent", "model", "outcome"], registry=r
        )
        self.llm_tokens = Counter("claimtrace_llm_tokens_total", "LLM tokens", ["model", "kind"], registry=r)
        self.tool_calls = Counter(
            "claimtrace_tool_calls_total", "Tool calls", ["tool", "outcome"], registry=r
        )
        self.agent_runs = Counter(
            "claimtrace_agent_runs_total", "Agent runs", ["agent", "status"], registry=r
        )
        self.degradations = Counter(
            "claimtrace_degradations_total", "Per-claim degradations", ["flag"], registry=r
        )
        self.error_flags = Counter(
            "claimtrace_error_flags_total", "Per-claim error flags", ["flag"], registry=r
        )
        self.search_backend_calls = Counter(
            "claimtrace_search_backend_calls_total",
            "Search backend calls",
            ["backend", "outcome"],
            registry=r,
        )
        self.sse_disconnects = Counter(
            "claimtrace_sse_disconnects_total", "SSE client disconnects", registry=r
        )
        self.estimated_cost = Counter(
            "claimtrace_estimated_cost_usd_total", "Estimated LLM cost (USD)", registry=r
        )
        self.runs_in_flight = Gauge("claimtrace_runs_in_flight", "Pipeline runs in flight", registry=r)

    # DESIGN §16.2
    def record_request(self, endpoint: str, status: int, duration_s: float | None = None) -> None:
        self.requests.labels(endpoint=endpoint, status=str(status)).inc()
        if duration_s is not None:
            self.duration.labels(endpoint=endpoint).observe(duration_s)

    # DESIGN §16.2 — called by the run gate
    def set_in_flight(self, n: int) -> None:
        self.runs_in_flight.set(n)

    # DESIGN §16.2 — everything derivable from one finished run (not called for cache hits)
    def record_run(self, result: VerificationResult | RequestFailure, events: Sequence[TraceEvent]) -> None:
        for event in events:
            if event.type == TraceEventType.LLM_CALL:
                data = event.data
                model = str(data.get("model", "unknown"))
                agent = event.agent.value if event.agent else "unknown"
                self.llm_calls.labels(
                    agent=agent, model=model, outcome=str(data.get("stop_reason", "unknown"))
                ).inc()
                usage = data.get("usage") or {}
                for kind in _TOKEN_KINDS:
                    tokens = int(usage.get(f"{kind}_tokens", 0) or 0)
                    if tokens:
                        self.llm_tokens.labels(model=model, kind=kind).inc(tokens)
            elif event.type == TraceEventType.TOOL_RESULT:
                data = event.data
                outcome = "skipped" if data.get("skipped") else ("ok" if data.get("ok") else "error")
                self.tool_calls.labels(tool=str(data.get("tool", "unknown")), outcome=outcome).inc()
        if not isinstance(result, VerificationResult):
            return
        for run in result.trace.agent_runs:
            self.agent_runs.labels(agent=run.agent.value, status=run.status).inc()
        if result.trace.estimated_cost_usd > 0:
            self.estimated_cost.inc(result.trace.estimated_cost_usd)
        for v in result.verdicts:
            self.verdicts.labels(verdict=v.verdict.value, basis=v.verdict_basis.value).inc()
            if v.rule_agrees is not None:
                self.rule_agreement.labels(agrees=str(v.rule_agrees).lower()).inc()
            for flag in v.degradations:
                self.degradations.labels(flag=flag).inc()
            if v.error_flag is not None:
                self.error_flags.labels(flag=v.error_flag.value).inc()
            for q in v.queries:
                backend = q.backend.value if q.backend is not None else "none"
                outcome = "error" if (q.error or q.backend is None) else "ok"
                self.search_backend_calls.labels(backend=backend, outcome=outcome).inc()

    # DESIGN §14.1 — Prometheus text exposition
    def render(self) -> bytes:
        return bytes(generate_latest(self.registry))
