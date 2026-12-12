"""Eval reports (DESIGN §13.5): report.md + report.json, history append, 5-part recap (L-07)."""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from claimtrace_agent.eval.compare import LoadedRun, keep_rule, load_run
from claimtrace_agent.eval.freeze import atomic_write_json
from claimtrace_agent.eval.stats import BASIS_ORDER, NO_BASIS, VERDICT_ORDER, Dist, RunSummary

REPORT_MD = "report.md"
REPORT_JSON = "report.json"
INCOMPLETE_MARK = "INCOMPLETE"
SECTION_TITLES = (
    "## 1. Header",
    "## 2. Accuracy",
    "## 3. Per expected verdict",
    "## 4. Confusion",
    "## 5. Stability",
    "## 6. Cost and latency",
    "## 7. Reliability",
    "## 8. Recap",
)
_SHORT = {
    "VERIFIED": "VER",
    "FALSE": "FALSE",
    "DISPUTED": "DISP",
    "MISLEADING_CONTEXT": "MISL",
    "UNVERIFIABLE": "UNVER",
}
_LEVEL_TEXT = {
    0: "0 live (nothing frozen)",
    1: "1 raw-evidence replay (search + fetch)",
    2: "2 evidence-bundle freeze (Analyst onward)",
    3: "3 exact (LLM cassette)",
}


def _pct(value: float) -> str:
    return f"{value * 100:.1f}%"


def _dist_row(name: str, dist: Dist) -> str:
    per_run = ", ".join(_pct(v) for v in dist.values)
    return (
        f"| {name} | {_pct(dist.mean)} ± {_pct(dist.std)} | {_pct(dist.min)} | {_pct(dist.max)} | {per_run} |"
    )


