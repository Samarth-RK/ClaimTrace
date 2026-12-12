"""Eval statistics (DESIGN §13.5): accuracy mean/std, per-class, confusion, flip rate, cost,
latency, reliability. Pure functions over `ResultRow`s; no I/O."""

import math
import statistics
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence

from pydantic import BaseModel, ConfigDict, Field

from claimtrace_agent.models.common import Verdict, VerdictBasis

VERDICT_ORDER: tuple[Verdict, ...] = (
    Verdict.VERIFIED,
    Verdict.FALSE,
    Verdict.DISPUTED,
    Verdict.MISLEADING_CONTEXT,
    Verdict.UNVERIFIABLE,
)
BASIS_ORDER: tuple[VerdictBasis, ...] = tuple(VerdictBasis)
NO_BASIS = "none"


class AgentUsage(BaseModel):  # DESIGN §13.5 item 6 — per-agent cost within one claim
    model_config = ConfigDict(extra="forbid")

    runs: int = 0
    turns: int = 0
    tool_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    duration_ms: int = 0
    defaulted: int = 0


class ResultRow(BaseModel):  # DESIGN §13.4 results.jsonl row
    model_config = ConfigDict(extra="ignore")

    run: int = Field(ge=1)
    golden_id: str
    expected: Verdict
    verdict: Verdict
    advisory_verdict: Verdict | None = None
    verdict_basis: VerdictBasis | None = None
    confidence: float | None = None
    correct: bool
    det_correct: bool
    error_flag: str | None = None
    error: str | None = None  # request-level failure code (RequestFailure.code) or exception class
    degradations: list[str] = []
    llm_calls: int = 0
    tool_calls: int = 0
    tokens: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    latency_ms: int = 0
    snapshot_misses: int = 0
    snapshot_lookups: int = 0
    split: str = "dev"
    claim_type: str | None = None
    extracted_count: int = 0
    matched_claim_id: str | None = None
    match_jaccard: float | None = None
    bundle_hit: bool | None = None
    per_agent: dict[str, AgentUsage] = {}


class Dist(BaseModel):  # DESIGN §13.5 — mean ± sample std with min/max
    mean: float
    std: float
    min: float
    max: float
    n: int
    values: list[float]


class ClassStats(BaseModel):  # DESIGN §13.5 item 3
    expected: Verdict
    total_per_run: int
    correct_per_run: list[int]
    mean_correct: float
    accuracy: float
    det_mean_correct: float


class UnstableClaim(BaseModel):  # DESIGN §13.5 item 5
    golden_id: str
    expected: Verdict
    verdicts: list[str]


class CostStats(BaseModel):  # DESIGN §13.5 item 6
    total_usd: float
    usd_per_claim: float
    tokens_total: int
    tokens_per_claim: float
    input_tokens: int
    output_tokens: int
    llm_calls_per_claim: float
    tool_calls_per_claim: float
    latency_p50_ms: int
    latency_p95_ms: int
    latency_mean_ms: float
    per_agent: dict[str, AgentUsage]


class Reliability(BaseModel):  # DESIGN §13.5 item 7
    error_flags: dict[str, int]
    degradations: dict[str, int]
    request_errors: dict[str, int]
    errored_claims: list[str]
    snapshot_misses: int
    snapshot_lookups: int
    snapshot_miss_rate: float | None
    bundle_hits: int
    bundle_misses: int


class RunSummary(BaseModel):  # DESIGN §13.5 — what report.json carries and compare consumes
    runs_requested: int
    runs_completed: int
    run_ids: list[int]
    n_claims: int
    rows: int
    complete: bool
    accuracy: Dist
    det_accuracy: Dist
    split_accuracy: dict[str, Dist]
    judge_right_det_wrong: int
    det_right_judge_wrong: int
    per_class: list[ClassStats]
    misleading_precision: float | None
    misleading_predicted: int
    confusion: dict[str, dict[str, int]]
    basis_confusion: dict[str, dict[str, int]]
    flip_rate: float
    unstable: list[UnstableClaim]
    per_claim_correct_rate: dict[str, float]
    per_claim_modal_verdict: dict[str, str]
    cost: CostStats
    reliability: Reliability


# DESIGN §13.5 — mean ± SAMPLE std (n-1); std = 0.0 when n < 2
def mean_std(values: Sequence[float]) -> tuple[float, float]:
    if not values:
        return 0.0, 0.0
    mean = statistics.fmean(values)
    std = statistics.stdev(values) if len(values) >= 2 else 0.0
    return mean, std


# DESIGN §13.5
def distribution(values: Sequence[float]) -> Dist:
    mean, std = mean_std(values)
    return Dist(
        mean=mean,
        std=std,
        min=min(values) if values else 0.0,
        max=max(values) if values else 0.0,
        n=len(values),
        values=list(values),
    )


