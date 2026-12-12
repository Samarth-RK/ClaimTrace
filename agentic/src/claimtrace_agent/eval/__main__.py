"""Eval CLI (DESIGN §13.4): `python -m claimtrace_agent.eval {run,report,compare,snapshot,golden}`."""

import argparse
import asyncio
import json
import re
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from claimtrace_agent.config import get_settings
from claimtrace_agent.eval.compare import comparison_json, load_run, render_comparison
from claimtrace_agent.eval.freeze import verify_snapshot_set
from claimtrace_agent.eval.golden import (
    GoldenSetError,
    class_counts,
    collect_prompt_texts,
    find_contamination,
    load_golden,
    resolve_set_path,
)
from claimtrace_agent.eval.report import REPORT_MD, write_reports
from claimtrace_agent.eval.runner import CONFIG_FILE, EvalError, EvalOptions, run_eval

# §0 wp8.1 — console output must not crash on a legacy code page (cp1252 has no "→").
# Markdown written to disk stays UTF-8; only what is printed is folded to ASCII when needed.
CONSOLE_FALLBACKS: dict[str, str] = {
    "\u2192": "->",  # →
    "\u2190": "<-",  # ←
    "\u2194": "<->",  # ↔
    "\u00b1": "+/-",  # ±
    "\u00d7": "x",  # multiplication sign
    "\u2265": ">=",  # ≥
    "\u2264": "<=",  # ≤
    "\u2260": "!=",  # ≠
    "\u2014": "-",  # —
    "\u2013": "-",  # en dash
    "\u2026": "...",  # …
    "\u2018": "'",
    "\u2019": "'",
    "\u201c": '"',
    "\u201d": '"',
}


# §0 wp8.1 — `text` as the stream can encode it: unchanged when it fits, else ASCII fallbacks
# for the symbols the reports use and "?" for anything else
def console_text(text: str, encoding: str | None) -> str:
    encoding = encoding or "utf-8"
    try:
        text.encode(encoding)
        return text
    except LookupError:
        return text
    except UnicodeEncodeError:
        pass
    out: list[str] = []
    for char in text:
        try:
            char.encode(encoding)
            out.append(char)
        except UnicodeEncodeError:
            out.append(CONSOLE_FALLBACKS.get(char, "?"))
    return "".join(out)


# §0 wp8.1 — never let an unencodable character kill the CLI (stdout/stderr errors="replace")
def configure_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(errors="replace")
        except (ValueError, OSError, TypeError):
            continue


def _out(text: str, *, err: bool = False) -> None:
    stream = sys.stderr if err else sys.stdout
    print(console_text(text, getattr(stream, "encoding", None)), file=stream)


EXIT_OK = 0
EXIT_ERROR = 1
EXIT_INCOMPLETE = 2


def _csv(value: str) -> list[str]:
    return [part.strip() for part in value.split(",") if part.strip()]


# DESIGN §13.4 — `run` options. §0 wp8.2: with suppress=True every default is SUPPRESS, so a
# parse returns only the flags the user actually typed (used to restore/refuse on --resume).
def _add_run_args(parser: argparse.ArgumentParser, *, suppress: bool = False) -> None:
    def d(value: Any) -> Any:
        return argparse.SUPPRESS if suppress else value

    parser.add_argument("--set", dest="set_name", default=d("claims_v1"), help="golden set name or path")
    parser.add_argument("--split", choices=["dev", "holdout", "all"], default=d("all"))
    parser.add_argument("--runs", type=int, default=d(3), help="repeat count (default 3, L-01)")
    parser.add_argument("--label", default=d("run"))
    parser.add_argument(
        "--snapshot",
        choices=["off", "record", "replay", "replay_or_live"],
        default=d(None),
        help="level-1 search/fetch snapshot mode (default: SNAPSHOT_MODE from env)",
    )
    parser.add_argument("--snapshot-set", default=d(None), help="snapshot set name (default: SNAPSHOT_SET)")
    bundles = parser.add_mutually_exclusive_group()
    bundles.add_argument(
        "--freeze-bundles",
        metavar="NAME",
        default=d(None),
        help="level 2: record evidence bundles from run 1 into snapshots/NAME/bundles",
    )
    bundles.add_argument(
        "--use-bundles",
        metavar="NAME",
        default=d(None),
        help="level 2: replay evidence bundles from snapshots/NAME/bundles",
    )
    parser.add_argument("--cassette", metavar="PATH", default=d(None), help="level 3: LLM cassette file")
    parser.add_argument("--cassette-mode", choices=["record", "replay"], default=d(None))
    parser.add_argument("--concurrency", type=int, default=d(2), help="claims in flight (default 2)")
    parser.add_argument("--limit", type=int, default=d(None))
    parser.add_argument("--ids", type=_csv, default=d(None), help="comma-separated golden ids")
    parser.add_argument(
        "--claim-interval-s",
        type=float,
        default=d(0.0),
        help="minimum seconds between claim starts (free-tier pacing)",
    )
    parser.add_argument(
        "--max-consecutive-failures",
        type=int,
        default=d(3),
        help="abort (resumable) after N consecutive quota/transport failures; 0 = never",
    )
    parser.add_argument(
        "--out", dest="out_root", default=d("eval_runs"), help="output root (default eval_runs)"
    )
    parser.add_argument("--resume", metavar="RUN_DIR", default=d(None), help="continue an interrupted run")
    parser.add_argument(
        "--baseline", metavar="RUN_DIR", default=d(None), help="baseline run for the recap Decision"
    )


