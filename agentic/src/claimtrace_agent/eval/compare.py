"""Run comparison and keep-rule (DESIGN §13.6, L-01, L-04)."""

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from claimtrace_agent.eval.stats import ResultRow, RunSummary, summarize

Decision = Literal["KEEP", "REVERT", "INCONCLUSIVE"]
CLASS_LOSS_LIMIT = 1.0  # DESIGN §13.6 — no verdict class may lose more than 1 claim on average


@dataclass
class LoadedRun:  # DESIGN §13.4 run directory contents
    run_dir: Path
    config: dict[str, Any]
    rows: list[ResultRow]
    summary: RunSummary


# DESIGN §13.4 — config.json + results.jsonl → summary (always recomputed from rows)
def load_run(run_dir: Path) -> LoadedRun:
    from claimtrace_agent.eval.runner import CONFIG_FILE, read_rows  # runner imports report lazily

    run_dir = Path(run_dir)
    cfg_path = run_dir / CONFIG_FILE
    if not cfg_path.is_file():
        raise FileNotFoundError(f"{cfg_path} not found (is {run_dir} an eval run directory?)")
    config = json.loads(cfg_path.read_text(encoding="utf-8"))
    rows = read_rows(run_dir)
    n_claims = int(config.get("n_claims") or len({r.golden_id for r in rows}))
    summary = summarize(rows, runs_requested=int(config.get("runs", 1)), n_claims=n_claims)
    return LoadedRun(run_dir=run_dir, config=config, rows=rows, summary=summary)


@dataclass
class KeepRule:  # DESIGN §13.6
    decision: Decision
    reason: str
    delta: float
    noise: float
    class_losses: dict[str, float] = field(default_factory=dict)


# DESIGN §13.6 — KEEP / REVERT / INCONCLUSIVE; N = 1 on either side → INCONCLUSIVE (L-01)
def keep_rule(a: RunSummary, b: RunSummary) -> KeepRule:
    delta = b.accuracy.mean - a.accuracy.mean
    noise = max(a.accuracy.std, b.accuracy.std)
    a_classes = {c.expected.value: c.mean_correct for c in a.per_class}
    losses: dict[str, float] = {
        c.expected.value: a_classes[c.expected.value] - c.mean_correct
        for c in b.per_class
        if c.expected.value in a_classes
    }
    losing = {k: v for k, v in losses.items() if v > CLASS_LOSS_LIMIT}
    if a.accuracy.n < 2 or b.accuracy.n < 2:
        return KeepRule(
            "INCONCLUSIVE",
            "N = 1 on at least one side: a single run carries ±8-12 pp noise (L-01); run --runs 3",
            delta,
            noise,
            losses,
        )
    # amendment WP6 A-3: KEEP also needs a strictly positive delta (std 0 and delta 0 is no gain)
    if delta > 0 and delta >= noise and not losing:
        return KeepRule(
            "KEEP", f"delta {delta:+.3f} >= noise band {noise:.3f}, no class regressed", delta, noise, losses
        )
    if delta < -noise:
        return KeepRule("REVERT", f"delta {delta:+.3f} < -noise band {noise:.3f}", delta, noise, losses)
    if losing:
        reason = "class regression: " + ", ".join(f"{k} -{v:.2f}" for k, v in sorted(losing.items()))
    else:
        reason = f"delta {delta:+.3f} inside noise band {noise:.3f}"
    return KeepRule(
        "INCONCLUSIVE",
        reason + "; run more N or use a level-2 snapshot (--use-bundles)",
        delta,
        noise,
        losses,
    )


@dataclass
class ClaimChange:  # DESIGN §13.6 per-claim changes
    golden_id: str
    kind: Literal["fixed", "broken", "flipped"]
    a_rate: float
    b_rate: float
    a_verdict: str
    b_verdict: str


# DESIGN §13.6 — fixed (A majority wrong → B majority right), broken (inverse), flipped (modal verdict
# changed without changing majority correctness)
def claim_changes(a: RunSummary, b: RunSummary) -> list[ClaimChange]:
    changes: list[ClaimChange] = []
    for golden_id in sorted(set(a.per_claim_correct_rate) & set(b.per_claim_correct_rate)):
        ra, rb = a.per_claim_correct_rate[golden_id], b.per_claim_correct_rate[golden_id]
        va, vb = a.per_claim_modal_verdict[golden_id], b.per_claim_modal_verdict[golden_id]
        if ra < 0.5 <= rb:
            kind: Literal["fixed", "broken", "flipped"] = "fixed"
        elif rb < 0.5 <= ra:
            kind = "broken"
        elif va != vb:
            kind = "flipped"
        else:
            continue
        changes.append(ClaimChange(golden_id, kind, ra, rb, va, vb))
    return changes


# DESIGN §13.6 / L-04 — comparability warnings (same set, split, snapshot level)
def comparability_warnings(a: LoadedRun, b: LoadedRun) -> list[str]:
    warnings: list[str] = []
    for key in ("set", "split"):
        if a.config.get(key) != b.config.get(key):
            warnings.append(f"different {key}: {a.config.get(key)} vs {b.config.get(key)}")
    level_a = (a.config.get("snapshot") or {}).get("level")
    level_b = (b.config.get("snapshot") or {}).get("level")
    if level_a != level_b:
        warnings.append(f"different snapshot level: {level_a} vs {level_b} (L-04: compare like with like)")
    if a.config.get("golden_ids") != b.config.get("golden_ids"):
        warnings.append("different claim selection")
    if not a.summary.complete or not b.summary.complete:
        warnings.append("at least one run is INCOMPLETE")
    return warnings


