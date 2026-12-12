"""UT-CA-01..03 (Conflict Auditor, DESIGN §8.4) and UT-XC-01..02 (Cross-Claim Auditor, §8.5)."""

from typing import Any

from wp3_agent_helpers import hit, ledger_with, make_claim, make_env, make_scored, make_settings, scratch_for

from claimtrace_agent.agents.conflict_auditor import default_conflict, run_conflict_auditor
from claimtrace_agent.agents.cross_claim_auditor import run_cross_claim_auditor
from claimtrace_agent.models.common import ConflictLeaning, Stance
from claimtrace_agent.providers.base import ProviderError, ProviderErrorKind
from claimtrace_agent.providers.scripted import ScriptedProvider, ScriptStep, tool_call_response

TOP = [
    make_scored(1, credibility=8.5),
    make_scored(2, role=Stance.CONTRADICTING, credibility=8.0),
    make_scored(3, credibility=5.0),
]


def audit(**kw: Any) -> ScriptStep:
    args: dict[str, Any] = {
        "intra_conflict": True,
        "severity": 0.7,
        "kind": "factual",
        "conflict_pairs": [{"source_a_id": "S1", "source_b_id": "S2", "conflict_description": "12% vs 3%"}],
        "leaning": "genuinely_split",
        "adjudication_note": "Both agencies stand by their figures; see https://evil.example.net/x",
        "adjudication_source_ids": ["S1"],
    }
    args.update(kw)
    return ScriptStep(response=tool_call_response("submit_conflict_audit", args))


async def run_ca(settings_factory: Any, steps: list[ScriptStep]) -> tuple[Any, ScriptedProvider]:
    claim = make_claim()
    scratch = scratch_for(claim, ledger_with(claim, [hit(1)]), issued_by="conflict_auditor", max_searches=2)
    provider = ScriptedProvider(steps)
    env = make_env(make_settings(settings_factory), provider)
    return await run_conflict_auditor(env, claim, TOP, scratch), provider


async def test_ut_ca_01_happy_path_strips_foreign_urls(settings_factory: Any) -> None:
    result, _ = await run_ca(settings_factory, [audit()])
    out = result.output
    assert out.audited and out.intra_conflict and out.severity == 0.7
    assert out.leaning == ConflictLeaning.GENUINELY_SPLIT
    assert [(p.source_a_id, p.source_b_id) for p in out.conflict_pairs] == [("S1", "S2")]
    assert "evil.example.net" not in (out.adjudication_note or "")


async def test_ut_ca_02_ineligible_pair_rejected_then_final_turn_clears(settings_factory: Any) -> None:
    bad = audit(conflict_pairs=[{"source_a_id": "S1", "source_b_id": "S3", "conflict_description": "x"}])
    result, provider = await run_ca(settings_factory, [bad, bad, bad, bad])
    error = provider.requests[1].messages[-1].tool_results[0].content  # type: ignore[union-attr]
    assert "ids not in the eligible set" in error and "S3" in error
    assert result.status == "forced"
    assert result.output.intra_conflict is False and result.output.severity == 0.0
    assert any("without a valid pair" in w for w in result.consistency_warnings)


async def test_ut_ca_03_no_conflict_coerced_and_failure_default(settings_factory: Any) -> None:
    clean = audit(intra_conflict=False, severity=0.4, kind=None, leaning="supports")
    result, _ = await run_ca(settings_factory, [clean])
    assert result.output.severity == 0.0 and result.output.conflict_pairs == []
    assert any(w.startswith("coerced:") for w in result.consistency_warnings)

    down = ScriptStep(error=ProviderError(ProviderErrorKind.UNAVAILABLE, "down"))
    result, _ = await run_ca(settings_factory, [down])
    assert result.status == "defaulted"
    assert result.output == default_conflict(make_claim())
    # AUDIT-COR-L-4 — assert the DESIGN §18 values, not the code against itself
    assert result.output.audited is True
    assert result.output.intra_conflict is False and result.output.severity == 0.0
    assert result.output.conflict_pairs == []


ITEMS = [
    (make_claim("c1"), [make_scored(1, url="https://a.example.org/x"), make_scored(2)]),
    (
        make_claim("c2", text="Imports into Country Z fell 4 percent in 2023."),
        [
            make_scored(1, url="https://a.example.org/x", domain="a.example.org"),
            make_scored(5, credibility=6.0),
        ],
    ),
]


def cross(*pairs: tuple[str, str]) -> ScriptStep:
    payload = {
        "pairs": [
            {"source_a": a, "source_b": b, "conflict_description": "opposite", "severity": 0.8}
            for a, b in pairs
        ]
    }
    return ScriptStep(response=tool_call_response("submit_cross_conflicts", payload))


async def test_ut_xc_01_guards_drop_invalid_pairs_and_weight_severity(settings_factory: Any) -> None:
    provider = ScriptedProvider(
        [
            cross(
                ("c1:S2", "c2:S5"),
                ("c1:S2", "c2:S5"),
                ("c1:S1", "c2:S1"),
                ("c1:S1", "c1:S2"),
                ("c1:S9", "c2:S5"),
            )
        ]
    )
    env = make_env(make_settings(settings_factory), provider)
    result = await run_cross_claim_auditor(env, ITEMS)
    pairs = result.output
    assert len(pairs) == 1
    assert (pairs[0].claim_a_id, pairs[0].claim_b_id) == ("c1", "c2")
    assert pairs[0].severity == round(0.8 * (8.5 + 6.0) / 2 / 10, 2)
    joined = " | ".join(result.consistency_warnings)
    for reason in ("duplicate pair", "same page", "both sources belong to c1", "unknown id"):
        assert reason in joined


async def test_ut_xc_02_failure_returns_empty(settings_factory: Any) -> None:
    provider = ScriptedProvider([ScriptStep(error=ProviderError(ProviderErrorKind.TIMEOUT, "slow"))])
    env = make_env(make_settings(settings_factory), provider)
    result = await run_cross_claim_auditor(env, ITEMS)
    assert result.output == [] and result.status == "defaulted"
