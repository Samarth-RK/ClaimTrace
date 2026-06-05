# §12 Phase 4 — Pipeline orchestrator. Implemented in Phase 4.
# §7.9 Pipeline State shape documented here for reference.
from app.models import LLMProvider, VerificationResult


async def run_pipeline(
    highlighted_text: str,
    source_url: str,
    provider: LLMProvider,
) -> VerificationResult:
    raise NotImplementedError("Orchestrator implemented in Phase 4 — see §12")
