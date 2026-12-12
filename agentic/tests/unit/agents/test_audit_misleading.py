"""Audit remediation — the literal-core versus implied-conclusion path (AGENTIC F-02, F-03, F-04,
F-12, F-13). Table-driven: each row is an evidence pattern and the outcome every channel (gate,
advisory rule, judge checks) must agree on."""

from typing import Any

import pytest
from wp3_agent_helpers import make_claim, make_scored

from claimtrace_agent.agents.judge import JudgeInput, SubmitVerdictArgs, check_verdict
from claimtrace_agent.deterministic.metrics import compute_metrics, intra_conflict_gate
from claimtrace_agent.deterministic.verdict_rules import advisory_verdict
from claimtrace_agent.models.common import Stance, Verdict
from claimtrace_agent.models.domain import ContextArchetype, ContextAssessment, IntraConflictResult
from claimtrace_agent.prompts import conflict_auditor, extractor, judge
from claimtrace_agent.prompts.versions import PROMPT_VERSION

S, C, N = Stance.SUPPORTING, Stance.CONTRADICTING, Stance.NEUTRAL
IMPLIED = "Country Z's economy is booming"

# (name, implied?, [(role, core_stance)], expected advisory, gate opens?)
ROWS: list[tuple[str, bool, list[tuple[Stance, Stance]], Verdict, bool]] = [
    # literal core true, implication refuted → MISLEADING_CONTEXT, never DISPUTED, no audit
    (
        "literal-true/implication-false",
        True,
        [(S, S), (C, S), (C, S), (N, S)],
        Verdict.MISLEADING_CONTEXT,
        False,
    ),
    # literal core refuted by credible sources → FALSE
    ("literal-false", True, [(C, C), (C, C), (C, C), (N, N)], Verdict.FALSE, False),
    # credible disagreement on the literal core itself → DISPUTED, audit runs
    ("credible-disagreement-on-core", True, [(S, S), (S, S), (C, C), (C, C)], Verdict.DISPUTED, True),
    # plain claims (no implied conclusion) keep the v1 behaviour
    ("plain-supported", False, [(S, S), (S, S), (S, S), (N, N)], Verdict.VERIFIED, False),
    ("plain-refuted", False, [(C, C), (C, C), (C, C), (N, N)], Verdict.FALSE, False),
    ("plain-split", False, [(S, S), (S, S), (C, C), (C, C)], Verdict.DISPUTED, True),
]


def _top(stances: list[tuple[Stance, Stance]]) -> list[Any]:
    return [make_scored(i + 1, role=r, core=c) for i, (r, c) in enumerate(stances)]


def _inputs(implied: bool, stances: list[tuple[Stance, Stance]], intra_sev: float) -> JudgeInput:
    claim = make_claim(implied=IMPLIED if implied else None)
    top = _top(stances)
    intra = IntraConflictResult(
        claim_id=claim.id, audited=intra_sev > 0, intra_conflict=intra_sev > 0, severity=intra_sev
    )
    context = ContextAssessment(present=False)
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
        coverage_notes="",
        prior_request=None,
    )


@pytest.mark.parametrize(("name", "implied", "stances", "expected", "gate"), ROWS, ids=[r[0] for r in ROWS])
def test_audit_agt_f02_gate_and_advisory_table(
    name: str, implied: bool, stances: list[tuple[Stance, Stance]], expected: Verdict, gate: bool
) -> None:
    top = _top(stances)
    assert intra_conflict_gate(top) is gate, name
    # when the gate opens, the auditor reports the real disagreement (0.7)
    inp = _inputs(implied, stances, 0.7 if gate else 0.0)
    assert inp.advisory.verdict == expected, (name, inp.advisory.rule)


def _args(verdict: str, basis: str, keys: list[str], missing: str | None = None) -> SubmitVerdictArgs:
    return SubmitVerdictArgs(
        verdict=Verdict(verdict),
        verdict_basis=basis,  # type: ignore[arg-type]
        checkability="checkable",  # type: ignore[arg-type]
        confidence=0.7,
        reasoning="Sources [S1] and [S2] were weighed against each other here.",
        missing_context=missing,
        key_source_ids=keys,
    )


