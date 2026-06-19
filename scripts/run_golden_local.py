"""Local golden-set runner — in-process, no deployed URL required.

Runs the full pipeline (real LLM + Serper) over tests/golden_set/claims.json by
calling app.orchestrator.run_pipeline() directly, prints a per-claim diff (expected vs
got + the deterministic metrics + top-5 sources with domain/role/cred/rel/composite),
and appends a labelled row to tests/golden_set/results_history.json.

CHECKPOINTING — if the run hits an API quota limit mid-run, claims that failed with
llm_unavailable are NOT saved to the checkpoint.  Re-run with the SAME label after
swapping your API key and it resumes from the first un-processed claim.  The checkpoint
is deleted and results recorded ONLY when all 35 claims have been processed successfully.

Usage:
    .venv/Scripts/python.exe scripts/run_golden_local.py [LABEL] [--no-record]

    LABEL        tag stored with the recorded row (default: "local-run").
                 e.g. "groq-baseline-full", "groq-after-tier1".
    --no-record  print the report but do not append to results_history.json.
                 Checkpointing still works — useful for dry runs split across keys.

Cost note: ~35 claims x ~5-6k tokens each = ~175-210k tokens total.
Groq free tier = 100k TPD per account, so plan for 2 API keys / 2 days for a full run.
"""

import asyncio
import json
import os
import sys
from collections import defaultdict
from datetime import datetime, timezone

from dotenv import load_dotenv

# Make the project root importable when run as `python scripts/run_golden_local.py`
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

load_dotenv("C:/Claude/ClaimTrace/.env")

from app.orchestrator import run_pipeline  # noqa: E402
from app.utils.llm_provider import get_llm_provider  # noqa: E402

GOLDEN = "tests/golden_set/claims.json"
HISTORY = "tests/golden_set/results_history.json"
CHECKPOINT_DIR = "tests/golden_set"

_VERDICTS = {"VERIFIED", "FALSE", "DISPUTED", "MISLEADING_CONTEXT", "UNVERIFIABLE"}


def _checkpoint_path(label: str) -> str:
    safe = label.replace("/", "_").replace("\\", "_")
    return os.path.join(CHECKPOINT_DIR, f"checkpoint.{safe}.json")


def _load_checkpoint(label: str) -> dict:
    path = _checkpoint_path(label)
    if os.path.exists(path):
        try:
            return json.load(open(path))
        except (json.JSONDecodeError, OSError):
            return {}
    return {}


def _save_checkpoint(
    label: str, rows: list[dict], correct: int, correct_det: int, per_verdict: dict
) -> None:
    path = _checkpoint_path(label)
    data = {
        "label": label,
        "rows": rows,
        "correct": correct,
        "correct_det": correct_det,
        "per_verdict": {k: list(v) for k, v in per_verdict.items()},
    }
    json.dump(data, open(path, "w"), indent=2)


def _clear_checkpoint(label: str) -> None:
    path = _checkpoint_path(label)
    if os.path.exists(path):
        os.remove(path)


def _deterministic_verdict(claim_verdict) -> str:
    """Reconstruct what the OLD deterministic-override code would have returned."""
    if claim_verdict.error_flag:
        return "UNVERIFIABLE"
    head = claim_verdict.verdict_rule.split()[0].rstrip(":")
    return head if head in _VERDICTS else "UNVERIFIABLE"


async def _run_one(c: dict, provider) -> tuple:
    """Run one golden claim end-to-end. Returns (got, got_det, v, early, is_quota)."""
    text = c["claim_text"]
    url = c.get("source_of_truth_url", "https://example.com")
    result = await run_pipeline(text, url, provider)
    if isinstance(result, dict):
        v = None
        early = result.get("error")
        got = got_det = "UNVERIFIABLE"
    else:
        v = result.verdicts[0] if result.verdicts else None
        got = v.verdict.value if v else "UNVERIFIABLE"
        got_det = _deterministic_verdict(v) if v else "UNVERIFIABLE"
        early = None
    is_quota = early == "llm_unavailable" or (
        v is not None and v.error_flag == "llm_unavailable"
    )
    return got, got_det, v, early, is_quota


