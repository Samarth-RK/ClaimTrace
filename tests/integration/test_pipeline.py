# §16.4 Integration tests — IT-01, IT-02, IT-05, IT-06, IT-08, IT-09, IT-11, IT-12
# All external calls (LLM + Serper + Brave) are mocked.
import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.models import (
    ClaimType,
    ClaimVerdict,
    IntraConflictResult,
    LLMProvider,
    ReasoningChain,
    VerificationResult,
    Verdict,
)
from app.orchestrator import run_pipeline


@pytest.fixture
def mock_provider():
    return AsyncMock(spec=LLMProvider)


def _make_unverifiable_verdict(claim_id: str, claim_text: str) -> ClaimVerdict:
    chain = ReasoningChain(
        step_extraction="x",
        step_retrieval="x",
        step_ranking="x",
        step_context="x",
        step_conflict="x",
        step_metrics="x",
        step_verdict="UNVERIFIABLE: test",
        arbiter_note=None,
    )
    return ClaimVerdict(
        claim_id=claim_id,
        claim_text=claim_text,
        verdict=Verdict.UNVERIFIABLE,
        confidence=0.0,
        verdict_rule="UNVERIFIABLE: test",
        reasoning_chain=chain,
        sources=[],
        context_gap=None,
        error_flag=None,
    )


# IT-01: 3 claims → retrieval called exactly 3 times with distinct claim ids
@pytest.mark.asyncio
async def test_it_01_retrieval_called_per_claim(mock_provider):
    text = "The unemployment rate fell to 3.7% in October 2023. Global CO2 levels reached 421 ppm. World War II ended in 1945."
    call_log = []

    async def mock_retrieve(claim, provider, serper_api_key, brave_api_key=None):
        call_log.append(claim.id)
        return []

    claims = [
        MagicMock(
            id=f"claim-{i}",
            text=f"Claim {i}",
            type=ClaimType.ECONOMIC,
            verifiable=True,
            verbatim_span=f"Claim {i}",
        )
        for i in range(3)
    ]

    with (
        patch(
            "app.orchestrator.extract_claims", new_callable=AsyncMock
        ) as mock_extract,
        patch("app.orchestrator.retrieve_evidence", side_effect=mock_retrieve),
        patch("app.orchestrator.rank_evidence", new_callable=AsyncMock) as mock_rank,
        patch(
            "app.orchestrator.analyse_context", new_callable=AsyncMock
        ) as mock_context,
        patch(
            "app.orchestrator.detect_intra_conflict",
            new_callable=AsyncMock,
            return_value=IntraConflictResult(
                claim_id="x", intra_conflict=False, severity=0.0, conflict_pairs=[]
            ),
        ),
        patch(
            "app.orchestrator.cross_reference",
            new_callable=AsyncMock,
            return_value=[],
        ),
        patch(
            "app.orchestrator.synthesise_verdict",
            new_callable=AsyncMock,
            side_effect=lambda **kw: _make_unverifiable_verdict(
                kw["claim"].id, kw["claim"].text
            ),
        ),
        patch(
            "app.orchestrator.get_config",
            return_value={"SERPER_API_KEY": "key", "BRAVE_API_KEY": None},
        ),
    ):
        mock_extract.return_value = claims
        mock_rank.return_value = []
        mock_context.return_value = None
        await run_pipeline(text, "https://example.com", mock_provider)

    assert len(call_log) == 3
    assert len(set(call_log)) == 3


# IT-02: extraction returns empty list → retrieval never called; sentinel returned
@pytest.mark.asyncio
async def test_it_02_no_claims_retrieval_not_called(mock_provider):
    text = "I think we should invest more in renewable energy."

    with (
        patch(
            "app.orchestrator.extract_claims", new_callable=AsyncMock
        ) as mock_extract,
        patch(
            "app.orchestrator.retrieve_evidence", new_callable=AsyncMock
        ) as mock_retrieve,
        patch(
            "app.orchestrator.get_config",
            return_value={"SERPER_API_KEY": "key", "BRAVE_API_KEY": None},
        ),
    ):
        mock_extract.return_value = []
        result = await run_pipeline(text, "https://example.com", mock_provider)

    mock_retrieve.assert_not_called()
    assert isinstance(result, dict)
    assert result["error"] == "no_claims"


