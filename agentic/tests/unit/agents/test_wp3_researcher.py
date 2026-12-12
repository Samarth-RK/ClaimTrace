"""UT-RES-01..07 — Researcher (DESIGN §8.2, L-18)."""

from typing import Any

from wp3_agent_helpers import (
    NOW,
    FakeSearch,
    add_query,
    hit,
    ledger_with,
    make_claim,
    make_env,
    make_settings,
    scratch_for,
)

from claimtrace_agent.agents.researcher import run_researcher
from claimtrace_agent.evidence.ledger import EvidenceLedger
from claimtrace_agent.models.common import Degradation, ErrorFlag, SearchPurpose
from claimtrace_agent.providers.base import ProviderError, ProviderErrorKind
from claimtrace_agent.providers.scripted import ScriptedProvider, ScriptStep, tool_call_response


def submit(ids: list[str], counter: bool = False) -> ScriptStep:
    args = {"selected_source_ids": ids, "counter_evidence_found": counter, "coverage_notes": "done"}
    return ScriptStep(response=tool_call_response("submit_evidence", args))


def search(query: str, purpose: str) -> ScriptStep:
    return ScriptStep(response=tool_call_response("web_search", {"query": query, "purpose": purpose}))


def seeded(claim: Any) -> EvidenceLedger:
    ledger = ledger_with(claim, [hit(1), hit(2, "news.example.com")])
    add_query(ledger, SearchPurpose.COUNTER, [hit(3, "critic.example.org")])
    return ledger


async def test_ut_res_01_happy_path_bundle_from_ledger(settings_factory: Any) -> None:
    claim = make_claim()
    scratch = scratch_for(claim, seeded(claim))
    provider = ScriptedProvider([submit(["S1", "S3"], counter=True)])
    env = make_env(make_settings(settings_factory), provider)
    result = await run_researcher(env, claim, scratch)
    assert result.status == "completed"
    assert [s.source_id for s in result.output.sources] == ["S1", "S3"]
    assert result.output.counter_evidence_found


async def test_ut_res_02_missing_counter_search_is_taught_then_done(settings_factory: Any) -> None:
    claim = make_claim()
    scratch = scratch_for(claim, ledger_with(claim, [hit(1), hit(2, "news.example.com")]))
    fake = FakeSearch(lambda q: [hit(9, "critic.example.org")])
    provider = ScriptedProvider(
        [submit(["S1", "S2"]), search("Country Z exports fell 2023", "counter"), submit(["S1", "S3"], True)]
    )
    env = make_env(make_settings(settings_factory), provider, search=fake)
    result = await run_researcher(env, claim, scratch)
    first_error = provider.requests[1].messages[-1].tool_results[0]  # type: ignore[union-attr]
    assert first_error.is_error and "missing counter-evidence search" in first_error.content
    assert fake.calls == ["Country Z exports fell 2023"]
    assert {s.source_id for s in result.output.sources} == {"S1", "S3"}


async def test_ut_res_03_context_search_required_for_cues_and_implied(settings_factory: Any) -> None:
    claim = make_claim(implied="Country Z is booming", cues=["percentage"])
    scratch = scratch_for(claim, seeded(claim))
    provider = ScriptedProvider([submit(["S1", "S2"]), submit(["S1", "S2"])])
    env = make_env(make_settings(settings_factory, researcher_max_turns=2), provider)
    result = await run_researcher(env, claim, scratch)
    error = provider.requests[1].messages[-1].tool_results[0].content  # type: ignore[union-attr]
    assert "missing context search: context cues detected (percentage)" in error
    # final turn relaxes the rule into a warning
    assert result.status in ("completed", "forced")
    assert any(w.startswith("final turn: missing context search") for w in result.consistency_warnings)


async def test_ut_res_04_unknown_and_duplicate_ids_rejected_even_on_final_turn(settings_factory: Any) -> None:
    claim = make_claim()
    scratch = scratch_for(claim, seeded(claim))
    provider = ScriptedProvider([submit(["S1", "S77"]), submit(["S1", "S1"]), submit(["S1", "S2"])])
    env = make_env(make_settings(settings_factory, researcher_max_turns=3), provider)
    result = await run_researcher(env, claim, scratch)
    assert "unknown source id(s): S77" in provider.requests[1].messages[-1].tool_results[0].content  # type: ignore[union-attr]
    assert "duplicate source id(s): S1" in provider.requests[2].messages[-1].tool_results[0].content  # type: ignore[union-attr]
    assert [s.source_id for s in result.output.sources] == ["S1", "S2"]


async def test_ut_res_05_total_failure_returns_partial_bundle(settings_factory: Any) -> None:
    claim = make_claim()
    ledger = seeded(claim)
    scratch = scratch_for(claim, ledger)
    provider = ScriptedProvider([ScriptStep(error=ProviderError(ProviderErrorKind.UNAVAILABLE, "down"))])
    env = make_env(make_settings(settings_factory, max_sources_assessed=2), provider)
    result = await run_researcher(env, claim, scratch)
    assert result.status == "defaulted"
    bundle = result.output
    assert Degradation.RESEARCH_DEFAULTED in bundle.degradations
    assert len(bundle.sources) == 2 and bundle.counter_evidence_found
    assert bundle.error_flag is None


async def test_ut_res_06_all_searches_failed_sets_source_error(settings_factory: Any) -> None:
    claim = make_claim()
    ledger = EvidenceLedger(claim.id)
    from claimtrace_agent.models.domain import QueryRecord

    ledger.register_hits(
        [],
        QueryRecord(
            query="q one",
            purpose=SearchPurpose.DIRECT,
            backend=None,
            result_count=0,
            issued_by="seed",
            round=1,
        ),
        retrieved_at=NOW,
    )
    provider = ScriptedProvider([ScriptStep(error=ProviderError(ProviderErrorKind.TIMEOUT, "slow"))])
    env = make_env(make_settings(settings_factory), provider)
    result = await run_researcher(env, claim, scratch_for(claim, ledger))
    assert result.output.sources == []
    assert result.output.error_flag == ErrorFlag.SOURCE_ERROR


async def test_ut_res_07_round_two_must_select_a_new_source(settings_factory: Any) -> None:
    claim = make_claim()
    ledger = seeded(claim)
    add_query(ledger, SearchPurpose.OFFICIAL, [hit(4, "agency.example.gov")], round_=2)
    scratch = scratch_for(claim, ledger)
    provider = ScriptedProvider([submit(["S1", "S2"]), submit(["S1", "S4"])])
    env = make_env(make_settings(settings_factory), provider)
    result = await run_researcher(env, claim, scratch, round=2)
    assert (
        "round 2: select at least one source found in this round"
        in provider.requests[1].messages[-1].tool_results[0].content
    )  # type: ignore[union-attr]
    assert result.output.research_rounds == 2
    assert [s.source_id for s in result.output.sources] == ["S1", "S4"]
