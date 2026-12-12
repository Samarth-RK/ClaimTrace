"""WP8 polish — eval CLI console safety (§0 wp8.1) and resume config restore (§0 wp8.2)."""

import io
import json
import shlex
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from wp6_fakes import GOLDEN, FakePipeline, fake_deps_closer, fake_deps_factory

from claimtrace_agent.config import Settings
from claimtrace_agent.eval import __main__ as cli
from claimtrace_agent.eval.runner import RESULTS_FILE, EvalError, EvalOptions, run_eval
from claimtrace_agent.models.common import Verdict

pytestmark = pytest.mark.eval

ANSWERS = {g.claim_text: g.expected_verdict for g in GOLDEN}


async def _make_run(tmp_path: Path, settings: Settings, label: str, **kw: Any) -> Path:
    answers = dict(ANSWERS)
    if kw.pop("flip", False):
        answers[GOLDEN[3].claim_text] = Verdict.FALSE
    options = EvalOptions(
        set_name="fake", runs=kw.pop("runs", 2), label=label, out_root=str(tmp_path / "runs"), **kw
    )
    outcome = await run_eval(
        GOLDEN,
        options,
        settings=settings,
        runner=FakePipeline(answers),
        deps_factory=fake_deps_factory,
        deps_closer=fake_deps_closer,
    )
    return outcome.run_dir


def _make_unstable(run_dir: Path) -> None:
    """Give claim a-01 a different verdict in run 2, so the report lists an unstable claim."""
    path = run_dir / RESULTS_FILE
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    for row in rows:
        if row["golden_id"] == "a-01" and row["run"] == 2:
            row["verdict"], row["correct"] = Verdict.FALSE.value, False
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


class _Cp1252Console:
    """A strict cp1252 text stream like a redirected Windows console (PYTHONIOENCODING=cp1252)."""

    def __init__(self) -> None:
        self.raw = io.BytesIO()
        self.stream = io.TextIOWrapper(self.raw, encoding="cp1252", errors="strict")

    def text(self) -> str:
        self.stream.flush()
        return self.raw.getvalue().decode("cp1252")


# ---------------------------------------------------------------- §0 wp8.1 console


def test_wp8_console_text_folds_only_when_needed() -> None:
    assert cli.console_text("a → b ± c", "utf-8") == "a → b ± c"
    assert cli.console_text("a → b ± c", "cp1252") == "a -> b ± c"  # ± exists in cp1252
    assert cli.console_text("a → b ± c ✓", "ascii") == "a -> b +/- c ?"


