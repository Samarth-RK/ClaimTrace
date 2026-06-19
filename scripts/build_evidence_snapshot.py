"""Build a frozen evidence snapshot for the golden set.

Runs the EXPENSIVE + NONDETERMINISTIC front half of the pipeline once per golden
claim — extraction -> retrieval (Serper + page fetch) -> ranking (LLM roles) — and
caches the resulting ranked sources to disk.  Verdict-logic experiments then replay
against this FIXED evidence (`run_golden_snapshot.py`), so retrieval/ranking noise
(the source-mix + role flips that make a single live run swing ±8-12pp) is removed
and Serper is not called at all.

WHY: a live golden run is nondeterministic — the same claim retrieves a different
source mix each time, flipping `contradiction_score` across verdict thresholds (proven:
misleading-04 went FALSE->MISLEADING->FALSE across three runs).  Freezing the evidence
turns prompt/verdict experiments into a controlled A/B.

USAGE:
    .venv/Scripts/python.exe scripts/build_evidence_snapshot.py [--golden=PATH] [--force]

    --golden=PATH  golden set to snapshot (default: tests/golden_set/claims.json)
    --force        rebuild snapshots that already exist (default: skip existing)

QUOTA / ROTATION: one claim is saved only when it gets real ranked sources.  Claims
that hit an empty result (quota/retrieval failure) are NOT saved — swap the Groq key
in .env and re-run; existing snapshots are skipped so it resumes where it stopped.
Snapshots are written to tests/golden_set/snapshots/<claim_id>.json.
"""

import asyncio
import json
import os
import sys

from dotenv import load_dotenv

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
load_dotenv("C:/Claude/ClaimTrace/.env")

from app.agents.claim_extraction import extract_claims  # noqa: E402
from app.agents.evidence_ranking import rank_evidence  # noqa: E402
from app.agents.evidence_retrieval import retrieve_evidence  # noqa: E402
from app.config import get_config  # noqa: E402
from app.utils.llm_provider import get_llm_provider  # noqa: E402

GOLDEN = "tests/golden_set/claims.json"
SNAP_DIR = "tests/golden_set/snapshots"


def _parse_args() -> tuple[str, bool]:
    golden = GOLDEN
    force = False
    for arg in sys.argv[1:]:
        if arg == "--force":
            force = True
        elif arg.startswith("--golden="):
            golden = arg.split("=", 1)[1]
    return golden, force


def _snap_path(claim_id: str) -> str:
    return os.path.join(SNAP_DIR, f"{claim_id}.json")


async def main() -> None:
    golden, force = _parse_args()
    os.makedirs(SNAP_DIR, exist_ok=True)
    claims = json.load(open(golden))
    config = get_config()
    provider = get_llm_provider()

    built = 0
    skipped = 0
    failed = 0
    print(f"\n=== BUILD EVIDENCE SNAPSHOT  golden={golden}  claims={len(claims)} ===\n")

    for c in claims:
        cid = c["id"]
        path = _snap_path(cid)
        if os.path.exists(path) and not force:
            print(f"[--] {cid}  (snapshot exists — skipped)")
            skipped += 1
            continue

        text = c["claim_text"]
        try:
            extraction = await extract_claims(highlighted_text=text, provider=provider)
            if isinstance(extraction, str):  # "language_not_supported"/"llm_unavailable"
                print(f"[~~] {cid}  extraction returned {extraction!r} — NOT saved")
                failed += 1
                continue
            extracted = extraction
            if not extracted:
                print(f"[~~] {cid}  extraction returned 0 claims — NOT saved")
                failed += 1
                continue

            claim_results = []
            empty = False
            for claim in extracted:
                raw = await retrieve_evidence(
                    claim=claim,
                    provider=provider,
                    serper_api_key=config["SERPER_API_KEY"],
                    brave_api_key=config.get("BRAVE_API_KEY"),
                )
                ranked = await rank_evidence(
                    claim=claim, sources=raw, provider=provider
                )
                if not ranked:
                    empty = True
                claim_results.append(
                    {
                        "claim": claim.model_dump(mode="json"),
                        "ranked_sources": [r.model_dump(mode="json") for r in ranked],
                    }
                )

            # Empty ranked sources almost always means quota/retrieval failure, not a
            # genuine no-evidence claim — don't cache it so a key-rotated re-run retries.
            if empty:
                print(f"[~~] {cid}  empty ranked sources (quota/retrieval?) — NOT saved")
                failed += 1
                continue

            snapshot = {
                "id": cid,
                "expected_verdict": c["expected_verdict"],
                "type": c["type"],
                "claim_results": claim_results,
            }
            json.dump(snapshot, open(path, "w"), indent=2)
            n_src = sum(len(cr["ranked_sources"]) for cr in claim_results)
            print(f"[OK] {cid}  saved ({len(claim_results)} claim(s), {n_src} sources)")
            built += 1

        except Exception as exc:  # noqa: BLE001 — never lose progress on one bad claim
            print(f"[~~] {cid}  ERROR {type(exc).__name__}: {exc} — NOT saved")
            failed += 1

    total = len(claims)
    print("\n=== SUMMARY ===")
    print(f"  built this run: {built}   skipped (existing): {skipped}   failed: {failed}")
    have = sum(1 for c in claims if os.path.exists(_snap_path(c["id"])))
    print(f"  snapshots present: {have}/{total}")
    if have < total:
        print(
            "\n  INCOMPLETE — swap GROQ_API_KEY in .env to a fresh key and re-run; "
            "existing snapshots are skipped so it resumes."
        )
    else:
        print("\n  COMPLETE — all claims snapshotted. Run experiments with "
              "run_golden_snapshot.py (no Serper, frozen evidence).")


if __name__ == "__main__":
    asyncio.run(main())