# IT-05: ranked sources passed to context AND intra_conflict concurrently; both resolve
@pytest.mark.asyncio
async def test_it_05_context_and_conflict_run_concurrently(mock_provider):
    text = "The unemployment rate fell to 3.7% in October 2023."
    context_call_log: list[str] = []
    conflict_call_log: list[str] = []

    async def mock_context(claim, ranked_sources, provider):
        context_call_log.append(claim.id)
        return None

    async def mock_conflict(claim, ranked_sources, provider):
        conflict_call_log.append(claim.id)
        return IntraConflictResult(
            claim_id=claim.id,
            intra_conflict=False,
            severity=0.0,
            conflict_pairs=[],
        )

    claim = MagicMock(
        id="claim-1",
        text="Claim 1",
        type=ClaimType.ECONOMIC,
        verifiable=True,
        verbatim_span="Claim 1",
    )

    with (
        patch(
            "app.orchestrator.extract_claims", new_callable=AsyncMock
        ) as mock_extract,
        patch(
            "app.orchestrator.retrieve_evidence", new_callable=AsyncMock
        ) as mock_retrieve,
        patch("app.orchestrator.rank_evidence", new_callable=AsyncMock) as mock_rank,
        patch("app.orchestrator.analyse_context", side_effect=mock_context),
        patch("app.orchestrator.detect_intra_conflict", side_effect=mock_conflict),
        patch(
            "app.orchestrator.synthesise_verdict",
            new_callable=AsyncMock,
            return_value=_make_unverifiable_verdict("claim-1", "Claim 1"),
        ),
        patch(
            "app.orchestrator.get_config",
            return_value={"SERPER_API_KEY": "key", "BRAVE_API_KEY": None},
        ),
    ):
        mock_extract.return_value = [claim]
        mock_retrieve.return_value = []
        mock_rank.return_value = []
        result = await run_pipeline(text, "https://example.com", mock_provider)

    assert "claim-1" in context_call_log
    assert "claim-1" in conflict_call_log
    assert isinstance(result, VerificationResult)
    assert len(result.verdicts) == 1


# IT-06: intra_conflict severity=0.7 flows through to synthesise_verdict
@pytest.mark.asyncio
async def test_it_06_intra_conflict_severity_flows_through(mock_provider):
    text = "The unemployment rate fell to 3.7% in October 2023."
    captured: dict = {}

    async def mock_conflict_with_severity(claim, ranked_sources, provider):
        return IntraConflictResult(
            claim_id=claim.id,
            intra_conflict=True,
            severity=0.7,
            conflict_pairs=[],
        )

    async def capture_synth(**kw):
        captured["intra"] = kw["intra_conflict_result"]
        return _make_unverifiable_verdict(kw["claim"].id, kw["claim"].text)

    claim = MagicMock(
        id="claim-1",
        text="Claim 1",
        type=ClaimType.ECONOMIC,
        verifiable=True,
        verbatim_span="Claim 1",
    )

    with (
        patch(
            "app.orchestrator.extract_claims", new_callable=AsyncMock
        ) as mock_extract,
        patch(
            "app.orchestrator.retrieve_evidence", new_callable=AsyncMock
        ) as mock_retrieve,
        patch("app.orchestrator.rank_evidence", new_callable=AsyncMock) as mock_rank,
        patch(
            "app.orchestrator.analyse_context", new_callable=AsyncMock
        ) as mock_context,
        patch(
            "app.orchestrator.detect_intra_conflict",
            side_effect=mock_conflict_with_severity,
        ),
        patch(
            "app.orchestrator.synthesise_verdict",
            side_effect=capture_synth,
        ),
        patch(
            "app.orchestrator.get_config",
            return_value={"SERPER_API_KEY": "key", "BRAVE_API_KEY": None},
        ),
    ):
        mock_extract.return_value = [claim]
        mock_retrieve.return_value = []
        mock_rank.return_value = []
        mock_context.return_value = None
        await run_pipeline(text, "https://example.com", mock_provider)

    assert "intra" in captured
    assert captured["intra"].intra_conflict is True
    assert captured["intra"].severity == 0.7


