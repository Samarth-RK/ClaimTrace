"""Eval CLI (DESIGN §13.4): `python -m claimtrace_agent.eval {run,report,compare,snapshot,golden}`."""

import argparse
import asyncio
import json
import sys
from collections.abc import Sequence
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
from claimtrace_agent.eval.runner import EvalError, EvalOptions, run_eval

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_INCOMPLETE = 2


def _csv(value: str) -> list[str]:
    return [part.strip() for part in value.split(",") if part.strip()]


# DESIGN §13.4 — argument parser
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m claimtrace_agent.eval",
        description="ClaimTrace eval harness (DESIGN §13): N-run golden evaluation with snapshot replay.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="run the golden set through run_verification() N times")
    run.add_argument("--set", dest="set_name", default="claims_v1", help="golden set name or path")
    run.add_argument("--split", choices=["dev", "holdout", "all"], default="all")
    run.add_argument("--runs", type=int, default=3, help="repeat count (default 3, L-01)")
    run.add_argument("--label", default="run")
    run.add_argument(
        "--snapshot",
        choices=["off", "record", "replay", "replay_or_live"],
        default=None,
        help="level-1 search/fetch snapshot mode (default: SNAPSHOT_MODE from env)",
    )
    run.add_argument("--snapshot-set", default=None, help="snapshot set name (default: SNAPSHOT_SET)")
    bundles = run.add_mutually_exclusive_group()
    bundles.add_argument(
        "--freeze-bundles",
        metavar="NAME",
        default=None,
        help="level 2: record evidence bundles from run 1 into snapshots/NAME/bundles",
    )
    bundles.add_argument(
        "--use-bundles",
        metavar="NAME",
        default=None,
        help="level 2: replay evidence bundles from snapshots/NAME/bundles",
    )
    run.add_argument("--cassette", metavar="PATH", default=None, help="level 3: LLM cassette file")
    run.add_argument("--cassette-mode", choices=["record", "replay"], default=None)
    run.add_argument("--concurrency", type=int, default=2, help="claims in flight (default 2)")
    run.add_argument("--limit", type=int, default=None)
    run.add_argument("--ids", type=_csv, default=None, help="comma-separated golden ids")
    run.add_argument(
        "--claim-interval-s",
        type=float,
        default=0.0,
        help="minimum seconds between claim starts (free-tier pacing)",
    )
    run.add_argument(
        "--max-consecutive-failures",
        type=int,
        default=3,
        help="abort (resumable) after N consecutive quota/transport failures; 0 = never",
    )
    run.add_argument("--out", dest="out_root", default="eval_runs", help="output root (default eval_runs)")
    run.add_argument("--resume", metavar="RUN_DIR", default=None, help="continue an interrupted run")
    run.add_argument(
        "--baseline", metavar="RUN_DIR", default=None, help="baseline run for the recap Decision"
    )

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


def _cmd_run(args: argparse.Namespace) -> int:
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
    print(f"run dir: {outcome.run_dir}")
    print(f"report:  {outcome.run_dir / REPORT_MD}")
    if not outcome.complete:
        print(f"INCOMPLETE: {outcome.aborted_reason or 'not every (run, claim) finished cleanly'}")
        print(
            f"resume with: python -m claimtrace_agent.eval run --set {args.set_name} --runs {args.runs} "
            f"--resume {outcome.run_dir}"
        )
        return EXIT_INCOMPLETE
    return EXIT_OK


def _cmd_report(args: argparse.Namespace) -> int:
    loaded = write_reports(Path(args.run_dir), baseline_dir=Path(args.baseline) if args.baseline else None)
    print((loaded.run_dir / REPORT_MD).read_text(encoding="utf-8"))
    return EXIT_OK


def _cmd_compare(args: argparse.Namespace) -> int:
    a, b = load_run(Path(args.run_dir_a)), load_run(Path(args.run_dir_b))
    if args.json:
        print(json.dumps(comparison_json(a, b), indent=2, default=str))
    else:
        print(render_comparison(a, b))
    return EXIT_OK


def _cmd_snapshot(args: argparse.Namespace) -> int:
    root = Path(args.snapshot_dir) if args.snapshot_dir else Path(get_settings().snapshot_dir)
    report: dict[str, Any] = verify_snapshot_set(root / args.name)
    print(json.dumps(report, indent=2))
    return EXIT_OK if report["ok"] else EXIT_ERROR


def _cmd_golden(args: argparse.Namespace) -> int:
    claims = load_golden(resolve_set_path(args.set_name))
    if args.golden_command == "stats":
        counts = {k.value: v for k, v in class_counts(claims).items()}
        splits = {s: sum(1 for c in claims if c.split == s) for s in ("dev", "holdout")}
        print(json.dumps({"claims": len(claims), "per_verdict": counts, "splits": splits}, indent=2))
        return EXIT_OK
    texts = collect_prompt_texts()
    if not texts:
        print("prompts not present: nothing to check")
        return EXIT_OK
    findings = find_contamination(claims, texts)
    for finding in findings:
        print(f"CONTAMINATION: {finding}")
    print(f"checked {len(claims)} claims against {len(texts)} prompt texts: {len(findings)} findings")
    return EXIT_ERROR if findings else EXIT_OK


# DESIGN §13.4 — CLI entry point
def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    handlers = {
        "run": _cmd_run,
        "report": _cmd_report,
        "compare": _cmd_compare,
        "snapshot": _cmd_snapshot,
        "golden": _cmd_golden,
    }
    try:
        return handlers[args.command](args)
    except (EvalError, GoldenSetError, FileNotFoundError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    raise SystemExit(main())
