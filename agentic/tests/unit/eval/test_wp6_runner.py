"""WP6 runner (DESIGN §13.4; EV-03, EV-04, EV-05) with a fake pipeline (no WP2/WP3 needed)."""

import inspect
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from wp6_fakes import (
    GOLDEN,
    FakePipeline,
    claim_verdict,
    fake_deps_closer,
    fake_deps_factory,
    verification,
)

from claimtrace_agent.config import Settings
from claimtrace_agent.eval.runner import (
    EvalError,
    EvalOptions,
    apply_eval_settings,
    match_claim,
    read_rows,
    run_eval,
    score_result,
    snapshot_level,
)
from claimtrace_agent.models.common import ErrorFlag, RequestErrorCode, Verdict
from claimtrace_agent.models.domain import RequestFailure

pytestmark = pytest.mark.eval

ANSWERS = {g.claim_text: g.expected_verdict for g in GOLDEN}


def _options(tmp_path: Path, **kw: Any) -> EvalOptions:
    return EvalOptions(
        set_name="fake", runs=kw.pop("runs", 2), label="t", out_root=str(tmp_path / "runs"), **kw
    )


async def _run(tmp_path: Path, settings: Settings, pipeline: FakePipeline, **kw: Any) -> Any:
    resume = kw.pop("resume_dir", None)
    return await run_eval(
        GOLDEN,
        _options(tmp_path, **kw),
        settings=settings,
        runner=pipeline,
        deps_factory=fake_deps_factory,
        deps_closer=fake_deps_closer,
        resume_dir=resume,
    )


@pytest.fixture
def settings(settings_factory: Callable[..., Settings], tmp_path: Path) -> Settings:
    return settings_factory(snapshot_dir=tmp_path / "snapshots")


