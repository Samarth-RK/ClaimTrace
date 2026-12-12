"""Eval runner (DESIGN §13.4): N runs x golden claims through `run_verification()` in-process.

Seams (BUILD_PLAN WP6): the pipeline callable (`runner=`) and the deps factory/closer are
injectable, so the harness is testable with fakes before WP3 lands. Defaults are imported
lazily from `claimtrace_agent.orchestrator`.

Run directory `eval_runs/<UTC-timestamp>_<label>/`:
    config.json     settings fingerprint, models, prompt version, git SHA, options, golden ids
    results.jsonl   one `ResultRow` per (run, claim), appended as each claim finishes
    report.md/json  written at the end (INCOMPLETE if the run did not finish)
Resumable: `run_eval(..., resume_dir=RUN_DIR)` skips finished (run, claim) pairs and retries
rows that failed for quota/transport reasons.
"""

import asyncio
import importlib
import inspect
import json
import re
import subprocess
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, cast

from claimtrace_agent.config import Settings, settings_fingerprint
from claimtrace_agent.eval.freeze import (
    BundleRecorder,
    BundleStore,
    FrozenBundles,
    atomic_write_json,
    load_bundles,
)
from claimtrace_agent.eval.golden import GoldenClaim, jaccard
from claimtrace_agent.eval.stats import AgentUsage, ResultRow
from claimtrace_agent.models.common import (
    Degradation,
    ErrorFlag,
    ModelTier,
    RequestErrorCode,
    Verdict,
)
from claimtrace_agent.models.domain import ClaimVerdict, RequestFailure, VerificationResult
from claimtrace_agent.models.llm import Usage
from claimtrace_agent.models.trace import TraceEvent, TraceEventType
from claimtrace_agent.pricing import estimate_cost
from claimtrace_agent.tracing import TraceEmitter

SnapshotMode = Literal["off", "record", "replay", "replay_or_live"]
PipelineResult = VerificationResult | RequestFailure
PipelineRunner = Callable[..., Awaitable[PipelineResult]]
DepsFactory = Callable[[Settings], Any]
DepsCloser = Callable[[Any], Awaitable[None]]

DEFAULT_SOURCE_URL = "https://example.org/eval"
DEFAULT_OUT_ROOT = Path("eval_runs")
RESULTS_FILE = "results.jsonl"
CONFIG_FILE = "config.json"
HISTORY_FILE = "results_history.jsonl"
# DESIGN §13.4 / L-24 — rows with these outcomes are retried on resume (quota / transport)
RETRYABLE_ERRORS = {RequestErrorCode.LLM_UNAVAILABLE.value, RequestErrorCode.SERVICE_BUSY.value}
RETRYABLE_FLAGS = {ErrorFlag.LLM_UNAVAILABLE.value}


class EvalError(RuntimeError):
    """The eval cannot start (bad options, missing pipeline seam, mismatched resume dir)."""


@dataclass
class EvalOptions:  # DESIGN §13.4 CLI options
    set_name: str = "claims_v1"
    split: Literal["dev", "holdout", "all"] = "all"
    runs: int = 3
    label: str = "run"
    snapshot: SnapshotMode | None = None
    snapshot_set: str | None = None
    freeze_bundles: str | None = None
    use_bundles: str | None = None
    cassette: str | None = None
    cassette_mode: Literal["record", "replay"] | None = None
    concurrency: int = 2
    limit: int | None = None
    ids: list[str] | None = None
    claim_interval_s: float = 0.0
    max_consecutive_failures: int = 3
    out_root: str = str(DEFAULT_OUT_ROOT)
    golden_path: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    # DESIGN §13.4
    def validate(self) -> None:
        if self.runs < 1:
            raise EvalError("--runs must be >= 1")
        if self.concurrency < 1:
            raise EvalError("--concurrency must be >= 1")
        if self.freeze_bundles and self.use_bundles:
            raise EvalError("--freeze-bundles and --use-bundles are mutually exclusive")
        if (self.cassette is None) != (self.cassette_mode is None):
            raise EvalError("--cassette and --cassette-mode go together")


@dataclass
class EvalOutcome:  # DESIGN §13.4
    run_dir: Path
    complete: bool
    rows: list[ResultRow]
    aborted_reason: str | None = None


# DESIGN §13.3 — which snapshot level a configuration measures at
def snapshot_level(options: EvalOptions, settings: Settings) -> int:
    if options.cassette_mode == "replay" or settings.llm_cassette_mode == "replay":
        return 3
    if options.use_bundles:
        return 2
    if settings.snapshot_mode in ("replay", "replay_or_live"):
        return 1
    return 0