# DESIGN §13.4 — argument parser
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m claimtrace_agent.eval",
        description="ClaimTrace eval harness (DESIGN §13): N-run golden evaluation with snapshot replay.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="run the golden set through run_verification() N times")
    _add_run_args(run)

    report = sub.add_parser("report", help="(re)write report.md/report.json for a run directory")
    report.add_argument("run_dir")
    report.add_argument("--baseline", metavar="RUN_DIR", default=None)

    compare = sub.add_parser("compare", help="compare two run directories (keep-rule, §13.6)")
    compare.add_argument("run_dir_a")
    compare.add_argument("run_dir_b")
    compare.add_argument("--json", action="store_true", help="print JSON instead of markdown")

    snapshot = sub.add_parser("snapshot", help="snapshot-set utilities")
    snap_sub = snapshot.add_subparsers(dest="snapshot_command", required=True)
    verify = snap_sub.add_parser("verify", help="count entries and check JSON validity of a snapshot set")
    verify.add_argument("name")
    verify.add_argument("--snapshot-dir", default=None, help="default: SNAPSHOT_DIR")

    golden = sub.add_parser("golden", help="golden-set utilities")
    golden_sub = golden.add_subparsers(dest="golden_command", required=True)
    stats = golden_sub.add_parser("stats", help="validate a golden set and print class/split counts")
    stats.add_argument("--set", dest="set_name", default="claims_v1")
    contam = golden_sub.add_parser("contamination", help="run the §13.7 contamination guard")
    contam.add_argument("--set", dest="set_name", default="claims_v1")
    return parser


# §0 wp8.2 — option dests restored from config.json on --resume. Pacing flags may change on a
# resume (a quota hit is the usual reason to resume); every other typed flag must match.
RESTORED_DESTS: tuple[str, ...] = (
    "set_name",
    "split",
    "runs",
    "label",
    "snapshot",
    "snapshot_set",
    "freeze_bundles",
    "use_bundles",
    "cassette",
    "cassette_mode",
    "concurrency",
    "limit",
    "ids",
    "claim_interval_s",
    "max_consecutive_failures",
    "out_root",
)
PACING_DESTS: frozenset[str] = frozenset({"concurrency", "claim_interval_s", "max_consecutive_failures"})
_FLAG_FOR: dict[str, str] = {"set_name": "--set", "out_root": "--out"}


def _flag(dest: str) -> str:
    return _FLAG_FOR.get(dest, "--" + dest.replace("_", "-"))


# §0 wp8.2 — the run flags the user actually typed (defaults suppressed)
def explicit_run_dests(run_argv: Sequence[str]) -> set[str]:
    parser = argparse.ArgumentParser(add_help=False)
    _add_run_args(parser, suppress=True)
    known, _ = parser.parse_known_args(list(run_argv))
    return set(vars(known))


# §0 wp8.2 — restore the original run's options from RUN_DIR/config.json; refuse conflicting flags
def restore_resume_options(args: argparse.Namespace, explicit: set[str]) -> None:
    cfg_path = Path(args.resume) / CONFIG_FILE
    if not cfg_path.is_file():
        raise EvalError(f"cannot resume: {cfg_path} not found")
    config = json.loads(cfg_path.read_text(encoding="utf-8"))
    stored = config.get("options")
    if not isinstance(stored, dict):
        raise EvalError(f"cannot resume: {cfg_path} has no recorded options")
    conflicts: list[str] = []
    for dest in RESTORED_DESTS:
        if dest not in stored:
            continue
        recorded = stored[dest]
        if dest in explicit and dest not in PACING_DESTS and getattr(args, dest) != recorded:
            conflicts.append(f"{_flag(dest)} {getattr(args, dest)!r} (recorded: {recorded!r})")
        elif dest not in explicit:
            setattr(args, dest, recorded)
    if conflicts:
        raise EvalError(
            "cannot resume: these flags differ from the original run: "
            + "; ".join(conflicts)
            + f". Drop them; `--resume {args.resume}` restores the original options."
        )
    # the original run used SNAPSHOT_MODE/SNAPSHOT_SET from its env: pin the recorded values
    snap = config.get("snapshot")
    if isinstance(snap, dict):
        if args.snapshot is None and snap.get("mode"):
            args.snapshot = snap["mode"]
        if args.snapshot_set is None and snap.get("set"):
            args.snapshot_set = snap["set"]


def _quote(value: str) -> str:
    return value if re.fullmatch(r"[A-Za-z0-9_./:\\=,+-]+", value) else '"' + value.replace('"', '\\"') + '"'


