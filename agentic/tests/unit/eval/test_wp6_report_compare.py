"""WP6 report rendering, compare keep-rule and CLI (DESIGN §13.4-13.6; EV-07, EV-08)."""

import json
from collections.abc import Callable
from pathlib import Path

import pytest
from wp6_fakes import GOLDEN, FakePipeline, fake_deps_closer, fake_deps_factory, row

from claimtrace_agent.config import Settings
from claimtrace_agent.eval.__main__ import main
from claimtrace_agent.eval.compare import claim_changes, keep_rule, load_run, render_comparison
from claimtrace_agent.eval.report import INCOMPLETE_MARK, SECTION_TITLES, write_reports
from claimtrace_agent.eval.runner import CONFIG_FILE, RESULTS_FILE, EvalOptions, run_eval
from claimtrace_agent.eval.stats import ResultRow, RunSummary, summarize
from claimtrace_agent.models.common import Verdict

pytestmark = pytest.mark.eval

V, F, D, M, U = (
    Verdict.VERIFIED,
    Verdict.FALSE,
    Verdict.DISPUTED,
    Verdict.MISLEADING_CONTEXT,
    Verdict.UNVERIFIABLE,
)
CLAIMS = [("v1", V), ("f1", F), ("d1", D), ("m1", M), ("u1", U)]


def _summary(correct_per_run: list[int], *, loser: str | None = None) -> RunSummary:
    """N runs over the 5 CLAIMS; run i gets the first correct_per_run[i] claims right.
    `loser` makes that claim wrong in every run."""
    rows: list[ResultRow] = []
    for run, n_correct in enumerate(correct_per_run, start=1):
        for i, (gid, expected) in enumerate(CLAIMS):
            ok = i < n_correct and gid != loser
            got = expected if ok else (U if expected != U else F)
            rows.append(row(run, gid, expected, got))
    return summarize(rows, runs_requested=len(correct_per_run), n_claims=len(CLAIMS))


def test_ev_08_keep_rule_cases() -> None:
    base = _summary([3, 3, 4])  # mean 0.667, std ~0.115
    better = _summary([5, 5, 5])
    worse = _summary([1, 1, 2])
    same = _summary([3, 4, 3])
    assert keep_rule(base, better).decision == "KEEP"
    assert keep_rule(base, worse).decision == "REVERT"
    assert keep_rule(base, same).decision == "INCONCLUSIVE"
    assert "run more N" in keep_rule(base, same).reason
    # N = 1 on either side is always INCONCLUSIVE (L-01)
    assert keep_rule(_summary([1]), _summary([5])).decision == "INCONCLUSIVE"
    assert keep_rule(base, _summary([5])).decision == "INCONCLUSIVE"
    # zero noise and zero delta is not a KEEP
    assert keep_rule(_summary([3, 3]), _summary([3, 3])).decision == "INCONCLUSIVE"


def test_ev_08b_keep_blocked_by_class_regression() -> None:
    # A: all correct except u1 never; B: gains 2 claims overall but loses f1 (more than 1/run? no: 1)
    a = _summary([2, 2, 2])  # v1,f1 correct
    b_rows: list[ResultRow] = []
    for run in (1, 2, 3):
        b_rows += [
            row(run, "v1", V, V),
            row(run, "f1", F, U),
            row(run, "d1", D, D),
            row(run, "m1", M, M),
            row(run, "u1", U, U),
        ]
    b = summarize(b_rows, runs_requested=3, n_claims=5)
    assert keep_rule(a, b).decision == "KEEP"  # f1 class loses exactly 1 claim: allowed
    rule = keep_rule(a, b)
    assert rule.class_losses["FALSE"] == pytest.approx(1.0)


def test_wp6_claim_changes_fixed_broken_flipped() -> None:
    a = _summary([2, 2])  # v1,f1 right
    b = _summary([3, 3], loser="v1")  # f1,d1 right
    changes = {c.golden_id: c.kind for c in claim_changes(a, b)}
    assert changes == {"v1": "broken", "d1": "fixed"}