def _parse_args() -> tuple[str, bool, str | None, str, float]:
    label = "local-run"
    record = True
    filt: str | None = None
    golden = GOLDEN
    pace = 0.0  # seconds to wait between claims (free-tier per-minute token pacing)
    for arg in sys.argv[1:]:
        if arg == "--no-record":
            record = False
        elif arg.startswith("--filter="):
            filt = arg.split("=", 1)[1]
        elif arg.startswith("--golden="):
            golden = arg.split("=", 1)[1]
        elif arg.startswith("--pace="):
            pace = float(arg.split("=", 1)[1])
        elif not arg.startswith("-"):
            label = arg
    return label, record, filt, golden, pace


async def main() -> None:
    label, record, filt, golden, pace = _parse_args()
    claims = json.load(open(golden))
    if not claims:
        raise SystemExit(f"Golden set is empty — populate {golden} first.")

    # A non-default golden set (e.g. the small news iteration set) is NOT the canonical
    # 35-claim apples-to-apples run, so don't pollute results_history.json with it.
    if golden != GOLDEN:
        record = False
        print(f"\n(Using golden set {golden!r} — recording to history disabled.)")

    # ── Optional category/id filter (e.g. --filter=disputed) ──────────────────
    # When filtering to a subset, this is NOT a full 35-claim apples-to-apples
    # run, so never write it to results_history.json — just print the verdicts.
    # Checkpointing still works so a quota-split filtered run can resume.
    if filt:
        claims = [c for c in claims if filt in c["id"]]
        if not claims:
            raise SystemExit(f"No claims match --filter={filt!r}.")
        record = False
        print(
            f"\n(Filtered to {len(claims)} claim(s) matching {filt!r} — recording disabled.)"
        )

    # ── Load checkpoint (resume support) ──────────────────────────────────────
    ckpt = _load_checkpoint(label)
    done_ids: set[str] = {r["id"] for r in ckpt.get("rows", [])}
    rows: list[dict] = ckpt.get("rows", [])
    correct: int = ckpt.get("correct", 0)
    correct_det: int = ckpt.get("correct_det", 0)
    per_verdict: dict[str, list[int]] = defaultdict(
        lambda: [0, 0],
        {k: list(v) for k, v in ckpt.get("per_verdict", {}).items()},
    )

    total = len(claims)
    remaining = total - len(done_ids)

    print(f"\n=== LOCAL GOLDEN RUN  label={label!r}  claims={total} ===")
    if done_ids:
        print(
            f"    Resuming from checkpoint: {len(done_ids)}/{total} already done, "
            f"{remaining} remaining.\n"
        )
    else:
        print()

    provider = get_llm_provider()

    for c in claims:
        cid = c["id"]

        # Skip already-processed claims
        if cid in done_ids:
            print(f"[-- ] {cid}  (skipped — already in checkpoint)")
            continue

        text = c["claim_text"]
        expected = c["expected_verdict"]

        got, got_det, v, early, is_quota_failure = await _run_one(c, provider)

        # ── Wait-and-retry on a (usually per-minute) rate-limit hit ─────────────
        # Groq free tier enforces ~12k tokens/MINUTE that refills continuously; a burst
        # of large claims trips it transiently. With --pace set, wait one window and
        # retry the SAME claim once before declaring it quota-exhausted (the old code
        # mislabeled these as a depleted daily key and bailed).
        if is_quota_failure and pace > 0:
            print(f"[..] {cid}  rate-limited — waiting {pace:.0f}s and retrying once")
            await asyncio.sleep(pace)
            got, got_det, v, early, is_quota_failure = await _run_one(c, provider)

        if is_quota_failure:
            print(f"[~~] {cid}  expected={expected:<18} QUOTA EXHAUSTED ({c['type']})")
            print(f"      claim: {text}")
            print(
                "      API key/quota depleted — swap key in .env and re-run with same label to resume."
            )
            print()
            continue  # Not counted, not checkpointed

        ok = got == expected
        ok_det = got_det == expected
        correct += int(ok)
        correct_det += int(ok_det)
        per_verdict[expected][1] += 1
        per_verdict[expected][0] += int(ok)

        mark = "OK " if ok else "XX "
        flip = "  <-- differs from deterministic" if got != got_det else ""
        print(
            f"[{mark}] {cid}  expected={expected:<18} got={got:<18} "
            f"(det={got_det}) ({c['type']}){flip}"
        )
        print(f"      claim: {text}")
        if early:
            print(f"      EARLY EXIT: {early}")
        if v is not None:
            print(f"      metrics: {v.reasoning_chain.step_metrics}")
            print(f"      rule:    {v.verdict_rule}")
            print(f"      verdict step: {v.reasoning_chain.step_verdict}")
            print(f"      confidence: {v.confidence}  error_flag: {v.error_flag}")
            srcs = v.sources or []
            print(f"      sources ({len(srcs)}):")
            for s in srcs:
                unk = " UNKNOWN" if s.domain_unknown else ""
                print(
                    f"        [{s.role.value:<13}] comp={s.composite_score:>4.1f} "
                    f"cred={s.credibility_score:>4.1f} rel={s.relevance_score:>4.1f} "
                    f"rec={s.recency_score:>4.1f}  {s.domain}{unk}"
                )
        print()

        rows.append(
            {
                "id": cid,
                "expected": expected,
                "got": got,
                "got_deterministic": got_det,
                "type": c["type"],
            }
        )

        # Checkpoint after every successful claim so a crash loses nothing
        _save_checkpoint(label, rows, correct, correct_det, per_verdict)

        # Pace the next claim to stay under the free-tier per-minute token limit.
        if pace > 0:
            await asyncio.sleep(pace)

    # ── Summary ───────────────────────────────────────────────────────────────
    processed = len(rows)
    accuracy = correct / total
    accuracy_det = correct_det / total
    per_type_acc = {k: (n[0] / n[1] if n[1] else 0.0) for k, n in per_verdict.items()}

    print("=== SUMMARY ===")
    if processed < total:
        print(
            f"  ** PARTIAL RUN: {processed}/{total} claims processed "
            f"({total - processed} quota-exhausted, not counted) **"
        )
    print(f"Option 2 (current code) accuracy: {accuracy:.3f} ({correct}/{total})")
    print(
        f"Deterministic-override (old)      : {accuracy_det:.3f} ({correct_det}/{total})"
    )
    print(f"Before -> after delta            : {accuracy - accuracy_det:+.3f}")
    for k, a in sorted(per_type_acc.items()):
        n = per_verdict[k]
        print(f"  [opt2] {k:<18} {a:.3f} ({n[0]}/{n[1]})")

    history = json.load(open(HISTORY)) if os.path.exists(HISTORY) else []
    if history:
        prev = history[-1].get("accuracy")
        print(
            f"\nPrevious recorded accuracy: {prev:.3f} ({history[-1].get('label', '?')})"
        )
        print(f"Delta vs previous: {accuracy - prev:+.3f}")

    # ── Incomplete run: preserve checkpoint, don't record ─────────────────────
    if processed < total:
        quota_failed = total - processed
        print(f"\nRun INCOMPLETE — {quota_failed} claim(s) hit API quota.")
        print("  1. Swap GROQ_API_KEY in .env to a fresh key from a different account.")
        print("  2. Re-run with the SAME label to resume:")
        print(f"     .venv/Scripts/python.exe scripts/run_golden_local.py {label}")
        print(
            f"  Checkpoint preserved: {processed} claim(s) already done will be skipped."
        )
        return

    # ── Complete run: record and clear checkpoint ─────────────────────────────
    if record:
        entry = {
            "date": datetime.now(timezone.utc).isoformat(),
            "label": label,
            "mode": "local",
            "accuracy": round(accuracy, 4),
            "accuracy_deterministic": round(accuracy_det, 4),
            "per_type": {k: round(v, 4) for k, v in per_type_acc.items()},
            "total": total,
            "rows": rows,
        }
        history.append(entry)
        json.dump(history, open(HISTORY, "w"), indent=2)
        print(f"\nRecorded row label={label!r} to {HISTORY}")
        _clear_checkpoint(label)
        print("Checkpoint cleared.")
    elif filt:
        _clear_checkpoint(label)
        print(
            "\nFiltered run complete — results not recorded to history; checkpoint cleared."
        )
    else:
        print("\n--no-record: results not written. Checkpoint preserved for next run.")


if __name__ == "__main__":
    asyncio.run(main())