# DESIGN §13.4 — settings for the eval: snapshot + cassette overrides on top of the env
def apply_eval_settings(settings: Settings, options: EvalOptions) -> Settings:
    update: dict[str, Any] = {}
    if options.snapshot is not None:
        update["snapshot_mode"] = options.snapshot
    if options.snapshot_set is not None:
        update["snapshot_set"] = options.snapshot_set
    if options.cassette is not None and options.cassette_mode is not None:
        update["llm_cassette_mode"] = options.cassette_mode
        update["llm_cassette_path"] = Path(options.cassette)
    return settings.model_copy(update=update) if update else settings


# DESIGN §13.4 — `--split`, `--ids`, `--limit` applied in that order
def select_claims(golden: Sequence[GoldenClaim], options: EvalOptions) -> list[GoldenClaim]:
    selected = [g for g in golden if options.split == "all" or g.split == options.split]
    if options.ids:
        wanted = set(options.ids)
        unknown = wanted - {g.id for g in selected}
        if unknown:
            raise EvalError(f"unknown golden ids for this set/split: {sorted(unknown)}")
        selected = [g for g in selected if g.id in wanted]
    if options.limit is not None:
        selected = selected[: options.limit]
    if not selected:
        raise EvalError("no golden claims selected")
    return selected


# DESIGN §13.4 — claim matching: the extracted claim with the highest token Jaccard
def match_claim(claim_text: str, verdicts: Sequence[ClaimVerdict]) -> tuple[ClaimVerdict | None, float]:
    best: ClaimVerdict | None = None
    best_score = -1.0
    for verdict in verdicts:
        score = jaccard(claim_text, verdict.claim_text)
        if score > best_score:
            best, best_score = verdict, score
    return best, max(best_score, 0.0)


def _usage_from_dict(data: Any) -> Usage:
    try:
        return Usage.model_validate(data)
    except ValueError:
        return Usage()


def _usage_totals(usage: Usage) -> tuple[int, int, int]:
    total = usage.input_tokens + usage.output_tokens + usage.cache_read_tokens + usage.cache_write_tokens
    return total, usage.input_tokens, usage.output_tokens


def _count_snapshot_misses(events: Sequence[TraceEvent]) -> int:
    return sum(
        1
        for e in events
        if e.type == TraceEventType.DEGRADATION and e.data.get("flag") == Degradation.SNAPSHOT_MISS.value
    )


def _usage_from_events(events: Sequence[TraceEvent]) -> tuple[int, Usage, float]:
    calls = 0
    usage = Usage()
    cost = 0.0
    for event in events:
        if event.type != TraceEventType.LLM_CALL:
            continue
        calls += 1
        call_usage = _usage_from_dict(event.data.get("usage", {}))
        usage = usage + call_usage
        cost += estimate_cost(call_usage, str(event.data.get("model", "")))
    return calls, usage, cost


