"""WP6 metric math (DESIGN §13.5)."""

import math

import pytest
from wp6_fakes import row

from claimtrace_agent.eval.stats import (
    AgentUsage,
    accuracy,
    confusion,
    flip_rate,
    mean_std,
    misleading_precision,
    per_class,
    per_run_accuracy,
    percentile,
    summarize,
)
from claimtrace_agent.models.common import Verdict

pytestmark = pytest.mark.eval

V, F, D, M, U = (
    Verdict.VERIFIED,
    Verdict.FALSE,
    Verdict.DISPUTED,
    Verdict.MISLEADING_CONTEXT,
    Verdict.UNVERIFIABLE,
)


def _rows() -> list:
    # 2 runs x 4 claims. run 1: 3/4 correct, run 2: 2/4 correct.
    return [
        row(1, "v1", V, V),
        row(1, "f1", F, F),
        row(1, "m1", M, M, advisory=F),
        row(1, "d1", D, F),
        row(2, "v1", V, V),
        row(2, "f1", F, M, advisory=F),
        row(2, "m1", M, M, advisory=F),
        row(2, "d1", D, U),
    ]


def test_wp6_mean_std_is_sample_std() -> None:
    assert mean_std([]) == (0.0, 0.0)
    assert mean_std([0.5]) == (0.5, 0.0)
    mean, std = mean_std([0.6, 0.8])
    assert mean == pytest.approx(0.7)
    assert std == pytest.approx(math.sqrt(0.02))


def test_wp6_percentile_nearest_rank() -> None:
    values = [float(v) for v in range(1, 21)]
    assert percentile(values, 50) == 10.0
    assert percentile(values, 95) == 19.0
    assert percentile([], 50) == 0.0
    assert percentile([7.0], 95) == 7.0


def test_wp6_accuracy_per_run_and_det() -> None:
    rows = _rows()
    assert accuracy(rows) == pytest.approx(5 / 8)
    assert per_run_accuracy(rows) == {1: 0.75, 2: 0.5}
    # det: run1 v1,f1 right (m1 advisory F wrong, d1 F wrong) = 2/4; run2 v1,f1 right = 2/4
    assert per_run_accuracy(rows, det=True) == {1: 0.5, 2: 0.5}


def test_wp6_per_class_counts_and_confusion() -> None:
    classes = {c.expected: c for c in per_class(_rows())}
    assert classes[F].correct_per_run == [1, 0] and classes[F].mean_correct == 0.5
    assert classes[M].correct_per_run == [1, 1] and classes[M].det_mean_correct == 0.0
    assert classes[D].accuracy == 0.0
    assert U not in classes  # no claims expected UNVERIFIABLE
    matrix = confusion(_rows())
    assert matrix["DISPUTED"]["FALSE"] == 1 and matrix["DISPUTED"]["UNVERIFIABLE"] == 1
    assert sum(sum(r.values()) for r in matrix.values()) == 8
    precision, predicted = misleading_precision(_rows())
    assert predicted == 3 and precision == pytest.approx(2 / 3)
    assert misleading_precision([row(1, "x", V, V)]) == (None, 0)


def test_wp6_flip_rate_lists_unstable_claims() -> None:
    rate, unstable = flip_rate(_rows())
    assert rate == pytest.approx(2 / 4)
    assert [u.golden_id for u in unstable] == ["d1", "f1"]
    assert unstable[1].verdicts == ["FALSE", "MISLEADING_CONTEXT"]
    assert flip_rate([row(1, "x", V, V)]) == (0.0, [])


def test_wp6_summary_cost_latency_reliability() -> None:
    rows = _rows()
    rows[0] = rows[0].model_copy(
        update={
            "cost_usd": 0.08,
            "tokens": 800,
            "latency_ms": 4000,
            "llm_calls": 8,
            "error_flag": "timeout",
            "per_agent": {"verdict_judge": AgentUsage(runs=1, turns=2, cost_usd=0.05)},
            "snapshot_misses": 1,
            "snapshot_lookups": 4,
        }
    )
    rows[1] = rows[1].model_copy(update={"error": "llm_unavailable", "degradations": ["snapshot_miss"]})
    summary = summarize(rows, runs_requested=2, n_claims=4)
    assert summary.complete and summary.runs_completed == 2
    assert summary.accuracy.mean == pytest.approx(0.625)
    assert summary.accuracy.values == [0.75, 0.5]
    assert summary.cost.total_usd == pytest.approx(0.08)
    assert summary.cost.usd_per_claim == pytest.approx(0.01)
    assert summary.cost.latency_p95_ms == 4000
    assert summary.cost.per_agent["verdict_judge"].turns == 2
    assert summary.reliability.error_flags == {"timeout": 1}
    assert summary.reliability.request_errors == {"llm_unavailable": 1}
    assert summary.reliability.snapshot_miss_rate == pytest.approx(0.25)
    assert summary.reliability.degradations == {"snapshot_miss": 1}
    assert summary.judge_right_det_wrong == 2 and summary.det_right_judge_wrong == 1
    assert summary.split_accuracy["dev"].mean == pytest.approx(0.625)
    incomplete = summarize(rows[:5], runs_requested=2, n_claims=4)
    assert not incomplete.complete and incomplete.runs_completed == 1
