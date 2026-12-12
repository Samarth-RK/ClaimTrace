"""UT-ANA-01..07 — Evidence Analyst (DESIGN §8.3, two-stance MISLEADING design §9)."""

from typing import Any

from wp3_agent_helpers import make_claim, make_env, make_settings, make_source

from claimtrace_agent.agents.analyst import default_assessment, run_analyst
from claimtrace_agent.models.common import ContextArchetype, Stance
from claimtrace_agent.providers.base import ProviderError, ProviderErrorKind
from claimtrace_agent.providers.scripted import ScriptedProvider, ScriptStep, tool_call_response

QUOTE = "Country Z exports rose 12 percent in 2023"
SOURCES = [make_source(1), make_source(2, domain="news.example.com")]
NO_GAP: dict[str, Any] = {
    "present": False,
    "archetype": None,
    "severity": 0.0,
    "missing_context": None,
    "grounding_source_ids": [],
}


def assess(
    sid: str, stance: str = "SUPPORTING", core: str | None = None, quote: str = QUOTE
) -> dict[str, Any]:
    return {
        "source_id": sid,
        "relevance_score": 8,
        "stance": stance,
        "core_stance": core or stance,
        "evidence_quote": quote,
        "rationale": "states the figure",
    }


def submit(items: list[dict[str, Any]], context: dict[str, Any] | None = None) -> ScriptStep:
    payload = {"assessments": items, "context": context or NO_GAP}
    return ScriptStep(response=tool_call_response("submit_assessment", payload))


async def run(
    settings_factory: Any, steps: list[ScriptStep], claim: Any = None
) -> tuple[Any, ScriptedProvider]:
    provider = ScriptedProvider(steps)
    env = make_env(make_settings(settings_factory), provider)
    result = await run_analyst(env, claim or make_claim(), SOURCES)
    return result, provider


def last_error(provider: ScriptedProvider, i: int) -> str:
    return provider.requests[i].messages[-1].tool_results[0].content  # type: ignore[union-attr]


async def test_ut_ana_01_happy_path(settings_factory: Any) -> None:
    result, _ = await run(settings_factory, [submit([assess("S1"), assess("S2", "NEUTRAL", quote="")])])
    out = result.output
    assert result.status == "completed"
    assert [a.stance for a in out.assessments] == [Stance.SUPPORTING, Stance.NEUTRAL]
    assert out.context.present is False


async def test_ut_ana_02_two_stances_for_implied_conclusion(settings_factory: Any) -> None:
    claim = make_claim(implied="Country Z's economy is booming")
    gap = {
        "present": True,
        "archetype": "unsupported_implication",
        "severity": 0.8,
        "missing_context": "exports are a small share of output",
        "grounding_source_ids": ["S2"],
    }
    items = [assess("S1"), assess("S2", "SUPPORTING", core="CONTRADICTING")]
    result, _ = await run(settings_factory, [submit(items, gap)], claim)
    a2 = result.output.assessments[1]
    assert (a2.stance, a2.core_stance) == (Stance.SUPPORTING, Stance.CONTRADICTING)
    ctx = result.output.context
    assert ctx.present and ctx.archetype == ContextArchetype.UNSUPPORTED_IMPLICATION
    assert ctx.missing_context.startswith("Context missing:")  # type: ignore[union-attr]
    assert ctx.grounding_source_ids == ["S2"] and ctx.grounded is False


async def test_ut_ana_03_core_stance_coerced_without_implied(settings_factory: Any) -> None:
    items = [assess("S1", "SUPPORTING", core="CONTRADICTING"), assess("S2")]
    result, _ = await run(settings_factory, [submit(items)])
    assert result.output.assessments[0].core_stance == Stance.SUPPORTING
    assert any(w.startswith("coerced:") for w in result.consistency_warnings)


async def test_ut_ana_04_non_verbatim_quote_rejected_then_corrected(settings_factory: Any) -> None:
    bad = [assess("S1", quote="Country Z exports doubled"), assess("S2")]
    result, provider = await run(settings_factory, [submit(bad), submit([assess("S1"), assess("S2")])])
    assert "S1: evidence_quote not found verbatim in the source" in last_error(provider, 1)
    assert result.output.assessments[0].evidence_quote == QUOTE


async def test_ut_ana_05_final_turn_neutralises_bad_quote_and_fills_missing(settings_factory: Any) -> None:
    bad = submit([assess("S1", quote="invented words here")])
    result, _ = await run(settings_factory, [bad, bad, bad])
    out = result.output
    assert result.status == "forced"
    assert [a.stance for a in out.assessments] == [Stance.NEUTRAL, Stance.NEUTRAL]
    assert out.assessments[0].evidence_quote == ""
    assert "quote not found → NEUTRAL for S1" in result.consistency_warnings
    assert any("missing assessments for: S2" in w for w in result.consistency_warnings)


async def test_ut_ana_06_incomplete_or_ungrounded_context_is_rejected(settings_factory: Any) -> None:
    gap = {
        "present": True,
        "archetype": None,
        "severity": 0.5,
        "missing_context": "base rate",
        "grounding_source_ids": ["S9"],
    }
    items = [assess("S1"), assess("S2")]
    result, provider = await run(settings_factory, [submit(items, gap), submit(items)])
    error = last_error(provider, 1)
    assert "archetype is required when present=true" in error
    assert "grounding_source_ids not in the input: S9" in error
    assert result.output.context.present is False


async def test_ut_ana_07_total_failure_default(settings_factory: Any) -> None:
    down = ScriptStep(error=ProviderError(ProviderErrorKind.UNAVAILABLE, "down"))
    result, _ = await run(settings_factory, [down])
    assert result.status == "defaulted"
    assert result.output == default_assessment(make_claim(), SOURCES)
    assert all(a.stance == Stance.NEUTRAL and a.relevance_score == 0 for a in result.output.assessments)