# DESIGN §13.5 — markdown report in the binding section order
def render_markdown(
    loaded: LoadedRun,
    *,
    complete: bool,
    aborted_reason: str | None = None,
    baseline: LoadedRun | None = None,
) -> str:
    s = loaded.summary
    cfg = loaded.config
    snapshot = cfg.get("snapshot") or {}
    level = int(snapshot.get("level", 0))
    lines: list[str] = []
    if not complete:
        lines += [
            f"# {INCOMPLETE_MARK}: eval run `{loaded.run_dir.name}`",
            "",
            f"> {INCOMPLETE_MARK} — this run did not finish; it is NOT recorded in history (L-07).",
        ]
        if aborted_reason:
            lines.append(f"> Reason: {aborted_reason}")
        lines.append("")
    else:
        lines += [f"# Eval run `{loaded.run_dir.name}`", ""]

    # 1. Header
    models = cfg.get("models") or {}
    lines += [
        SECTION_TITLES[0],
        "",
        f"- Label: `{cfg.get('label')}`",
        f"- Set / split: `{cfg.get('set')}` / `{cfg.get('split')}` ({s.n_claims} claims)",
        f"- Runs: {s.runs_completed} complete of {s.runs_requested} requested ({s.rows} rows)",
        f"- Models: {', '.join(f'{k}={v}' for k, v in sorted(models.items())) or 'unknown'}",
        f"- Prompt version: `{cfg.get('prompt_version')}` · settings fingerprint "
        f"`{str(cfg.get('settings_fingerprint', ''))[:12]}`",
        f"- Snapshot level: {_LEVEL_TEXT.get(level, str(level))} · mode `{snapshot.get('mode')}` "
        f"· set `{snapshot.get('set')}`",
    ]
    bundles = cfg.get("bundles") or {}
    if bundles.get("freeze") or bundles.get("use"):
        lines.append(f"- Bundles: freeze=`{bundles.get('freeze')}` use=`{bundles.get('use')}`")
    if cfg.get("git_sha"):
        lines.append(f"- Git: `{str(cfg['git_sha'])[:12]}`")
    lines.append("")

    # 2. Accuracy
    acc, det = s.accuracy, s.det_accuracy
    lines += [
        SECTION_TITLES[1],
        "",
        "| | mean ± std | min | max | per run |",
        "|---|---|---|---|---|",
        _dist_row("Judge verdict", acc),
        _dist_row("Deterministic advisory", det),
    ]
    for split, dist in sorted(s.split_accuracy.items()):
        lines.append(_dist_row(f"Judge, split `{split}`", dist))
    lines += [
        "",
        f"- Det-tell (L-02): judge right & advisory wrong = {s.judge_right_det_wrong}; "
        f"advisory right & judge wrong = {s.det_right_judge_wrong} (rows summed over runs). "
        "The det column tells evidence moves from judgement moves only for post-research changes "
        "(Analyst/Conflict/Judge); it is not valid for research/ranking changes.",
        "",
    ]

    # 3. Per expected verdict
    lines += [
        SECTION_TITLES[2],
        "",
        "| Expected | correct / total per run | mean correct | accuracy | det mean correct |",
        "|---|---|---|---|---|",
    ]
    for c in s.per_class:
        per_run = ", ".join(f"{x}/{c.total_per_run}" for x in c.correct_per_run)
        lines.append(
            f"| {c.expected.value} | {per_run} | {c.mean_correct:.2f}/{c.total_per_run} | "
            f"{_pct(c.accuracy)} | {c.det_mean_correct:.2f}/{c.total_per_run} |"
        )
    precision = "n/a (never predicted)" if s.misleading_precision is None else _pct(s.misleading_precision)
    lines += ["", f"- MISLEADING_CONTEXT precision: {precision} ({s.misleading_predicted} predictions)", ""]

    # 4. Confusion
    header = "| expected \\ predicted | " + " | ".join(_SHORT[v.value] for v in VERDICT_ORDER) + " |"
    lines += [
        SECTION_TITLES[3],
        "",
        "Summed over runs.",
        "",
        header,
        "|---" * (len(VERDICT_ORDER) + 1) + "|",
    ]
    for expected in VERDICT_ORDER:
        row = s.confusion[expected.value]
        lines.append(f"| {expected.value} | " + " | ".join(str(row[p.value]) for p in VERDICT_ORDER) + " |")
    basis_cols = [b.value for b in BASIS_ORDER] + [NO_BASIS]
    lines += [
        "",
        "Basis confusion (expected verdict x predicted verdict_basis):",
        "",
        "| expected \\ basis | " + " | ".join(basis_cols) + " |",
        "|---" * (len(basis_cols) + 1) + "|",
    ]
    for expected in VERDICT_ORDER:
        row = s.basis_confusion[expected.value]
        lines.append(f"| {expected.value} | " + " | ".join(str(row[b]) for b in basis_cols) + " |")
    lines.append("")

    # 5. Stability
    lines += [SECTION_TITLES[4], "", f"- Flip rate: {_pct(s.flip_rate)} ({len(s.unstable)} unstable claims)"]
    if s.accuracy.n < 2:
        lines.append("- Only one run: stability cannot be measured (L-01).")
    for u in s.unstable:
        lines.append(f"  - `{u.golden_id}` (expected {u.expected.value}): {' → '.join(u.verdicts)}")
    lines.append("")

    # 6. Cost and latency
    cost = s.cost
    lines += [
        SECTION_TITLES[5],
        "",
        f"- Estimated cost: ${cost.total_usd:.4f} total, ${cost.usd_per_claim:.4f} per claim",
        f"- Tokens: {cost.tokens_total} total ({cost.input_tokens} in / {cost.output_tokens} out), "
        f"{cost.tokens_per_claim:.0f} per claim",
        f"- LLM calls per claim: {cost.llm_calls_per_claim:.2f} · "
        f"tool calls per claim: {cost.tool_calls_per_claim:.2f}",
        f"- Latency: p50 {cost.latency_p50_ms} ms · p95 {cost.latency_p95_ms} ms · "
        f"mean {cost.latency_mean_ms:.0f} ms",
    ]
    if cost.per_agent:
        lines += [
            "",
            "| Agent | runs | turns | tool calls | tokens in/out | USD | mean ms | defaulted |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for agent, au in cost.per_agent.items():
            mean_ms = au.duration_ms / au.runs if au.runs else 0.0
            lines.append(
                f"| {agent} | {au.runs} | {au.turns} | {au.tool_calls} | "
                f"{au.input_tokens}/{au.output_tokens} | {au.cost_usd:.4f} | {mean_ms:.0f} | {au.defaulted} |"
            )
    lines.append("")

    # 7. Reliability
    rel = s.reliability
    miss_rate = "n/a" if rel.snapshot_miss_rate is None else _pct(rel.snapshot_miss_rate)

    def counts(d: dict[str, int]) -> str:
        return ", ".join(f"`{k}` {v}" for k, v in d.items()) or "none"

    lines += [
        SECTION_TITLES[6],
        "",
        f"- Error flags: {counts(rel.error_flags)}",
        f"- Request-level errors: {counts(rel.request_errors)}",
        f"- Degradations: {counts(rel.degradations)}",
        f"- Snapshot misses: {rel.snapshot_misses} of {rel.snapshot_lookups} lookups (miss rate {miss_rate})",
    ]
    if bundles.get("use"):
        lines.append(f"- Frozen bundles: {rel.bundle_hits} hits, {rel.bundle_misses} misses")
    if rel.errored_claims:
        lines.append(f"- Errors: {', '.join(rel.errored_claims)}")
    lines.append("")

    # 8. Recap (L-07)
    lines += [SECTION_TITLES[7], "", *render_recap(loaded, baseline=baseline)]
    return "\n".join(lines) + "\n"


# DESIGN §13.5 item 8 / L-07 — Did / Result / Why / Decision / Next
def render_recap(loaded: LoadedRun, *, baseline: LoadedRun | None = None) -> list[str]:
    s: RunSummary = loaded.summary
    cfg = loaded.config
    level = int((cfg.get("snapshot") or {}).get("level", 0))
    per_type = " · ".join(
        f"{_SHORT[c.expected.value]} {c.mean_correct:.1f}/{c.total_per_run}" for c in s.per_class
    )
    did = (
        f"Ran `{cfg.get('set')}`/`{cfg.get('split')}` x {s.runs_requested} at snapshot level {level}, "
        f"prompt `{cfg.get('prompt_version')}`, label `{cfg.get('label')}`."
    )
    result = (
        f"{_pct(s.accuracy.mean)} ± {_pct(s.accuracy.std)} (det {_pct(s.det_accuracy.mean)}); {per_type}; "
        f"flip rate {_pct(s.flip_rate)}; ${s.cost.usd_per_claim:.4f}/claim."
    )
    confusions = [
        (count, e, p) for e, row in s.confusion.items() for p, count in row.items() if e != p and count > 0
    ]
    confusions.sort(reverse=True)
    top = ", ".join(f"{_SHORT[e]}→{_SHORT[p]} x{n}" for n, e, p in confusions[:3]) or "no misclassifications"
    why = (
        f"Top confusions: {top}. Judge-right/det-wrong {s.judge_right_det_wrong}, "
        f"det-right/judge-wrong {s.det_right_judge_wrong}."
    )
    if baseline is not None:
        rule = keep_rule(baseline.summary, s)
        decision = f"**{rule.decision}** vs `{baseline.run_dir.name}`: {rule.reason}."
    else:
        decision = "No baseline given; treat as a baseline and compare the next change with `eval compare`."
    nxt: list[str] = []
    if not s.complete:
        nxt.append("resume the run (`eval run ... --resume RUN_DIR`) before drawing conclusions")
    if s.accuracy.n < 3:
        nxt.append("use --runs 3 or more (L-01)")
    if s.reliability.snapshot_misses:
        nxt.append("re-record the snapshot set (misses mean part of the run was live/empty)")
    if s.per_class:
        weakest = min(s.per_class, key=lambda c: c.accuracy)
        nxt.append(
            f"weakest class is {weakest.expected.value} ({_pct(weakest.accuracy)}); "
            "change one thing at a time (L-04)"
        )
    return [
        f"- **Did:** {did}",
        f"- **Result:** {result}",
        f"- **Why:** {why}",
        f"- **Decision:** {decision}",
        f"- **Next:** {'; '.join(nxt) or 'none'}.",
    ]


# DESIGN §13.5 — results_history.jsonl summary line
def history_entry(loaded: LoadedRun) -> dict[str, Any]:
    s = loaded.summary
    cfg = loaded.config
    return {
        "label": cfg.get("label"),
        "run_dir": loaded.run_dir.name,
        "timestamp": cfg.get("created_at") or datetime.now(UTC).isoformat(),
        "set": cfg.get("set"),
        "split": cfg.get("split"),
        "runs": s.accuracy.n,
        "mean": s.accuracy.mean,
        "std": s.accuracy.std,
        "det_mean": s.det_accuracy.mean,
        "per_type": {c.expected.value: [c.mean_correct, c.total_per_run] for c in s.per_class},
        "cost_usd": s.cost.total_usd,
        "prompt_version": cfg.get("prompt_version"),
        "snapshot_level": (cfg.get("snapshot") or {}).get("level"),
        "complete": True,
    }


# DESIGN §13.5 / L-07 — only complete runs; idempotent per run directory
def append_history(history_path: Path, loaded: LoadedRun) -> bool:
    if not loaded.summary.complete:
        return False
    history_path.parent.mkdir(parents=True, exist_ok=True)
    if history_path.is_file():
        for line in history_path.read_text(encoding="utf-8").splitlines():
            try:
                if json.loads(line).get("run_dir") == loaded.run_dir.name:
                    return False
            except ValueError:
                continue
    with history_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(history_entry(loaded), sort_keys=True) + "\n")
    return True


# DESIGN §13.4-13.5 — write report.md/report.json; append history when complete
def write_reports(
    run_dir: Path,
    *,
    complete: bool | None = None,
    aborted_reason: str | None = None,
    baseline_dir: Path | None = None,
    history_path: Path | None = None,
) -> LoadedRun:
    from claimtrace_agent.eval.runner import is_retryable  # runner imports this module lazily

    loaded = load_run(run_dir)
    finished = loaded.summary.complete and not any(is_retryable(r) for r in loaded.rows)
    is_complete = finished if complete is None else (complete and finished)
    baseline = load_run(baseline_dir) if baseline_dir is not None else None
    markdown = render_markdown(loaded, complete=is_complete, aborted_reason=aborted_reason, baseline=baseline)
    (loaded.run_dir / REPORT_MD).write_text(markdown, encoding="utf-8")
    payload: dict[str, Any] = {
        "complete": is_complete,
        "aborted_reason": aborted_reason,
        "config": loaded.config,
        "summary": loaded.summary.model_dump(mode="json"),
    }
    atomic_write_json(loaded.run_dir / REPORT_JSON, payload)
    if is_complete:
        append_history(history_path or loaded.run_dir.parent / "results_history.jsonl", loaded)
    return loaded