# DESIGN §13.4 — turn one pipeline outcome into a results.jsonl row
def score_result(
    golden: GoldenClaim,
    run: int,
    result: PipelineResult | BaseException,
    *,
    events: Sequence[TraceEvent],
    latency_ms: int,
    snapshot_mode: str = "off",
    frozen: FrozenBundles | None = None,
) -> ResultRow:
    expected = golden.expected_verdict
    base: dict[str, Any] = {
        "run": run,
        "golden_id": golden.id,
        "expected": expected,
        "split": golden.split,
        "claim_type": golden.type.value,
        "latency_ms": latency_ms,
    }
    if not isinstance(result, VerificationResult):
        # DESIGN §13.4 — request-level failure scores UNVERIFIABLE with an `error` field
        if isinstance(result, RequestFailure):
            error = result.code.value
        else:
            error = f"exception:{type(result).__name__}"
        calls, usage, cost = _usage_from_events(events)
        total, inp, out = _usage_totals(usage)
        is_unverifiable = expected == Verdict.UNVERIFIABLE
        return ResultRow(
            **base,
            verdict=Verdict.UNVERIFIABLE,
            correct=is_unverifiable,
            det_correct=is_unverifiable,
            error=error,
            llm_calls=calls,
            tokens=total,
            input_tokens=inp,
            output_tokens=out,
            cost_usd=cost,
            snapshot_misses=_count_snapshot_misses(events),
        )

    matched, score = match_claim(golden.claim_text, result.verdicts)
    assert matched is not None  # noqa: S101 — VerificationResult.verdicts has min_length=1
    # L-02 det column: advisory verdict; absent advisory (system error) counts as UNVERIFIABLE
    det_verdict = matched.advisory_verdict or Verdict.UNVERIFIABLE
    summary = result.trace
    total, inp, out = _usage_totals(summary.usage)
    per_agent: dict[str, AgentUsage] = {}
    for run_summary in summary.agent_runs:
        acc = per_agent.setdefault(run_summary.agent.value, AgentUsage())
        acc.runs += 1
        acc.turns += run_summary.turns
        acc.tool_calls += run_summary.tool_calls
        acc.input_tokens += run_summary.usage.input_tokens
        acc.output_tokens += run_summary.usage.output_tokens
        acc.cost_usd += estimate_cost(run_summary.usage, run_summary.model)
        acc.duration_ms += run_summary.duration_ms
        acc.defaulted += 1 if run_summary.status == "defaulted" else 0
    queries = [q for v in result.verdicts for q in v.queries]
    lookups = sum(1 for q in queries if q.snapshot_hit is not None)
    misses = 0
    if snapshot_mode in ("replay", "replay_or_live"):
        query_misses = sum(1 for q in queries if q.snapshot_hit is False)
        misses = max(_count_snapshot_misses(events), query_misses)
        misses = max(misses, sum(1 for v in result.verdicts for d in v.degradations if d == "snapshot_miss"))
    return ResultRow(
        **base,
        verdict=matched.verdict,
        advisory_verdict=matched.advisory_verdict,
        verdict_basis=matched.verdict_basis,
        confidence=matched.confidence,
        correct=matched.verdict == expected,
        det_correct=det_verdict == expected,
        error_flag=matched.error_flag.value if matched.error_flag else None,
        degradations=list(matched.degradations),
        llm_calls=summary.llm_calls,
        tool_calls=summary.tool_calls,
        tokens=total,
        input_tokens=inp,
        output_tokens=out,
        cost_usd=summary.estimated_cost_usd,
        snapshot_misses=misses,
        snapshot_lookups=max(lookups, misses),
        extracted_count=len(result.verdicts),
        matched_claim_id=matched.claim_id,
        match_jaccard=round(score, 4),
        bundle_hit=frozen.has_text(matched.claim_text) if frozen is not None else None,
        per_agent=per_agent,
    )


# DESIGN §13.4 / L-24 — quota/transport failures: counted toward the abort guard, retried on resume
def is_retryable(row: ResultRow) -> bool:
    if row.error and (row.error in RETRYABLE_ERRORS or row.error.startswith("exception:")):
        return True
    return row.error_flag in RETRYABLE_FLAGS


def accepts_kwarg(fn: Callable[..., Any], name: str) -> bool:
    # DESIGN §13.3 — the bundle_sink seam is optional in the pipeline signature
    try:
        params = inspect.signature(fn).parameters.values()
    except (TypeError, ValueError):
        return False
    return any(p.name == name or p.kind is inspect.Parameter.VAR_KEYWORD for p in params)


def _optional_attr(module_name: str, attr: str) -> Any:
    try:
        module = importlib.import_module(module_name)
    except ImportError:
        return None
    return getattr(module, attr, None)


# DESIGN §13.4 — WP3 defaults, resolved lazily (WP6 must import without WP3)
def default_pipeline() -> tuple[PipelineRunner, DepsFactory, DepsCloser]:
    runner = _optional_attr("claimtrace_agent.orchestrator.pipeline", "run_verification")
    factory = _optional_attr("claimtrace_agent.orchestrator.deps", "build_default_deps")
    closer = _optional_attr("claimtrace_agent.orchestrator.deps", "aclose_deps")
    if runner is None or factory is None or closer is None:
        raise EvalError(
            "the orchestrator (WP3: orchestrator.pipeline.run_verification, "
            "orchestrator.deps.build_default_deps/aclose_deps) is not available"
        )
    return (
        cast(PipelineRunner, runner),
        cast(DepsFactory, factory),
        cast(DepsCloser, closer),
    )


# DESIGN §13.4 config.json — prompt version without importing prompts at module load
def prompt_version() -> str:
    value = _optional_attr("claimtrace_agent.prompts.versions", "PROMPT_VERSION")
    return str(value) if value is not None else "unknown"


# DESIGN §13.4 config.json — "git SHA if available"
def git_sha(cwd: Path | None = None) -> str | None:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"],  # noqa: S607 — fixed argv, no user input
            capture_output=True,
            text=True,
            timeout=5,
            cwd=cwd,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    sha = out.stdout.strip()
    return sha if out.returncode == 0 and sha else None


def _safe_label(label: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "-", label).strip("-") or "run"