# DESIGN §13.5 — nearest-rank percentile
def percentile(values: Sequence[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = max(1, math.ceil(pct / 100.0 * len(ordered)))
    return float(ordered[min(rank, len(ordered)) - 1])


# DESIGN §13.5 — accuracy of a set of rows (0.0 when empty)
def accuracy(rows: Sequence[ResultRow], *, det: bool = False) -> float:
    if not rows:
        return 0.0
    hits = sum(1 for r in rows if (r.det_correct if det else r.correct))
    return hits / len(rows)


def _by_run(rows: Iterable[ResultRow]) -> dict[int, list[ResultRow]]:
    grouped: dict[int, list[ResultRow]] = defaultdict(list)
    for row in rows:
        grouped[row.run].append(row)
    return dict(sorted(grouped.items()))


# DESIGN §13.5 item 2 — one accuracy value per run
def per_run_accuracy(rows: Sequence[ResultRow], *, det: bool = False) -> dict[int, float]:
    return {run: accuracy(group, det=det) for run, group in _by_run(rows).items()}


# DESIGN §13.5 item 3
def per_class(rows: Sequence[ResultRow]) -> list[ClassStats]:
    runs = _by_run(rows)
    out: list[ClassStats] = []
    for verdict in VERDICT_ORDER:
        correct_per_run: list[int] = []
        det_per_run: list[int] = []
        total = 0
        for group in runs.values():
            members = [r for r in group if r.expected == verdict]
            total = max(total, len(members))
            correct_per_run.append(sum(1 for r in members if r.correct))
            det_per_run.append(sum(1 for r in members if r.det_correct))
        if total == 0:
            continue
        mean_correct = statistics.fmean(correct_per_run) if correct_per_run else 0.0
        out.append(
            ClassStats(
                expected=verdict,
                total_per_run=total,
                correct_per_run=correct_per_run,
                mean_correct=mean_correct,
                accuracy=mean_correct / total,
                det_mean_correct=statistics.fmean(det_per_run) if det_per_run else 0.0,
            )
        )
    return out


# DESIGN §13.5 item 4 — expected (rows) x predicted (columns), summed over runs
def confusion(rows: Sequence[ResultRow]) -> dict[str, dict[str, int]]:
    matrix = {e.value: {p.value: 0 for p in VERDICT_ORDER} for e in VERDICT_ORDER}
    for row in rows:
        matrix[row.expected.value][row.verdict.value] += 1
    return matrix


# DESIGN §13.5 item 4 — expected verdict x predicted basis
def basis_confusion(rows: Sequence[ResultRow]) -> dict[str, dict[str, int]]:
    columns = [b.value for b in BASIS_ORDER] + [NO_BASIS]
    matrix = {e.value: dict.fromkeys(columns, 0) for e in VERDICT_ORDER}
    for row in rows:
        column = row.verdict_basis.value if row.verdict_basis is not None else NO_BASIS
        matrix[row.expected.value][column] += 1
    return matrix


# DESIGN §13.5 item 3 — precision of MISLEADING_CONTEXT predictions (None if never predicted)
def misleading_precision(rows: Sequence[ResultRow]) -> tuple[float | None, int]:
    predicted = [r for r in rows if r.verdict == Verdict.MISLEADING_CONTEXT]
    if not predicted:
        return None, 0
    hits = sum(1 for r in predicted if r.expected == Verdict.MISLEADING_CONTEXT)
    return hits / len(predicted), len(predicted)


# DESIGN §13.5 item 5 — share of claims (seen in ≥ 2 runs) whose verdict differs across runs
def flip_rate(rows: Sequence[ResultRow]) -> tuple[float, list[UnstableClaim]]:
    per_claim: dict[str, list[ResultRow]] = defaultdict(list)
    for row in rows:
        per_claim[row.golden_id].append(row)
    eligible = 0
    unstable: list[UnstableClaim] = []
    for golden_id in sorted(per_claim):
        members = sorted(per_claim[golden_id], key=lambda r: r.run)
        if len(members) < 2:
            continue
        eligible += 1
        verdicts = [r.verdict.value for r in members]
        if len(set(verdicts)) > 1:
            unstable.append(
                UnstableClaim(golden_id=golden_id, expected=members[0].expected, verdicts=verdicts)
            )
    return (len(unstable) / eligible if eligible else 0.0), unstable


def _per_claim(rows: Sequence[ResultRow]) -> tuple[dict[str, float], dict[str, str]]:
    grouped: dict[str, list[ResultRow]] = defaultdict(list)
    for row in rows:
        grouped[row.golden_id].append(row)
    rates: dict[str, float] = {}
    modal: dict[str, str] = {}
    for golden_id in sorted(grouped):
        members = grouped[golden_id]
        rates[golden_id] = sum(1 for r in members if r.correct) / len(members)
        counts = Counter(r.verdict.value for r in members)
        # ties broken by VERDICT_ORDER so the modal verdict is deterministic
        modal[golden_id] = max(counts, key=lambda v: (counts[v], -[x.value for x in VERDICT_ORDER].index(v)))
    return rates, modal


# DESIGN §13.5 item 6
def cost_stats(rows: Sequence[ResultRow]) -> CostStats:
    n = len(rows) or 1
    per_agent: dict[str, AgentUsage] = {}
    for row in rows:
        for agent, usage in row.per_agent.items():
            acc = per_agent.setdefault(agent, AgentUsage())
            acc.runs += usage.runs
            acc.turns += usage.turns
            acc.tool_calls += usage.tool_calls
            acc.input_tokens += usage.input_tokens
            acc.output_tokens += usage.output_tokens
            acc.cost_usd += usage.cost_usd
            acc.duration_ms += usage.duration_ms
            acc.defaulted += usage.defaulted
    latencies = [float(r.latency_ms) for r in rows]
    total_usd = sum(r.cost_usd for r in rows)
    tokens_total = sum(r.tokens for r in rows)
    return CostStats(
        total_usd=total_usd,
        usd_per_claim=total_usd / n,
        tokens_total=tokens_total,
        tokens_per_claim=tokens_total / n,
        input_tokens=sum(r.input_tokens for r in rows),
        output_tokens=sum(r.output_tokens for r in rows),
        llm_calls_per_claim=sum(r.llm_calls for r in rows) / n,
        tool_calls_per_claim=sum(r.tool_calls for r in rows) / n,
        latency_p50_ms=int(percentile(latencies, 50)),
        latency_p95_ms=int(percentile(latencies, 95)),
        latency_mean_ms=statistics.fmean(latencies) if latencies else 0.0,
        per_agent=dict(sorted(per_agent.items())),
    )


# DESIGN §13.5 item 7
def reliability(rows: Sequence[ResultRow]) -> Reliability:
    flags = Counter(r.error_flag for r in rows if r.error_flag)
    degradations = Counter(d for r in rows for d in r.degradations)
    request_errors = Counter(r.error for r in rows if r.error)
    errored = sorted({f"{r.golden_id}#run{r.run}" for r in rows if r.error or r.error_flag})
    misses = sum(r.snapshot_misses for r in rows)
    lookups = sum(r.snapshot_lookups for r in rows)
    return Reliability(
        error_flags=dict(sorted(flags.items())),
        degradations=dict(sorted(degradations.items())),
        request_errors=dict(sorted(request_errors.items())),
        errored_claims=errored,
        snapshot_misses=misses,
        snapshot_lookups=lookups,
        snapshot_miss_rate=(misses / lookups) if lookups else None,
        bundle_hits=sum(1 for r in rows if r.bundle_hit is True),
        bundle_misses=sum(1 for r in rows if r.bundle_hit is False),
    )


# DESIGN §13.5 — the full summary of one eval run directory
def summarize(rows: Sequence[ResultRow], *, runs_requested: int, n_claims: int) -> RunSummary:
    by_run = _by_run(rows)
    complete_runs = [run for run, group in by_run.items() if len({r.golden_id for r in group}) >= n_claims]
    judge = per_run_accuracy(rows)
    det = per_run_accuracy(rows, det=True)
    splits: dict[str, Dist] = {}
    for split in sorted({r.split for r in rows}):
        subset = [r for r in rows if r.split == split]
        splits[split] = distribution(list(per_run_accuracy(subset).values()))
    precision, predicted = misleading_precision(rows)
    rate, unstable = flip_rate(rows)
    rates, modal = _per_claim(rows)
    return RunSummary(
        runs_requested=runs_requested,
        runs_completed=len(complete_runs),
        run_ids=list(by_run),
        n_claims=n_claims,
        rows=len(rows),
        complete=len(complete_runs) >= runs_requested and len(rows) >= runs_requested * n_claims,
        accuracy=distribution(list(judge.values())),
        det_accuracy=distribution(list(det.values())),
        split_accuracy=splits,
        judge_right_det_wrong=sum(1 for r in rows if r.correct and not r.det_correct),
        det_right_judge_wrong=sum(1 for r in rows if r.det_correct and not r.correct),
        per_class=per_class(rows),
        misleading_precision=precision,
        misleading_predicted=predicted,
        confusion=confusion(rows),
        basis_confusion=basis_confusion(rows),
        flip_rate=rate,
        unstable=unstable,
        per_claim_correct_rate=rates,
        per_claim_modal_verdict=modal,
        cost=cost_stats(rows),
        reliability=reliability(rows),
    )