# IT-08: all agents complete with mock outputs → ClaimVerdict[] populated
@pytest.mark.asyncio
async def test_it_08_full_pipeline_verdicts_populated(mock_provider):
    text = "The unemployment rate fell to 3.7% in October 2023. CO2 reached 421 ppm."
    claims = [
        MagicMock(
            id=f"claim-{i}",
            text=f"Claim {i}",
            type=ClaimType.ECONOMIC,
            verifiable=True,
            verbatim_span=f"Claim {i}",
        )
        for i in range(2)
    ]

    with (
        patch(
            "app.orchestrator.extract_claims", new_callable=AsyncMock
        ) as mock_extract,
        patch(
            "app.orchestrator.retrieve_evidence", new_callable=AsyncMock
        ) as mock_retrieve,
        patch("app.orchestrator.rank_evidence", new_callable=AsyncMock) as mock_rank,
        patch(
            "app.orchestrator.analyse_context", new_callable=AsyncMock
        ) as mock_context,
        patch(
            "app.orchestrator.detect_intra_conflict",
            new_callable=AsyncMock,
            return_value=IntraConflictResult(
                claim_id="x", intra_conflict=False, severity=0.0, conflict_pairs=[]
            ),
        ),
        patch(
            "app.orchestrator.cross_reference",
            new_callable=AsyncMock,
            return_value=[],
        ),
        patch(
            "app.orchestrator.synthesise_verdict",
            new_callable=AsyncMock,
            side_effect=lambda **kw: _make_unverifiable_verdict(
                kw["claim"].id, kw["claim"].text
            ),
        ),
        patch(
            "app.orchestrator.get_config",
            return_value={"SERPER_API_KEY": "key", "BRAVE_API_KEY": None},
        ),
    ):
        mock_extract.return_value = claims
        mock_retrieve.return_value = []
        mock_rank.return_value = []
        mock_context.return_value = None
        result = await run_pipeline(text, "https://example.com", mock_provider)

    assert isinstance(result, VerificationResult)
    assert len(result.verdicts) == 2
    for v in result.verdicts:
        assert isinstance(v, ClaimVerdict)
        assert v.verdict in list(Verdict)
        assert v.reasoning_chain is not None


# IT-09: claim 2 of 3 times out → UNVERIFIABLE(timeout); claims 1 and 3 have no error_flag
@pytest.mark.asyncio
async def test_it_09_single_claim_timeout_isolated(mock_provider, monkeypatch):
    # Pin the per-claim hard cap to the §13.2 default so this test is hermetic and
    # does NOT depend on a local .env override (e.g. PER_CLAIM_HARD_TIMEOUT_S=120,
    # which load_dotenv() pulls into the env and would mask the simulated timeout).
    monkeypatch.setenv("PER_CLAIM_HARD_TIMEOUT_S", "8")
    text = "Claim one. Claim two. Claim three."
    call_count = {"n": 0}

    async def mock_retrieve(claim, provider, serper_api_key, brave_api_key=None):
        n = call_count["n"]
        call_count["n"] += 1
        if n == 1:
            await asyncio.sleep(10)  # exceeds 8s hard cap
        return []

    claims = [
        MagicMock(
            id=f"claim-{i}",
            text=f"Claim {i}",
            type=ClaimType.ECONOMIC,
            verifiable=True,
            verbatim_span=f"Claim {i}",
        )
        for i in range(3)
    ]

    with (
        patch(
            "app.orchestrator.extract_claims", new_callable=AsyncMock
        ) as mock_extract,
        patch("app.orchestrator.retrieve_evidence", side_effect=mock_retrieve),
        patch("app.orchestrator.rank_evidence", new_callable=AsyncMock) as mock_rank,
        patch(
            "app.orchestrator.analyse_context", new_callable=AsyncMock
        ) as mock_context,
        patch(
            "app.orchestrator.detect_intra_conflict",
            new_callable=AsyncMock,
            return_value=IntraConflictResult(
                claim_id="x", intra_conflict=False, severity=0.0, conflict_pairs=[]
            ),
        ),
        patch(
            "app.orchestrator.cross_reference",
            new_callable=AsyncMock,
            return_value=[],
        ),
        patch(
            "app.orchestrator.synthesise_verdict",
            new_callable=AsyncMock,
            side_effect=lambda **kw: _make_unverifiable_verdict(
                kw["claim"].id, kw["claim"].text
            ),
        ),
        patch(
            "app.orchestrator.get_config",
            return_value={"SERPER_API_KEY": "key", "BRAVE_API_KEY": None},
        ),
    ):
        mock_extract.return_value = claims
        mock_rank.return_value = []
        mock_context.return_value = None
        result = await run_pipeline(text, "https://example.com", mock_provider)

    assert isinstance(result, VerificationResult)
    assert len(result.verdicts) == 3
    # Claim at index 1 timed out → built via build_error_verdict → error_flag="timeout"
    assert result.verdicts[1].error_flag == "timeout"
    # Claims 0 and 2 succeeded (synthesise_verdict mock → error_flag=None)
    assert result.verdicts[0].error_flag is None
    assert result.verdicts[2].error_flag is None


