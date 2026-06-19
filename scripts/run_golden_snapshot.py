"""Replay golden-set verdicts against the FROZEN evidence snapshot.

Loads each claim's cached ranked sources (built by build_evidence_snapshot.py) and
re-runs ONLY the downstream verdict logic — context analysis, intra-conflict, verdict
synthesis — against that fixed evidence.  Retrieval + ranking are NOT run (no Serper,
no page fetch, no ranking LLM), so the dominant run-to-run noise is removed and the
ONLY variable is the verdict-stage code/prompt under test.  This is the controlled A/B
harness for P1/P2/calibration experiments.

USAGE:
    .venv/Scripts/python.exe scripts/run_golden_snapshot.py [LABEL] [--golden=PATH] [--filter=X] [--no-record]

Compare a LABEL's per-type result against the live `v2-clean-baseline` (52%) the same
way as run_golden_local — but here a delta is attributable to the code change, not
retrieval luck.  Records to tests/golden_set/snapshot_history.json (separate from the
live results_history.json; snapshot numbers are not directly comparable to live runs).

QUOTA: replay still calls the context/intra/verdict LLMs (far fewer calls than a live
run, no Serper).  Same checkpoint/rotation flow: re-run the SAME label after a key swap
to resume.
"""

import asyncio
import json
import os
import sys
from collections import defaultdict
from datetime import datetime, timezone

from dotenv import load_dotenv

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
load_dotenv("C:/Claude/ClaimTrace/.env")

from app.agents.context_analysis import analyse_context  # noqa: E402
from app.agents.intra_claim_conflict import detect_intra_conflict  # noqa: E402
from app.agents.verdict_synthesizer import synthesise_verdict  # noqa: E402
from app.models import Claim, RankedSource  # noqa: E402
from app.utils.llm_provider import get_llm_provider  # noqa: E402

GOLDEN = "tests/golden_set/claims.json"
SNAP_DIR = "tests/golden_set/snapshots"
HISTORY = "tests/golden_set/snapshot_history.json"
CHECKPOINT_DIR = "tests/golden_set"
_VERDICTS = {"VERIFIED", "FALSE", "DISPUTED", "MISLEADING_CONTEXT", "UNVERIFIABLE"}


def _parse_args() -> tuple[str, bool, str | None, str]:
    label, record, filt, golden = "snapshot-run", True, None, GOLDEN
    for arg in sys.argv[1:]:
        if arg == "--no-record":
            record = False
        elif arg.startswith("--filter="):
            filt = arg.split("=", 1)[1]
        elif arg.startswith("--golden="):
            golden = arg.split("=", 1)[1]
        elif not arg.startswith("-"):
            label = arg
    return label, record, filt, golden


def _ckpt_path(label: str) -> str:
    safe = label.replace("/", "_").replace("\\", "_")
    return os.path.join(CHECKPOINT_DIR, f"snap_checkpoint.{safe}.json")


def _deterministic_verdict(cv) -> str:
    if cv.error_flag:
        return "UNVERIFIABLE"
    head = cv.verdict_rule.split()[0].rstrip(":")
    return head if head in _VERDICTS else "UNVERIFIABLE"


async def _replay_claim(snapshot: dict, provider) -> object | None:
    """Re-run context + intra + verdict on the frozen ranked sources.

    Returns the first claim's ClaimVerdict (mirrors run_golden_local using verdicts[0]),
    or None if the snapshot has no claim_results.
    """
    first_verdict = None
    for cr in snapshot["claim_results"]:
        claim = Claim.model_validate(cr["claim"])
        ranked = [RankedSource.model_validate(s) for s in cr["ranked_sources"]]
        context_gap, intra = await asyncio.gather(
            analyse_context(claim=claim, ranked_sources=ranked, provider=provider),
            detect_intra_conflict(claim=claim, ranked_sources=ranked, provider=provider),
        )
        verdict = await synthesise_verdict(
            claim=claim,
            ranked_sources=ranked,
            context_gap=context_gap,
            intra_conflict_result=intra,
            cross_conflicts=[],  # single-claim golden entries → no cross-reference
            provider=provider,
        )
        if first_verdict is None:
            first_verdict = verdict
    return first_verdict