def _fmt_delta(a: float, b: float, *, pct: bool = False, digits: int = 3) -> str:
    if pct:
        return f"{a * 100:.1f}% → {b * 100:.1f}% ({(b - a) * 100:+.1f} pp)"
    return f"{a:.{digits}f} → {b:.{digits}f} ({b - a:+.{digits}f})"


def _opt(value: float | None) -> str:
    return "-" if value is None else f"{value * 100:.1f}%"


# DESIGN §13.6 — markdown comparison: every §13.5 metric delta, per-claim changes, keep-rule
def render_comparison(a: LoadedRun, b: LoadedRun) -> str:
    sa, sb = a.summary, b.summary
    rule = keep_rule(sa, sb)
    lines = [
        f"# Eval comparison: {a.config.get('label')} → {b.config.get('label')}",
        "",
        f"- A: `{a.run_dir.name}` (N={sa.accuracy.n}, prompt {a.config.get('prompt_version')})",
        f"- B: `{b.run_dir.name}` (N={sb.accuracy.n}, prompt {b.config.get('prompt_version')})",
    ]
    for warning in comparability_warnings(a, b):
        lines.append(f"- WARNING: {warning}")
    lines += [
        "",
        f"## Keep-rule: **{rule.decision}**",
        "",
        rule.reason,
        "",
        "## Metric deltas",
        "",
        "| Metric | A → B |",
        "|---|---|",
        f"| Accuracy mean | {_fmt_delta(sa.accuracy.mean, sb.accuracy.mean, pct=True)} |",
        f"| Accuracy std | {_fmt_delta(sa.accuracy.std, sb.accuracy.std, pct=True)} |",
        f"| Det. advisory accuracy | {_fmt_delta(sa.det_accuracy.mean, sb.det_accuracy.mean, pct=True)} |",
        f"| Flip rate | {_fmt_delta(sa.flip_rate, sb.flip_rate, pct=True)} |",
        f"| USD per claim | {_fmt_delta(sa.cost.usd_per_claim, sb.cost.usd_per_claim, digits=4)} |",
        f"| Tokens per claim | {_fmt_delta(sa.cost.tokens_per_claim, sb.cost.tokens_per_claim, digits=0)} |",
        f"| LLM calls per claim | "
        f"{_fmt_delta(sa.cost.llm_calls_per_claim, sb.cost.llm_calls_per_claim, digits=2)} |",
        f"| Latency p50 ms | {sa.cost.latency_p50_ms} → {sb.cost.latency_p50_ms} |",
        f"| Latency p95 ms | {sa.cost.latency_p95_ms} → {sb.cost.latency_p95_ms} |",
        f"| Errored claims | {len(sa.reliability.errored_claims)} → {len(sb.reliability.errored_claims)} |",
        f"| Snapshot misses | {sa.reliability.snapshot_misses} → {sb.reliability.snapshot_misses} |",
    ]
    if sa.misleading_precision is not None or sb.misleading_precision is not None:
        lines.append(
            f"| MISLEADING precision | {_opt(sa.misleading_precision)} → {_opt(sb.misleading_precision)} |"
        )
    lines += [
        "",
        "## Per verdict (mean correct per run)",
        "",
        "| Expected | A | B | Δ |",
        "|---|---|---|---|",
    ]
    a_classes = {c.expected.value: c for c in sa.per_class}
    for c in sb.per_class:
        prev = a_classes.get(c.expected.value)
        if prev is None:
            continue
        lines.append(
            f"| {c.expected.value} | {prev.mean_correct:.2f}/{prev.total_per_run} | "
            f"{c.mean_correct:.2f}/{c.total_per_run} | {c.mean_correct - prev.mean_correct:+.2f} |"
        )
    changes = claim_changes(sa, sb)
    lines += ["", "## Per-claim changes", ""]
    if not changes:
        lines.append("None.")
    else:
        lines += ["| Claim | Change | A correct-rate (modal) | B correct-rate (modal) |", "|---|---|---|---|"]
        for ch in changes:
            lines.append(
                f"| {ch.golden_id} | {ch.kind} | {ch.a_rate:.2f} ({ch.a_verdict}) | "
                f"{ch.b_rate:.2f} ({ch.b_verdict}) |"
            )
    return "\n".join(lines) + "\n"


# DESIGN §13.6 — JSON form of the comparison
def comparison_json(a: LoadedRun, b: LoadedRun) -> dict[str, Any]:
    rule = keep_rule(a.summary, b.summary)
    return {
        "a": str(a.run_dir),
        "b": str(b.run_dir),
        "decision": rule.decision,
        "reason": rule.reason,
        "delta": rule.delta,
        "noise": rule.noise,
        "class_losses": rule.class_losses,
        "warnings": comparability_warnings(a, b),
        "changes": [ch.__dict__ for ch in claim_changes(a.summary, b.summary)],
    }
