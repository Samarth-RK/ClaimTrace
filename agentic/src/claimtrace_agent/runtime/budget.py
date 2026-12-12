"""Per-request budget shared by every agent in a request (DESIGN §6.4)."""

import time
from collections.abc import Callable
from typing import Literal

from claimtrace_agent.models.llm import Usage
from claimtrace_agent.models.trace import BudgetWarningData, TraceEventType
from claimtrace_agent.tracing import TraceEmitter

Dimension = Literal["llm_calls", "tokens", "deadline"]

DEADLINE_NEAR_S = 10.0


class RequestBudget:  # DESIGN §6.4
    # DESIGN §6.4
    def __init__(
        self,
        *,
        max_llm_calls: int,
        max_total_tokens: int,
        deadline_monotonic: float,
        warn_fraction: float = 0.85,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.max_llm_calls = max_llm_calls
        self.max_total_tokens = max_total_tokens
        self.deadline_monotonic = deadline_monotonic
        self.warn_fraction = warn_fraction
        self._clock = clock
        self._start = clock()
        self.llm_calls = 0
        self.tokens = 0
        self._warned: set[Dimension] = set()

    # DESIGN §6.4
    def seconds_left(self) -> float:
        return self.deadline_monotonic - self._clock()

    # DESIGN §6.4 — False when calls or tokens are exhausted or the deadline passed
    def try_reserve_llm_call(self) -> bool:
        # §0 AUDIT-COR-L-6 — the token ceiling is hard too: no reservation once it is reached
        if (
            self.llm_calls >= self.max_llm_calls
            or self.tokens >= self.max_total_tokens
            or self.seconds_left() <= 0
        ):
            return False
        self.llm_calls += 1
        return True

    # DESIGN §6.4 — counts input+output (cache reads count as input; cache writes too)
    def record_usage(self, usage: Usage) -> None:
        self.tokens += usage.total_tokens

    def _fractions(self) -> dict[Dimension, float]:
        span = max(self.deadline_monotonic - self._start, 1e-9)
        elapsed = self._clock() - self._start
        return {
            "llm_calls": self.llm_calls / self.max_llm_calls if self.max_llm_calls else 1.0,
            "tokens": self.tokens / self.max_total_tokens if self.max_total_tokens else 1.0,
            "deadline": elapsed / span,
        }

    # DESIGN §6.4 — any dimension ≥ warn_fraction, or < 10 s to deadline
    @property
    def near_exhaustion(self) -> bool:
        if self.seconds_left() < DEADLINE_NEAR_S:
            return True
        return any(f >= self.warn_fraction for f in self._fractions().values())

    # DESIGN §6.4
    @property
    def exhausted(self) -> bool:
        return (
            self.llm_calls >= self.max_llm_calls
            or self.tokens >= self.max_total_tokens
            or self.seconds_left() <= 0
        )

    # DESIGN §6.4 — {"llm_calls","tokens","seconds_left"} for traces
    def snapshot(self) -> dict[str, float]:
        return {
            "llm_calls": float(self.llm_calls),
            "tokens": float(self.tokens),
            "seconds_left": round(self.seconds_left(), 3),
        }

    # DESIGN §6.4 — emits `budget_warning` once per dimension when crossing warn_fraction
    def emit_warnings(self, trace: TraceEmitter) -> None:
        limits: dict[Dimension, tuple[float, float]] = {
            "llm_calls": (float(self.llm_calls), float(self.max_llm_calls)),
            "tokens": (float(self.tokens), float(self.max_total_tokens)),
            "deadline": (
                self._clock() - self._start,
                self.deadline_monotonic - self._start,
            ),
        }
        fractions = self._fractions()
        for dim, (used, limit) in limits.items():
            crossed = fractions[dim] >= self.warn_fraction or (
                dim == "deadline" and self.seconds_left() < DEADLINE_NEAR_S
            )
            if crossed and dim not in self._warned:
                self._warned.add(dim)
                trace.emit(
                    TraceEventType.BUDGET_WARNING,
                    data=BudgetWarningData(dimension=dim, used=round(used, 3), limit=round(limit, 3)),
                )