# §0 wp8.2 — a command that reproduces the run (every non-default option) plus --resume
def resume_command(options: EvalOptions, run_dir: Path) -> str:
    defaults = EvalOptions()
    parts = ["python -m claimtrace_agent.eval run"]
    for dest in RESTORED_DESTS:
        value = getattr(options, dest)
        if dest not in ("set_name", "runs") and value == getattr(defaults, dest):
            continue
        if value is None:
            continue
        text = ",".join(value) if isinstance(value, list) else str(value)
        parts.append(f"{_flag(dest)} {_quote(text)}")
    parts.append(f"--resume {_quote(Path(run_dir).as_posix())}")
    return " ".join(parts)


def _cmd_run(args: argparse.Namespace, argv: Sequence[str] = ()) -> int:
    if args.resume:
        restore_resume_options(args, explicit_run_dests(argv))
    path = resolve_set_path(args.set_name)
    golden = load_golden(path)
    options = EvalOptions(
        set_name=args.set_name,
        split=args.split,
        runs=args.runs,
        label=args.label,
        snapshot=args.snapshot,
        snapshot_set=args.snapshot_set,
        freeze_bundles=args.freeze_bundles,
        use_bundles=args.use_bundles,
        cassette=args.cassette,
        cassette_mode=args.cassette_mode,
        concurrency=args.concurrency,
        limit=args.limit,
        ids=args.ids,
        claim_interval_s=args.claim_interval_s,
        max_consecutive_failures=args.max_consecutive_failures,
        out_root=args.out_root,
        golden_path=str(path),
    )
    outcome = asyncio.run(
        run_eval(
            golden,
            options,
            settings=get_settings(),
            resume_dir=Path(args.resume) if args.resume else None,
        )
    )
    if args.baseline:
        write_reports(
            outcome.run_dir,
            complete=outcome.complete,
            aborted_reason=outcome.aborted_reason,
            baseline_dir=Path(args.baseline),
        )
    _out(f"run dir: {outcome.run_dir}")
    _out(f"report:  {outcome.run_dir / REPORT_MD}")
    if not outcome.complete:
        _out(f"INCOMPLETE: {outcome.aborted_reason or 'not every (run, claim) finished cleanly'}")
        _out(f"resume with: {resume_command(options, outcome.run_dir)}")
        return EXIT_INCOMPLETE
    return EXIT_OK


def _cmd_report(args: argparse.Namespace) -> int:
    loaded = write_reports(Path(args.run_dir), baseline_dir=Path(args.baseline) if args.baseline else None)
    _out((loaded.run_dir / REPORT_MD).read_text(encoding="utf-8"))
    return EXIT_OK


def _cmd_compare(args: argparse.Namespace) -> int:
    a, b = load_run(Path(args.run_dir_a)), load_run(Path(args.run_dir_b))
    if args.json:
        _out(json.dumps(comparison_json(a, b), indent=2, default=str))
    else:
        _out(render_comparison(a, b))
    return EXIT_OK


def _cmd_snapshot(args: argparse.Namespace) -> int:
    root = Path(args.snapshot_dir) if args.snapshot_dir else Path(get_settings().snapshot_dir)
    report: dict[str, Any] = verify_snapshot_set(root / args.name)
    _out(json.dumps(report, indent=2))
    return EXIT_OK if report["ok"] else EXIT_ERROR


def _cmd_golden(args: argparse.Namespace) -> int:
    claims = load_golden(resolve_set_path(args.set_name))
    if args.golden_command == "stats":
        counts = {k.value: v for k, v in class_counts(claims).items()}
        splits = {s: sum(1 for c in claims if c.split == s) for s in ("dev", "holdout")}
        _out(json.dumps({"claims": len(claims), "per_verdict": counts, "splits": splits}, indent=2))
        return EXIT_OK
    texts = collect_prompt_texts()
    if not texts:
        _out("prompts not present: nothing to check")
        return EXIT_OK
    findings = find_contamination(claims, texts)
    for finding in findings:
        _out(f"CONTAMINATION: {finding}")
    _out(f"checked {len(claims)} claims against {len(texts)} prompt texts: {len(findings)} findings")
    return EXIT_ERROR if findings else EXIT_OK


# DESIGN §13.4 — CLI entry point
def main(argv: Sequence[str] | None = None) -> int:
    configure_console()
    raw = list(sys.argv[1:] if argv is None else argv)
    args = build_parser().parse_args(raw)
    run_argv = raw[raw.index("run") + 1 :] if "run" in raw else []
    handlers: dict[str, Callable[[argparse.Namespace], int]] = {
        "run": lambda a: _cmd_run(a, run_argv),
        "report": _cmd_report,
        "compare": _cmd_compare,
        "snapshot": _cmd_snapshot,
        "golden": _cmd_golden,
    }
    try:
        return handlers[args.command](args)
    except (EvalError, GoldenSetError, FileNotFoundError) as exc:
        _out(f"error: {exc}", err=True)
        return EXIT_ERROR


if __name__ == "__main__":
    raise SystemExit(main())
