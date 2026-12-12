"""Verdict rules (DESIGN §12.5, §9.3) — v1: C:/Claude/ClaimTrace/app/agents/verdict_synthesizer.py
(`_apply_verdict_rules`, fast path, `_apply_verified_floor`, Option-2 calibrated confidence). Pure."""

from claimtrace_agent.models.common import Verdict, VerdictBasis
from claimtrace_agent.models.domain import AdvisoryVerdict, EvidenceMetrics

# DESIGN §12.5 — the order the advisory rule is evaluated in (after the UNVERIFIABLE gate).
VERDICT_PRIORITY = (
    Verdict.DISPUTED,
    Verdict.MISLEADING_CONTEXT,
    Verdict.FALSE,
    Verdict.VERIFIED,
    Verdict.UNVERIFIABLE,
)

_BASIS: dict[Verdict, VerdictBasis] = {
    Verdict.VERIFIED: VerdictBasis.EVIDENCE_SUPPORTS,
    Verdict.FALSE: VerdictBasis.EVIDENCE_REFUTES,
    Verdict.DISPUTED: VerdictBasis.EVIDENCE_SPLIT,
    Verdict.MISLEADING_CONTEXT: VerdictBasis.TRUE_BUT_INCOMPLETE,
    Verdict.UNVERIFIABLE: VerdictBasis.INSUFFICIENT_EVIDENCE,
}

_RULE_MAX = 400


def _clause(name: str, value: float, op: str, threshold: float, fmt: str = ".2f") -> tuple[str, bool]:
    holds = {
        ">=": value >= threshold,
        "<": value < threshold,
    }[op]
    shown = f"{value:{fmt}}"
    # §0 AUDIT-COR-L-2 — never print a value that rounds onto the wrong side of its threshold
    if fmt != "d" and value != threshold and float(shown) == threshold:
        shown = repr(round(value, 6))
    return f"{name}({shown}) {op} {threshold}", holds


# DESIGN §12.5 — v1 fast path: n < 2 or avg_credibility < 4.0.
def should_fast_path(m: EvidenceMetrics) -> bool:
    return m.source_count < 2 or m.avg_credibility < 4.0