async def test_wp8_compare_and_unstable_report_on_cp1252_console(
    tmp_path: Path, settings_factory: Callable[..., Settings], monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = settings_factory()
    a = await _make_run(tmp_path, settings, "a", flip=True)
    b = await _make_run(tmp_path, settings, "b")
    _make_unstable(b)
    with pytest.raises(UnicodeEncodeError):  # the failure mode being fixed
        "→".encode("cp1252")

    console = _Cp1252Console()
    monkeypatch.setattr("sys.stdout", console.stream)
    assert cli.main(["compare", str(a), str(b)]) == 0
    out = console.text()
    assert "# Eval comparison: a -> b" in out and "→" not in out

    console = _Cp1252Console()
    monkeypatch.setattr("sys.stdout", console.stream)
    assert cli.main(["report", str(b)]) == 0
    out = console.text()
    assert "`a-01`" in out and "VERIFIED -> FALSE" in out
    # the report on disk keeps its UTF-8 arrows
    assert "VERIFIED → FALSE" in (b / "report.md").read_text(encoding="utf-8")


# ---------------------------------------------------------------- §0 wp8.2 resume


def test_wp8_explicit_run_dests_only_typed_flags() -> None:
    assert cli.explicit_run_dests(["--resume", "x"]) == {"resume"}
    assert cli.explicit_run_dests(["--split", "dev", "--ids", "a,b", "--out=o"]) == {
        "split",
        "ids",
        "out_root",
    }


async def test_wp8_resume_restores_recorded_options(
    tmp_path: Path, settings_factory: Callable[..., Settings]
) -> None:
    settings = settings_factory(snapshot_dir=tmp_path / "snapshots")
    run_dir = await _make_run(
        tmp_path, settings, "sel", runs=1, split="dev", ids=["a-01", "b-02", "c-03"], limit=2, concurrency=1
    )
    args = cli.build_parser().parse_args(["run", "--resume", str(run_dir), "--concurrency", "4"])
    cli.restore_resume_options(args, cli.explicit_run_dests(["--resume", str(run_dir), "--concurrency", "4"]))
    assert (args.set_name, args.split, args.runs, args.label) == ("fake", "dev", 1, "sel")
    assert args.ids == ["a-01", "b-02", "c-03"] and args.limit == 2
    assert args.out_root == str(tmp_path / "runs")
    assert args.concurrency == 4  # pacing flags may change on resume
    assert args.snapshot == "off" and args.snapshot_set == "default"  # pinned from the recorded env


async def test_wp8_resume_refuses_conflicting_flags(
    tmp_path: Path, settings_factory: Callable[..., Settings]
) -> None:
    run_dir = await _make_run(tmp_path, settings_factory(), "c", runs=1, split="dev")
    argv = ["--resume", str(run_dir), "--split", "holdout", "--runs", "3"]
    args = cli.build_parser().parse_args(["run", *argv])
    with pytest.raises(EvalError, match=r"--split 'holdout' \(recorded: 'dev'\).*--runs 3 \(recorded: 1\)"):
        cli.restore_resume_options(args, cli.explicit_run_dests(argv))
    # the same value typed again is not a conflict
    argv = ["--resume", str(run_dir), "--split", "dev"]
    args = cli.build_parser().parse_args(["run", *argv])
    cli.restore_resume_options(args, cli.explicit_run_dests(argv))
    assert args.split == "dev"


def test_wp8_resume_hint_reproduces_the_run(tmp_path: Path) -> None:
    options = EvalOptions(
        set_name="claims_v1",
        split="dev",
        runs=5,
        label="judge opus",
        snapshot="replay",
        snapshot_set="golden-2026",
        use_bundles="frozen1",
        concurrency=1,
        limit=7,
        ids=["a-01", "b-02"],
        claim_interval_s=12.5,
        max_consecutive_failures=0,
        out_root="eval_runs",
    )
    run_dir = tmp_path / "runs" / "20261213T000000Z_judge-opus"
    hint = cli.resume_command(options, run_dir)
    prefix = "python -m claimtrace_agent.eval "
    assert hint.startswith(prefix)
    args = cli.build_parser().parse_args(shlex.split(hint[len(prefix) :], posix=True))
    for field in (
        "set_name",
        "split",
        "runs",
        "label",
        "snapshot",
        "snapshot_set",
        "use_bundles",
        "concurrency",
        "limit",
        "ids",
        "claim_interval_s",
        "max_consecutive_failures",
        "out_root",
    ):
        assert getattr(args, field) == getattr(options, field), field
    assert Path(args.resume) == run_dir


async def test_wp8_resume_refuses_a_changed_settings_fingerprint(
    tmp_path: Path, settings_factory: Callable[..., Settings]
) -> None:
    run_dir = await _make_run(tmp_path, settings_factory(), "fp", runs=1)
    with pytest.raises(EvalError, match="settings fingerprint differs"):
        await run_eval(
            GOLDEN,
            EvalOptions(set_name="fake", runs=1, label="fp", out_root=str(tmp_path / "runs")),
            settings=settings_factory(agent_model_verdict_judge="claude-opus-5-5"),
            runner=FakePipeline(ANSWERS),
            deps_factory=fake_deps_factory,
            deps_closer=fake_deps_closer,
            resume_dir=run_dir,
        )
