"""Ad-hoc diagnostic: run one claim through the full pipeline and dump detail.

Usage: .venv/Scripts/python.exe scripts/diag_run.py "your sentence here"
"""
import asyncio
import sys
import time

from dotenv import load_dotenv

load_dotenv("C:/Claude/ClaimTrace/.env")

from app.orchestrator import run_pipeline
from app.utils.llm_provider import get_llm_provider


async def main() -> None:
    text = sys.argv[1] if len(sys.argv) > 1 else "The Eiffel Tower is located in Paris, France."
    url = "https://en.wikipedia.org/wiki/Eiffel_Tower"
    provider = get_llm_provider()

    print(f"\n=== INPUT ({len(text)} chars) ===\n{text}\n")
    t0 = time.monotonic()
    result = await run_pipeline(text, url, provider)
    dt = time.monotonic() - t0

    if isinstance(result, dict):
        print(f"EARLY EXIT: {result}  ({dt:.1f}s)")
        return

    print(f"=== RESULT  ({dt:.1f}s wall, pipeline {result.pipeline_duration_ms}ms) ===")
    print(f"claims_processed: {result.claims_processed}")
    print(f"inter_claim_conflicts: {len(result.inter_claim_conflicts)}")
    for v in result.verdicts:
        print(f"\n--- CLAIM: {v.claim_text!r}")
        print(f"    verdict:    {v.verdict}")
        print(f"    confidence: {v.confidence}")
        print(f"    error_flag: {getattr(v, 'error_flag', None)}")
        print(f"    support={getattr(v, 'support_score', '?')} "
              f"contradiction={getattr(v, 'contradiction_score', '?')} "
              f"avg_cred={getattr(v, 'avg_credibility', '?')}")
        srcs = getattr(v, 'sources', None) or []
        print(f"    sources ({len(srcs)}):")
        for s in srcs:
            comp = getattr(s, 'composite_score', '?')
            cred = getattr(s, 'credibility_score', '?')
            rel = getattr(s, 'relevance_score', '?')
            rec = getattr(s, 'recency_score', '?')
            role = getattr(s, 'role', '?')
            dom = getattr(s, 'domain', getattr(s, 'url', '?'))
            print(f"      [{role}] comp={comp} cred={cred} rel={rel} rec={rec}  {dom}")


asyncio.run(main())