# DESIGN §13.4 — eval_runs/<UTC-timestamp>_<label>/
def new_run_dir(out_root: Path, label: str, now: datetime) -> Path:
    stamp = now.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    path = Path(out_root) / f"{stamp}_{_safe_label(label)}"
    suffix = 1
    while path.exists():
        suffix += 1
        path = Path(out_root) / f"{stamp}_{_safe_label(label)}-{suffix}"
    return path


# DESIGN §13.4 config.json
def build_config(
    settings: Settings, options: EvalOptions, claims: Sequence[GoldenClaim], now: datetime
) -> dict[str, Any]:
    version = prompt_version()
    return {
        "label": options.label,
        "set": options.set_name,
        "split": options.split,
        "runs": options.runs,
        "created_at": now.astimezone(UTC).isoformat(),
        "settings_fingerprint": settings_fingerprint(settings, prompt_version=version),
        "prompt_version": version,
        "models": {
            tier.value: f"{settings.provider_kind(tier)}:{settings.model_for(tier)}" for tier in ModelTier
        },
        "agent_tiers": {a.value: t.value for a, t in settings.agent_tier_map().items()},
        "snapshot": {
            "mode": settings.snapshot_mode,
            "set": settings.snapshot_set,
            "level": snapshot_level(options, settings),
        },
        "bundles": {"freeze": options.freeze_bundles, "use": options.use_bundles},
        "cassette": {"mode": settings.llm_cassette_mode, "path": str(settings.llm_cassette_path)},
        "git_sha": git_sha(),
        "options": asdict(options),
        "golden_ids": [c.id for c in claims],
        "n_claims": len(claims),
    }


# DESIGN §13.4 — rows already in results.jsonl (bad lines are skipped, never fatal)
def read_rows(run_dir: Path) -> list[ResultRow]:
    path = Path(run_dir) / RESULTS_FILE
    rows: list[ResultRow] = []
    if not path.is_file():
        return rows
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            rows.append(ResultRow.model_validate_json(line))
        except ValueError:
            continue
    return rows


def _write_rows(run_dir: Path, rows: Sequence[ResultRow]) -> None:
    path = Path(run_dir) / RESULTS_FILE
    tmp = path.with_suffix(".jsonl.tmp")
    tmp.write_text("".join(r.model_dump_json() + "\n" for r in rows), encoding="utf-8")
    tmp.replace(path)


def _append_row(run_dir: Path, row: ResultRow) -> None:
    with (Path(run_dir) / RESULTS_FILE).open("a", encoding="utf-8") as fh:
        fh.write(row.model_dump_json() + "\n")
        fh.flush()


class _StartSpacer:
    """DESIGN §13.4 / L-24 — minimum spacing between claim starts (free-tier friendliness)."""

    def __init__(
        self, interval_s: float, clock: Callable[[], float], sleep: Callable[[float], Awaitable[None]]
    ):
        self.interval_s = interval_s
        self.clock = clock
        self.sleep = sleep
        self._lock = asyncio.Lock()
        self._last: float | None = None

    async def wait(self) -> None:
        if self.interval_s <= 0:
            return
        async with self._lock:
            now = self.clock()
            if self._last is not None and now - self._last < self.interval_s:
                await self.sleep(self.interval_s - (now - self._last))
            self._last = self.clock()


