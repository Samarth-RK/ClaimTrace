"""UT-JDG-01..11 — Verdict Judge (DESIGN §8.6, hard rules H1-H4, consistency rules C1-C4)."""

from typing import Any

from wp3_agent_helpers import make_claim, make_env, make_scored, make_settings

from claimtrace_agent.agents.judge import JudgeInput, build_judge_spec, clean_reasoning, run_judge
from claimtrace_agent.deterministic.metrics import compute_metrics
from claimtrace_agent.deterministic.verdict_rules import advisory_verdict
from claimtrace_agent.models.common import Stance, Verdict, VerdictBasis
from claimtrace_agent.models.domain import (
    ContextAssessment,
    IntraConflictResult,
    JudgeDecision,
    ResearchRequest,
)
from claimtrace_agent.providers.base import ProviderError, ProviderErrorKind
from claimtrace_agent.providers.scripted import ScriptedProvider, ScriptStep, tool_call_response

REASON = "Two official sources [S1] [S2] report the same 12 percent rise."


def make_input(
    top: list[Any], *, implied: str | None = None, context: ContextAssessment | None = None
) -> JudgeInput:
    claim = make_claim(implied=implied)
    context = context or ContextAssessment(present=False)
    intra = IntraConflictResult(claim_id=claim.id, audited=True)
    metrics = compute_metrics(claim, top, context, intra, [])
    return JudgeInput(
        claim=claim,
        top=top,
        metrics=metrics,
        advisory=advisory_verdict(metrics),
        context=context,
        intra=intra,
        cross=[],
        research_round=1,
        coverage_notes="direct and counter searches run",
        prior_request=None,
        windows={s.source_id: s.snippet for s in top},
    )


SUPPORTED = [make_scored(1), make_scored(2), make_scored(3)]


def verdict(**kw: Any) -> ScriptStep:
    args: dict[str, Any] = {
        "verdict": "VERIFIED",
        "verdict_basis": "evidence_supports",
        "checkability": "checkable",
        "confidence": 0.8,
        "reasoning": REASON,
        "missing_context": None,
        "key_source_ids": ["S1", "S2"],
    }
    args.update(kw)
    return ScriptStep(response=tool_call_response("submit_verdict", args))


async def judge(
    settings_factory: Any, steps: list[ScriptStep], inp: JudgeInput | None = None, *, allow: bool = False
) -> tuple[Any, ScriptedProvider]:
    provider = ScriptedProvider(steps)
    env = make_env(make_settings(settings_factory), provider)
    return await run_judge(env, inp or make_input(SUPPORTED), allow_research=allow), provider


def error_at(provider: ScriptedProvider, i: int) -> str:
    return provider.requests[i].messages[-1].tool_results[0].content  # type: ignore[union-attr]


async def test_ut_jdg_01_happy_path_decision(settings_factory: Any) -> None:
    result, _ = await judge(settings_factory, [verdict()])
    out = result.output
    assert isinstance(out, JudgeDecision) and out.verdict == Verdict.VERIFIED
    assert out.key_source_ids == ["S1", "S2"] and result.status == "completed"


async def test_ut_jdg_02_h1_unknown_key_source_rejected(settings_factory: Any) -> None:
    result, provider = await judge(settings_factory, [verdict(key_source_ids=["S1", "S9"]), verdict()])
    assert "H1 key_source_ids not among the top sources: S9" in error_at(provider, 1)
    assert isinstance(result.output, JudgeDecision)


async def test_ut_jdg_03_h2_basis_must_match_verdict(settings_factory: Any) -> None:
    bad = verdict(verdict="FALSE", verdict_basis="evidence_supports")
    _, provider = await judge(settings_factory, [bad, verdict()])
    assert "H2 verdict_basis evidence_supports requires verdict VERIFIED, not FALSE" in error_at(provider, 1)
    _, provider = await judge(settings_factory, [verdict(verdict_basis="system_error"), verdict()])
    assert "system_error is reserved" in error_at(provider, 1)


async def test_ut_jdg_04_h3_checkability_and_basis_agree(settings_factory: Any) -> None:
    bad = verdict(checkability="future_prediction")
    _, provider = await judge(settings_factory, [bad, verdict()])
    assert "H3 checkability and basis disagree" in error_at(provider, 1)