async def main() -> None:
    label, record, filt, golden = _parse_args()
    claims = json.load(open(golden))
    if filt:
        claims = [c for c in claims if filt in c["id"]]
        record = False
        print(f"\n(Filtered to {len(claims)} claim(s) matching {filt!r} — not recorded.)")

    ckpt = json.load(open(_ckpt_path(label))) if os.path.exists(_ckpt_path(label)) else {}
    rows: list[dict] = ckpt.get("rows", [])
    correct: int = ckpt.get("correct", 0)
    per_verdict: dict[str, list[int]] = defaultdict(
        lambda: [0, 0], {k: list(v) for k, v in ckpt.get("per_verdict", {}).items()}
    )
    done_ids = {r["id"] for r in rows}

    provider = get_llm_provider()
    total = len(claims)
    print(f"\n=== SNAPSHOT REPLAY  label={label!r}  claims={total} ===")
    if done_ids:
        print(f"    Resuming: {len(done_ids)}/{total} already done.\n")

    for c in claims:
        cid = c["id"]
        if cid in done_ids:
            continue
        path = os.path.join(SNAP_DIR, f"{cid}.json")
        if not os.path.exists(path):
            print(f"[??] {cid}  NO SNAPSHOT — run build_evidence_snapshot.py first")
            continue

        snapshot = json.load(open(path))
        expected = c["expected_verdict"]
        try:
            cv = await _replay_claim(snapshot, provider)
        except Exception as exc:  # noqa: BLE001
            print(f"[~~] {cid}  replay error {type(exc).__name__}: {exc}")
            continue

        got = cv.verdict.value if cv else "UNVERIFIABLE"
        got_det = _deterministic_verdict(cv) if cv else "UNVERIFIABLE"

        if cv is not None and cv.error_flag == "llm_unavailable":
            print(f"[~~] {cid}  QUOTA EXHAUSTED — swap key, re-run same label to resume")
            break  # stop; checkpoint preserves progress

        ok = got == expected
        correct += int(ok)
        per_verdict[expected][1] += 1
        per_verdict[expected][0] += int(ok)
        flip = "  <-- differs from det" if got != got_det else ""
        print(f"[{'OK ' if ok else 'XX '}] {cid}  expected={expected:<18} got={got:<18} (det={got_det}){flip}")
        rows.append({"id": cid, "expected": expected, "got": got, "got_deterministic": got_det, "type": c["type"]})
        json.dump(
            {"rows": rows, "correct": correct, "per_verdict": {k: list(v) for k, v in per_verdict.items()}},
            open(_ckpt_path(label), "w"), indent=2,
        )

    processed = len(rows)
    print("\n=== SUMMARY (frozen evidence) ===")
    if processed < total:
        print(f"  ** PARTIAL: {processed}/{total} processed **")
    print(f"  accuracy: {correct}/{total} ({correct / total:.3f})" if total else "  no claims")
    for k in sorted(per_verdict):
        n = per_verdict[k]
        print(f"    {k:<18} {n[0]}/{n[1]}")

    if processed < total:
        print(f"\n  INCOMPLETE — swap GROQ_API_KEY, re-run: run_golden_snapshot.py {label}")
        return

    if record:
        entry = {
            "date": datetime.now(timezone.utc).isoformat(),
            "label": label,
            "mode": "snapshot",
            "accuracy": round(correct / total, 4),
            "per_type": {k: round(v[0] / v[1], 4) if v[1] else 0.0 for k, v in per_verdict.items()},
            "total": total,
            "rows": rows,
        }
        history = json.load(open(HISTORY)) if os.path.exists(HISTORY) else []
        history.append(entry)
        json.dump(history, open(HISTORY, "w"), indent=2)
        print(f"\n  Recorded label={label!r} to {HISTORY}")
    if os.path.exists(_ckpt_path(label)):
        os.remove(_ckpt_path(label))


if __name__ == "__main__":
    asyncio.run(main())