# DESIGN §13.4 — the eval loop
async def run_eval(
    golden: Sequence[GoldenClaim],
    options: EvalOptions,
    *,
    settings: Settings,
    runner: PipelineRunner | None = None,
    deps_factory: DepsFactory | None = None,
    deps_closer: DepsCloser | None = None,
    resume_dir: Path | None = None,
    clock: Callable[[], float] = time.monotonic,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    write_report: bool = True,
) -> EvalOutcome:
    options.validate()
    settings = apply_eval_settings(settings, options)
    if runner is None or deps_factory is None:
        default_runner, default_factory, default_closer = default_pipeline()
        runner = runner or default_runner
        deps_factory = deps_factory or default_factory
        deps_closer = deps_closer or default_closer
    claims = select_claims(golden, options)

    bundle_root = Path(settings.snapshot_dir)
    store: BundleStore | None = None
    frozen: FrozenBundles | None = None
    if options.freeze_bundles:
        if not accepts_kwarg(runner, "bundle_sink"):
            raise EvalError(
                "--freeze-bundles needs run_verification(..., bundle_sink=...) "
                "(docs/amendments/WP6.md A-1); the pipeline does not expose it yet"
            )
        store = BundleStore(bundle_root / options.freeze_bundles)
    if options.use_bundles:
        frozen = load_bundles(bundle_root / options.use_bundles, {c.id for c in claims})

    # ---- run directory: new or resumed ----
    if resume_dir is not None:
        run_dir = Path(resume_dir)
        cfg_path = run_dir / CONFIG_FILE
        if not cfg_path.is_file():
            raise EvalError(f"cannot resume: {cfg_path} not found")
        previous = json.loads(cfg_path.read_text(encoding="utf-8"))
        if previous.get("golden_ids") != [c.id for c in claims] or previous.get("runs") != options.runs:
            raise EvalError("cannot resume: claim selection or --runs differs from the original run")
        # §0 wp8.2 — rows from two configurations must not mix (models, tiers, prompt version, …)
        recorded = previous.get("settings_fingerprint")
        current = settings_fingerprint(settings, prompt_version=prompt_version())
        if recorded is not None and recorded != current:
            raise EvalError(
                "cannot resume: the settings fingerprint differs from the original run "
                "(model, AGENT_TIER_*/AGENT_MODEL_* override, prompt version or retrieval setting changed)"
            )
        kept = [r for r in read_rows(run_dir) if not is_retryable(r)]
        _write_rows(run_dir, kept)
    else:
        run_dir = new_run_dir(Path(options.out_root), options.label, now())
        run_dir.mkdir(parents=True, exist_ok=False)
        atomic_write_json(run_dir / CONFIG_FILE, build_config(settings, options, claims, now()))
        (run_dir / RESULTS_FILE).touch()
        kept = []

    done = {(r.run, r.golden_id) for r in kept}
    rows: list[ResultRow] = list(kept)
    todo = [(run, c) for run in range(1, options.runs + 1) for c in claims if (run, c.id) not in done]

    abort = asyncio.Event()
    abort_reason: list[str] = []
    consecutive_failures = 0
    semaphore = asyncio.Semaphore(options.concurrency)
    spacer = _StartSpacer(options.claim_interval_s, clock, sleep)
    pipeline: PipelineRunner = runner
    pass_sink = store is not None

    async def one(run: int, claim: GoldenClaim, deps: Any) -> None:
        nonlocal consecutive_failures
        async with semaphore:
            if abort.is_set():
                return
            await spacer.wait()
            if abort.is_set():
                return
            trace = TraceEmitter(f"eval-r{run}-{claim.id}")
            kwargs: dict[str, Any] = {"deps": deps, "trace": trace}
            if frozen is not None:
                kwargs["frozen_bundles"] = frozen
            if pass_sink and store is not None and run == 1:
                kwargs["bundle_sink"] = BundleRecorder(store, claim.id)
            started = clock()
            outcome: PipelineResult | BaseException
            try:
                outcome = await pipeline(
                    claim.claim_text, claim.source_of_truth_url or DEFAULT_SOURCE_URL, **kwargs
                )
            except Exception as exc:  # DESIGN §10.1 says it never raises; the eval still survives
                outcome = exc
            latency_ms = round((clock() - started) * 1000)
            row = score_result(
                claim,
                run,
                outcome,
                events=trace.events,
                latency_ms=latency_ms,
                snapshot_mode=settings.snapshot_mode,
                frozen=frozen,
            )
            rows.append(row)
            _append_row(run_dir, row)
            if is_retryable(row):
                consecutive_failures += 1
                limit = options.max_consecutive_failures
                if limit > 0 and consecutive_failures >= limit and not abort.is_set():
                    abort_reason.append(
                        f"{consecutive_failures} consecutive quota/transport failures "
                        f"(last: {row.error or row.error_flag}); resume with `eval run --resume {run_dir}`"
                    )
                    abort.set()
            else:
                consecutive_failures = 0

    deps_result = deps_factory(settings)
    deps = await deps_result if inspect.isawaitable(deps_result) else deps_result
    try:
        await asyncio.gather(*(one(run, claim, deps) for run, claim in todo))
    finally:
        if deps_closer is not None:
            await deps_closer(deps)
        done_pairs = {(r.run, r.golden_id) for r in rows}
        complete = (
            not abort.is_set()
            and all((run, c.id) in done_pairs for run in range(1, options.runs + 1) for c in claims)
            and not any(is_retryable(r) for r in rows)
        )
        if write_report:
            from claimtrace_agent.eval.report import write_reports

            write_reports(
                run_dir, complete=complete, aborted_reason=abort_reason[0] if abort_reason else None
            )
    return EvalOutcome(
        run_dir=run_dir,
        complete=complete,
        rows=sorted(rows, key=lambda r: (r.run, r.golden_id)),
        aborted_reason=abort_reason[0] if abort_reason else None,
    )