async def test_ut_jdg_05_h4_misleading_requires_missing_context(settings_factory: Any) -> None:
    bad = verdict(verdict="MISLEADING_CONTEXT", verdict_basis="true_but_incomplete")
    good = verdict(
        verdict="MISLEADING_CONTEXT",
        verdict_basis="true_but_incomplete",
        missing_context="Context missing: exports are 3 percent of output.",
    )
    result, provider = await judge(settings_factory, [bad, good])
    assert "H4 MISLEADING_CONTEXT requires missing_context" in error_at(provider, 1)
    assert result.output.verdict == Verdict.MISLEADING_CONTEXT  # type: ignore[union-attr]


async def test_ut_jdg_06_c2_literal_core_true_steers_to_misleading(settings_factory: Any) -> None:
    top = [
        make_scored(1, role=Stance.CONTRADICTING, core=Stance.SUPPORTING),
        make_scored(2, role=Stance.SUPPORTING),
        make_scored(3, role=Stance.SUPPORTING),
    ]
    inp = make_input(top, implied="Country Z is booming")
    false = verdict(verdict="FALSE", verdict_basis="evidence_refutes", key_source_ids=["S1"])
    misleading = verdict(
        verdict="MISLEADING_CONTEXT",
        verdict_basis="true_but_incomplete",
        missing_context="Context missing: overall output fell.",
        key_source_ids=["S1", "S2"],
    )
    result, provider = await judge(settings_factory, [false, misleading], inp)
    assert "literal core is not contradicted" in error_at(provider, 1)
    assert result.output.verdict == Verdict.MISLEADING_CONTEXT  # type: ignore[union-attr]


async def test_ut_jdg_07_consistency_rules_become_warnings_on_final_turn(settings_factory: Any) -> None:
    disputed = verdict(verdict="DISPUTED", verdict_basis="evidence_split")
    result, provider = await judge(settings_factory, [disputed, disputed, disputed])
    assert "C3 DISPUTED needs key sources on both sides" in error_at(provider, 1)
    assert result.status == "forced"
    assert result.output.verdict == Verdict.DISPUTED  # type: ignore[union-attr]
    assert any(w.startswith("final turn: C3") for w in result.consistency_warnings)


async def test_ut_jdg_08_hard_rule_on_final_turn_defaults_to_none(settings_factory: Any) -> None:
    bad = verdict(key_source_ids=["S9"])
    result, _ = await judge(settings_factory, [bad, bad, bad, bad])
    assert result.output is None and result.status == "defaulted"
    assert result.failure is not None


async def test_ut_jdg_09_research_request_only_when_allowed(settings_factory: Any) -> None:
    env = make_env(make_settings(settings_factory), ScriptedProvider([]))
    inp = make_input(SUPPORTED)
    names = lambda allow: [t.name for t in build_judge_spec(env, inp, allow_research=allow).tools]  # noqa: E731
    assert names(False) == ["submit_verdict"]
    assert names(True) == ["submit_verdict", "request_more_research"]
    request = ScriptStep(
        response=tool_call_response(
            "request_more_research",
            {
                "target": "counter",
                "missing": "no source tested the claim",
                "suggested_queries": ["Country Z exports fell"],
            },
        )
    )
    result, _ = await judge(settings_factory, [request], allow=True)
    assert isinstance(result.output, ResearchRequest) and result.output.target == "counter"


async def test_ut_jdg_10_reasoning_cleaned_of_foreign_urls_and_ids(settings_factory: Any) -> None:
    text = "Per https://evil.example.net/x and [S7], plus [S1] at https://site1.example.org/a-1 it holds."
    cleaned = clean_reasoning(text, SUPPORTED)
    assert "evil.example.net" not in cleaned and "S7" not in cleaned
    assert "[S1]" in cleaned and "https://site1.example.org/a-1" in cleaned
    result, _ = await judge(settings_factory, [verdict(reasoning=text)])
    assert "S7" not in result.output.reasoning  # type: ignore[union-attr]


async def test_ut_jdg_11_provider_failure_defaults(settings_factory: Any) -> None:
    down = ScriptStep(error=ProviderError(ProviderErrorKind.UNAVAILABLE, "down"))
    result, _ = await judge(settings_factory, [down])
    assert result.output is None and result.status == "defaulted"
    assert VerdictBasis.SYSTEM_ERROR.value == "system_error"