async def test_ev_03_runner_writes_a_row_for_every_claim_and_run(tmp_path: Path, settings: Settings) -> None:
    pipeline = FakePipeline(ANSWERS, snapshot_misses=0)
    outcome = await _run(tmp_path, settings, pipeline, runs=3, snapshot="replay", snapshot_set="s1")
    assert outcome.complete
    rows = read_rows(outcome.run_dir)
    assert sorted((r.run, r.golden_id) for r in rows) == sorted(
        (run, g.id) for run in (1, 2, 3) for g in GOLDEN
    )
    assert all(r.correct and r.det_correct for r in rows)
    assert all(r.llm_calls == 4 and r.cost_usd == pytest.approx(0.01) for r in rows)
    assert all(r.per_agent["verdict_judge"].runs == 1 for r in rows)
    assert all(r.snapshot_lookups == 1 and r.snapshot_misses == 0 for r in rows)
    # deps built once from the eval settings and closed
    deps = pipeline.calls[0]["deps"]
    assert all(c["deps"] is deps for c in pipeline.calls) and deps["closed"]
    assert deps["settings"].snapshot_mode == "replay" and deps["settings"].snapshot_set == "s1"
    config = json.loads((outcome.run_dir / "config.json").read_text(encoding="utf-8"))
    assert config["snapshot"]["level"] == 1 and config["n_claims"] == 5
    assert config["golden_ids"] == [g.id for g in GOLDEN] and len(config["settings_fingerprint"]) == 64
    assert (outcome.run_dir / "report.md").is_file() and (outcome.run_dir / "report.json").is_file()
    history = (tmp_path / "runs" / "results_history.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(history) == 1 and json.loads(history[0])["mean"] == 1.0


async def test_wp6_snapshot_misses_counted_in_strict_replay(tmp_path: Path, settings: Settings) -> None:
    outcome = await _run(
        tmp_path, settings, FakePipeline(ANSWERS, snapshot_misses=2), runs=1, snapshot="replay"
    )
    rows = read_rows(outcome.run_dir)
    assert all(r.snapshot_misses == 2 for r in rows)
    report = json.loads((outcome.run_dir / "report.json").read_text(encoding="utf-8"))
    assert report["summary"]["reliability"]["snapshot_misses"] == 10
    assert "Snapshot misses: 10" in (outcome.run_dir / "report.md").read_text(encoding="utf-8")


def test_ev_04_claim_matching_picks_max_jaccard() -> None:
    verdicts = [
        claim_verdict("Rent control is popular with tenants everywhere.", Verdict.FALSE, claim_id="c1"),
        claim_verdict(
            "Rent control improves long-term housing affordability.", Verdict.DISPUTED, claim_id="c2"
        ),
        claim_verdict("Housing is expensive.", Verdict.VERIFIED, claim_id="c3"),
    ]
    best, score = match_claim("Rent control improves long-term housing affordability.", verdicts)
    assert best is not None and best.claim_id == "c2" and score == 1.0
    row = score_result(GOLDEN[2], 1, verification(verdicts), events=[], latency_ms=5)
    assert row.extracted_count == 3 and row.matched_claim_id == "c2"  # "rent", "improve", ...


async def test_ev_04b_runner_records_matched_claim_and_extracted_count(
    tmp_path: Path, settings: Settings
) -> None:
    outcome = await _run(tmp_path, settings, FakePipeline(ANSWERS, extra_claims=True), runs=1)
    rows = read_rows(outcome.run_dir)
    assert all(r.extracted_count == 2 and r.matched_claim_id == "c1" for r in rows)
    assert all(r.correct for r in rows)


def test_wp6_request_failure_scores_unverifiable_with_error() -> None:
    failure = RequestFailure(code=RequestErrorCode.NO_CLAIMS, detail="x")
    row = score_result(GOLDEN[0], 1, failure, events=[], latency_ms=1)
    assert row.verdict == Verdict.UNVERIFIABLE and row.error == "no_claims" and not row.correct
    row_u = score_result(GOLDEN[4], 1, failure, events=[], latency_ms=1)
    assert row_u.correct and row_u.error == "no_claims"
    row_exc = score_result(GOLDEN[0], 1, RuntimeError("boom"), events=[], latency_ms=1)
    assert row_exc.error == "exception:RuntimeError"


def test_wp6_advisory_absent_counts_as_unverifiable_det() -> None:
    cv = claim_verdict(GOLDEN[4].claim_text, Verdict.UNVERIFIABLE, error_flag=ErrorFlag.TIMEOUT)
    row = score_result(GOLDEN[4], 1, verification([cv]), events=[], latency_ms=1)
    assert row.det_correct and row.error_flag == "timeout"


async def test_ev_05_incomplete_run_writes_incomplete_and_skips_history(
    tmp_path: Path, settings: Settings
) -> None:
    failing = {g.claim_text: RequestErrorCode.LLM_UNAVAILABLE for g in GOLDEN}
    pipeline = FakePipeline(ANSWERS, failures=failing)
    outcome = await _run(tmp_path, settings, pipeline, runs=2, concurrency=1, max_consecutive_failures=3)
    assert not outcome.complete
    assert outcome.aborted_reason is not None and "consecutive" in outcome.aborted_reason
    assert len(pipeline.calls) == 3  # aborted after 3 consecutive quota failures
    md = (outcome.run_dir / "report.md").read_text(encoding="utf-8")
    assert md.startswith("# INCOMPLETE")
    assert not (tmp_path / "runs" / "results_history.jsonl").exists()


async def test_wp6_resume_skips_done_rows_and_retries_failures(tmp_path: Path, settings: Settings) -> None:
    flaky = FakePipeline(ANSWERS, failures={GOLDEN[1].claim_text: RequestErrorCode.LLM_UNAVAILABLE})
    first = await _run(tmp_path, settings, flaky, runs=2, concurrency=1, max_consecutive_failures=0)
    assert not first.complete  # retryable rows present
    assert not (tmp_path / "runs" / "results_history.jsonl").exists()

    healthy = FakePipeline(ANSWERS)
    second = await _run(tmp_path, settings, healthy, runs=2, resume_dir=first.run_dir)
    assert second.complete and second.run_dir == first.run_dir
    assert [c["text"] for c in healthy.calls] == [GOLDEN[1].claim_text] * 2
    rows = read_rows(first.run_dir)
    assert len(rows) == 10 and all(r.correct for r in rows)
    assert len((tmp_path / "runs" / "results_history.jsonl").read_text(encoding="utf-8").splitlines()) == 1


async def test_wp6_resume_rejects_a_different_selection(tmp_path: Path, settings: Settings) -> None:
    first = await _run(tmp_path, settings, FakePipeline(ANSWERS), runs=1)
    with pytest.raises(EvalError, match="cannot resume"):
        await _run(tmp_path, settings, FakePipeline(ANSWERS), runs=2, resume_dir=first.run_dir)


async def test_wp6_freeze_then_replay_reproduces_verdicts(tmp_path: Path, settings: Settings) -> None:
    # live research on the freeze run gives FALSE for claim 0; a later live run would say VERIFIED
    first_text = GOLDEN[0].claim_text
    recorder = FakePipeline(ANSWERS, flip={(1, first_text): Verdict.FALSE})
    frozen_run = await _run(tmp_path, settings, recorder, runs=1, freeze_bundles="b1")
    bundles_dir = tmp_path / "snapshots" / "b1" / "bundles"
    assert len([p for p in bundles_dir.glob("*.json") if p.name != "index.json"]) == 5
    recorded = {r.golden_id: r.verdict for r in read_rows(frozen_run.run_dir)}
    assert recorded[GOLDEN[0].id] == Verdict.FALSE

    replayer = FakePipeline(ANSWERS)  # its live research would answer VERIFIED
    replay = await _run(tmp_path, settings, replayer, runs=2, use_bundles="b1")
    assert replayer.live_research == 0
    rows = read_rows(replay.run_dir)
    assert all(r.bundle_hit for r in rows)
    assert {(r.golden_id, r.verdict) for r in rows} == set(recorded.items())
    config = json.loads((replay.run_dir / "config.json").read_text(encoding="utf-8"))
    assert config["snapshot"]["level"] == 2


async def test_wp6_freeze_requires_bundle_sink_seam(tmp_path: Path, settings: Settings) -> None:
    async def no_sink(highlighted_text: str, source_url: str, *, deps: Any, trace: Any) -> Any:
        raise AssertionError("must not be called")

    with pytest.raises(EvalError, match="bundle_sink"):
        await run_eval(
            GOLDEN,
            _options(tmp_path, freeze_bundles="x"),
            settings=settings,
            runner=no_sink,
            deps_factory=fake_deps_factory,
            deps_closer=fake_deps_closer,
        )


def test_wp6_options_and_settings(settings: Settings) -> None:
    with pytest.raises(EvalError):
        EvalOptions(runs=0).validate()
    with pytest.raises(EvalError):
        EvalOptions(freeze_bundles="a", use_bundles="b").validate()
    with pytest.raises(EvalError):
        EvalOptions(cassette="x.jsonl").validate()
    opts = EvalOptions(snapshot="record", snapshot_set="s", cassette="c.jsonl", cassette_mode="replay")
    applied = apply_eval_settings(settings, opts)
    assert applied.snapshot_mode == "record" and applied.snapshot_set == "s"
    assert applied.llm_cassette_mode == "replay" and applied.llm_cassette_path == Path("c.jsonl")
    assert snapshot_level(opts, applied) == 3
    assert snapshot_level(EvalOptions(), settings) == 0


async def test_wp6_select_claims_by_ids_split_limit(tmp_path: Path, settings: Settings) -> None:
    pipeline = FakePipeline(ANSWERS)
    outcome = await _run(tmp_path, settings, pipeline, runs=1, ids=["a-01", "e-05"], split="all")
    assert {r.golden_id for r in read_rows(outcome.run_dir)} == {"a-01", "e-05"}
    holdout = await _run(tmp_path, settings, FakePipeline(ANSWERS), runs=1, split="holdout")
    assert {r.golden_id for r in read_rows(holdout.run_dir)} == {"e-05"}
    with pytest.raises(EvalError, match="unknown golden ids"):
        await _run(tmp_path, settings, FakePipeline(ANSWERS), runs=1, ids=["zz"])


def test_wp6_real_pipeline_signature_matches_the_runner_seam() -> None:
    pipeline = pytest.importorskip(
        "claimtrace_agent.orchestrator.pipeline", reason="WP3 orchestrator not present yet"
    )
    params = inspect.signature(pipeline.run_verification).parameters
    for name in ("deps", "trace", "frozen_bundles"):
        assert name in params