# DESIGN §12.5 / §9.3 — advisory rule, first match wins: UNVERIFIABLE gate, DISPUTED,
# MISLEADING_CONTEXT (context_risk >= 0.6, CHANGED from == 1.0), FALSE, VERIFIED
# (context_risk < 0.3, CHANGED from == 0.0), else UNVERIFIABLE. `conditions` maps every clause.
def advisory_verdict(m: EvidenceMetrics) -> AdvisoryVerdict:
    clauses: dict[str, list[tuple[str, str, bool]]] = {}

    def add(group: str, key: str, clause: tuple[str, bool]) -> None:
        clauses.setdefault(group, []).append((key, clause[0], clause[1]))

    add("gate", "gate.source_count<2", _clause("source_count", m.source_count, "<", 2, "d"))
    add("gate", "gate.avg_credibility<4.0", _clause("avg_credibility", m.avg_credibility, "<", 4.0))
    add(
        "disputed",
        "disputed.intra>=0.5",
        _clause("intra_conflict_severity", m.intra_conflict_severity, ">=", 0.5),
    )
    add(
        "disputed",
        "disputed.cross>=0.6",
        _clause("max_cross_conflict_severity", m.max_cross_conflict_severity, ">=", 0.6),
    )
    # §0 AUDIT-AGT-F-02/F-03 — true premise, refuted implication: MISLEADING_CONTEXT is checked
    # BEFORE DISPUTED and keyed on the literal core. Never fires for a claim without an implied
    # conclusion (true_premise_signal is False), so plain inputs keep the v1 order. The literal
    # core must be essentially uncontested (< 0.2); a split core stays DISPUTED.
    add("misleading_tp", "misleading.true_premise_signal", ("true_premise_signal", m.true_premise_signal))
    add(
        "misleading_tp",
        "misleading.core_contradiction<0.2",
        _clause("core_contradiction_score", m.core_contradiction_score, "<", 0.2),
    )
    add("misleading", "misleading.context_risk>=0.6", _clause("context_risk", m.context_risk, ">=", 0.6))
    add(
        "misleading",
        "misleading.contradiction<0.6",
        _clause("contradiction_score", m.contradiction_score, "<", 0.6),
    )
    add("false", "false.contradiction>=0.6", _clause("contradiction_score", m.contradiction_score, ">=", 0.6))
    add("false", "false.support<0.2", _clause("support_score", m.support_score, "<", 0.2))
    add("false", "false.avg_credibility>=5.0", _clause("avg_credibility", m.avg_credibility, ">=", 5.0))
    add("verified", "verified.support>=0.6", _clause("support_score", m.support_score, ">=", 0.6))
    add(
        "verified",
        "verified.contradiction<0.2",
        _clause("contradiction_score", m.contradiction_score, "<", 0.2),
    )
    add(
        "verified",
        "verified.intra<0.5",
        _clause("intra_conflict_severity", m.intra_conflict_severity, "<", 0.5),
    )
    add("verified", "verified.context_risk<0.3", _clause("context_risk", m.context_risk, "<", 0.3))
    add("verified", "verified.avg_credibility>=6.0", _clause("avg_credibility", m.avg_credibility, ">=", 6.0))

    conditions = {key: ok for group in clauses.values() for key, _, ok in group}

    def fired(group: str, any_of: bool) -> bool:
        results = [ok for _, _, ok in clauses[group]]
        return any(results) if any_of else all(results)

    def text(group: str, joiner: str, only_true: bool = False) -> str:
        parts = [t for _, t, ok in clauses[group] if ok or not only_true]
        return f" {joiner} ".join(parts)

    if fired("gate", any_of=True):
        verdict, rule = Verdict.UNVERIFIABLE, "UNVERIFIABLE: " + text("gate", "OR", only_true=True)
    elif fired("misleading_tp", any_of=False):
        verdict, rule = Verdict.MISLEADING_CONTEXT, "MISLEADING_CONTEXT: " + text("misleading_tp", "AND")
    elif fired("disputed", any_of=True):
        verdict, rule = Verdict.DISPUTED, "DISPUTED: " + text("disputed", "OR", only_true=True)
    elif fired("misleading", any_of=False):
        verdict, rule = Verdict.MISLEADING_CONTEXT, "MISLEADING_CONTEXT: " + text("misleading", "AND")
    elif fired("false", any_of=False):
        verdict, rule = Verdict.FALSE, "FALSE: " + text("false", "AND")
    elif fired("verified", any_of=False):
        verdict, rule = Verdict.VERIFIED, "VERIFIED: " + text("verified", "AND")
    else:
        verdict, rule = Verdict.UNVERIFIABLE, "UNVERIFIABLE: no verdict rule threshold met"
    return AdvisoryVerdict(verdict=verdict, rule=rule[:_RULE_MAX], conditions=conditions)


# DESIGN §12.5 — VERIFIED & (n < 2 or avg < 6.0) → UNVERIFIABLE with an audit note; others pass.
def apply_verified_floor(verdict: Verdict, m: EvidenceMetrics) -> tuple[Verdict, str | None]:
    if verdict == Verdict.VERIFIED and (m.source_count < 2 or m.avg_credibility < 6.0):
        return Verdict.UNVERIFIABLE, (
            f"VERIFIED floor: source_count={m.source_count} "
            f"avg_credibility={m.avg_credibility:.2f} → UNVERIFIABLE"
        )
    return verdict, None


# DESIGN §12.5 — llm_conf * min(1, n/3) * (0.8 if any unknown domain); cap 0.75 when
# intra_conflict_severity > 0.2; clamp [0, 1]; round 2. v1: Option-2 calibration.
def calibrated_confidence(llm_conf: float, m: EvidenceMetrics) -> float:
    c = llm_conf * min(1.0, m.source_count / 3.0)
    if m.any_domain_unknown:
        c *= 0.8
    if m.intra_conflict_severity > 0.2:
        c = min(c, 0.75)
    return round(max(0.0, min(1.0, c)), 2)


# DESIGN §12.5 / §8.6.4 H2 — canonical verdict → basis mapping.
def basis_for_verdict(v: Verdict) -> VerdictBasis:
    return _BASIS[v]