TP = [(S, S), (C, S), (C, S), (N, S)]  # true premise, refuted implication


def test_audit_agt_f02_c3_disputed_needs_disagreement_on_the_core() -> None:
    inp = _inputs(True, TP, 0.0)
    assert inp.metrics.true_premise_signal
    _, soft = check_verdict(_args("DISPUTED", "evidence_split", ["S1", "S2"]), inp)
    assert any(p.startswith("C3") and "core_stance" in p for p in soft)
    real = _inputs(True, [(S, S), (S, S), (C, C), (C, C)], 0.0)
    _, soft = check_verdict(_args("DISPUTED", "evidence_split", ["S1", "S3"]), real)
    assert not [p for p in soft if p.startswith("C3")]


def test_audit_agt_f12_c5_true_premise_is_not_disputed_or_false() -> None:
    inp = _inputs(True, TP, 0.0)
    for verdict, basis in (("DISPUTED", "evidence_split"), ("FALSE", "evidence_refutes")):
        _, soft = check_verdict(_args(verdict, basis, ["S1", "S2"]), inp)
        assert any(p.startswith("C5") for p in soft), verdict
    _, soft = check_verdict(
        _args("MISLEADING_CONTEXT", "true_but_incomplete", ["S1", "S2"], "Context missing: x"), inp
    )
    assert soft == []


def test_audit_agt_f12_c6_verified_with_grounded_material_gap() -> None:
    claim = make_claim()
    top = _top([(S, S), (S, S), (S, S)])
    gap = ContextAssessment(
        present=True,
        archetype=ContextArchetype.MISSING_DENOMINATOR,
        severity=0.7,
        missing_context="Context missing: the per-capita rate.",
        grounding_source_ids=["S2"],
        grounded=True,
    )
    intra = IntraConflictResult(claim_id=claim.id, audited=False)
    metrics = compute_metrics(claim, top, gap, intra, [])
    inp = JudgeInput(claim, top, metrics, advisory_verdict(metrics), gap, intra, [], 1, "", None)
    _, soft = check_verdict(_args("VERIFIED", "evidence_supports", ["S1", "S2"]), inp)
    assert any(p.startswith("C6") for p in soft)


def test_audit_agt_f04_f13_prompts() -> None:
    body = judge.SYSTEM_PROMPT
    # F-04 — no topic list steering to DISPUTED
    assert "(health, nutrition, economics, energy, education policy), prefer DISPUTED" not in body
    assert "is not a reason to prefer DISPUTED" in body
    # F-02 — the hard rule is about the SAME question
    assert "SAME question" in body
    # F-02 — auditor: fact versus inference is not a conflict
    assert "is not a disagreement between sources" not in conflict_auditor.SYSTEM_PROMPT  # sanity
    assert "rejects the implied_conclusion" in conflict_auditor.SYSTEM_PROMPT
    # F-03 — the extractor decomposes overstatements, without inventing narrower readings
    assert "Do not invent a narrower true reading" in extractor.SYSTEM_PROMPT
    assert PROMPT_VERSION != "p2.0.0"


def test_audit_agt_f13_advisory_comes_after_the_evidence() -> None:
    inp = _inputs(True, TP, 0.0)
    from claimtrace_agent.agents.env import AgentEnv  # noqa: F401  (type only)
    from claimtrace_agent.agents.judge import render_judge_task

    class _Env:
        class settings:
            judge_window_chars = 1200

    task = render_judge_task(_Env(), inp, allow_research=False)  # type: ignore[arg-type]
    assert task.index("Top sources") < task.index("Rule-based check")


def test_audit_agt_f17_f18_prompt_consistency() -> None:
    from claimtrace_agent.prompts import analyst, researcher

    # F-17 — reversed causal forms are implied-conclusion signals
    for signal in ('"since"', '"means that"', "X cannot ... because Y"):
        assert signal in extractor.SYSTEM_PROMPT, signal
    # F-18 — severity examples sit on the anchors; the seed counter query counts only with results
    assert "severity 0.7" not in analyst.SYSTEM_PROMPT
    assert "counts only if it returned results" in researcher.SYSTEM_PROMPT
    assert "temporal" in conflict_auditor.SYSTEM_PROMPT.split("Do NOT flag")[-1][:900]