# IT-11: VerificationResult has all required fields
@pytest.mark.asyncio
async def test_it_11_verification_result_shape(mock_provider):
    text = "The unemployment rate fell to 3.7% in October 2023."
    claim = MagicMock(
        id="claim-1",
        text="Claim 1",
        type=ClaimType.ECONOMIC,
        verifiable=True,
        verbatim_span="Claim 1",
    )

    with (
        patch(
            "app.orchestrator.extract_claims", new_callable=AsyncMock
        ) as mock_extract,
        patch(
            "app.orchestrator.retrieve_evidence", new_callable=AsyncMock
        ) as mock_retrieve,
        patch("app.orchestrator.rank_evidence", new_callable=AsyncMock) as mock_rank,
        patch(
            "app.orchestrator.analyse_context", new_callable=AsyncMock
        ) as mock_context,
        patch(
            "app.orchestrator.detect_intra_conflict",
            new_callable=AsyncMock,
            return_value=IntraConflictResult(
                claim_id="claim-1",
                intra_conflict=False,
                severity=0.0,
                conflict_pairs=[],
            ),
        ),
        patch(
            "app.orchestrator.synthesise_verdict",
            new_callable=AsyncMock,
            return_value=_make_unverifiable_verdict("claim-1", "Claim 1"),
        ),
        patch(
            "app.orchestrator.get_config",
            return_value={"SERPER_API_KEY": "key", "BRAVE_API_KEY": None},
        ),
    ):
        mock_extract.return_value = [claim]
        mock_retrieve.return_value = []
        mock_rank.return_value = []
        mock_context.return_value = None
        result = await run_pipeline(text, "https://example.com", mock_provider)

    assert isinstance(result, VerificationResult)
    assert hasattr(result, "request_id") and result.request_id
    assert hasattr(result, "source_url") and result.source_url == "https://example.com"
    assert hasattr(result, "claims_processed") and result.claims_processed >= 1
    assert hasattr(result, "verdicts") and len(result.verdicts) >= 1
    assert hasattr(result, "inter_claim_conflicts")
    assert hasattr(result, "pipeline_duration_ms") and result.pipeline_duration_ms >= 0
    assert hasattr(result, "timestamp")


# IT-12: single-claim request → CrossReferenceAgent NOT called; inter_claim_conflicts empty
@pytest.mark.asyncio
async def test_it_12_single_claim_cross_reference_not_called(mock_provider):
    text = "The unemployment rate fell to 3.7% in October 2023."
    claim = MagicMock(
        id="claim-1",
        text="Claim 1",
        type=ClaimType.ECONOMIC,
        verifiable=True,
        verbatim_span="Claim 1",
    )

    with (
        patch(
            "app.orchestrator.extract_claims", new_callable=AsyncMock
        ) as mock_extract,
        patch(
            "app.orchestrator.retrieve_evidence", new_callable=AsyncMock
        ) as mock_retrieve,
        patch("app.orchestrator.rank_evidence", new_callable=AsyncMock) as mock_rank,
        patch(
            "app.orchestrator.analyse_context", new_callable=AsyncMock
        ) as mock_context,
        patch(
            "app.orchestrator.detect_intra_conflict",
            new_callable=AsyncMock,
            return_value=IntraConflictResult(
                claim_id="claim-1",
                intra_conflict=False,
                severity=0.0,
                conflict_pairs=[],
            ),
        ),
        patch("app.orchestrator.cross_reference", new_callable=AsyncMock) as mock_xref,
        patch(
            "app.orchestrator.synthesise_verdict",
            new_callable=AsyncMock,
            return_value=_make_unverifiable_verdict("claim-1", "Claim 1"),
        ),
        patch(
            "app.orchestrator.get_config",
            return_value={"SERPER_API_KEY": "key", "BRAVE_API_KEY": None},
        ),
    ):
        mock_extract.return_value = [claim]
        mock_retrieve.return_value = []
        mock_rank.return_value = []
        mock_context.return_value = None
        result = await run_pipeline(text, "https://example.com", mock_provider)

    mock_xref.assert_not_called()
    assert isinstance(result, VerificationResult)
    assert result.inter_claim_conflicts == []