async def _make_run(tmp_path: Path, settings: Settings, label: str, flip: bool, runs: int = 2) -> Path:
    answers = {g.claim_text: g.expected_verdict for g in GOLDEN}
    if flip:
        answers[GOLDEN[3].claim_text] = Verdict.FALSE
    outcome = await run_eval(
        GOLDEN,
        EvalOptions(set_name="fake", runs=runs, label=label, out_root=str(tmp_path / "runs")),
        settings=settings,
        runner=FakePipeline(answers),
        deps_factory=fake_deps_factory,
        deps_closer=fake_deps_closer,
    )
    return outcome.run_dir


async def test_ev_07_report_sections_in_order(
    tmp_path: Path, settings_factory: Callable[..., Settings]
) -> None:
    run_dir = await _make_run(tmp_path, settings_factory(), "base", flip=True)
    md = (run_dir / "report.md").read_text(encoding="utf-8")
    positions = [md.index(title) for title in SECTION_TITLES]
    assert positions == sorted(positions)
    for needle in (
        "mean ± std",
        "Deterministic advisory",
        "MISLEADING_CONTEXT precision",
        "expected \\ predicted",
        "Basis confusion",
        "Flip rate",
        "Estimated cost",
        "Latency: p50",
        "| verdict_judge |",
        "Error flags",
        "Snapshot misses",
        "**Did:**",
        "**Result:**",
        "**Why:**",
        "**Decision:**",
        "**Next:**",
    ):
        assert needle in md, needle
    assert "80.0% ± 0.0%" in md  # 4/5 in both runs
    report = json.loads((run_dir / "report.json").read_text(encoding="utf-8"))
    assert report["complete"] and report["summary"]["accuracy"]["mean"] == pytest.approx(0.8)


async def test_wp6_report_incomplete_from_partial_results(
    tmp_path: Path, settings_factory: Callable[..., Settings]
) -> None:
    run_dir = await _make_run(tmp_path, settings_factory(), "partial", flip=False)
    lines = (run_dir / RESULTS_FILE).read_text(encoding="utf-8").splitlines()
    (run_dir / RESULTS_FILE).write_text("\n".join(lines[:7]) + "\n{broken json\n", encoding="utf-8")
    history = tmp_path / "other_history.jsonl"
    loaded = write_reports(run_dir, history_path=history)
    assert not loaded.summary.complete
    assert (run_dir / "report.md").read_text(encoding="utf-8").startswith(f"# {INCOMPLETE_MARK}")
    assert not history.exists()


async def test_wp6_compare_and_cli(
    tmp_path: Path, settings_factory: Callable[..., Settings], capsys: pytest.CaptureFixture[str]
) -> None:
    settings = settings_factory()
    a = await _make_run(tmp_path, settings, "a", flip=True)
    b = await _make_run(tmp_path, settings, "b", flip=False)
    md = render_comparison(load_run(a), load_run(b))
    assert "Keep-rule: **KEEP**" in md
    assert "| d-04 | fixed |" in md

    assert main(["compare", str(a), str(b), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["changes"][0]["golden_id"] == "d-04" and payload["changes"][0]["kind"] == "fixed"

    assert main(["report", str(b), "--baseline", str(a)]) == 0
    out = capsys.readouterr().out
    assert "**Decision:** **KEEP**" in out

    assert main(["golden", "stats"]) == 0
    stats = json.loads(capsys.readouterr().out)
    assert stats["claims"] == 25 and stats["splits"] == {"dev": 20, "holdout": 5}

    assert main(["snapshot", "verify", "nope", "--snapshot-dir", str(tmp_path)]) == 1
    capsys.readouterr()
    assert main(["report", str(tmp_path / "missing")]) == 1
    assert (a / CONFIG_FILE).is_file()


def test_wp6_cli_help(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--help"])
    assert exc.value.code == 0
    assert "run" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        main(["run", "--help"])
    out = capsys.readouterr().out
    for flag in ("--snapshot", "--freeze-bundles", "--use-bundles", "--cassette", "--resume", "--ids"):
        assert flag in out
