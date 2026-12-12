"""UT-SCH-01..02 (DESIGN §18.1): to_tool_schema."""

import json
from typing import Any, Literal

from pydantic import BaseModel, Field

from claimtrace_agent.models.common import Stance
from claimtrace_agent.runtime.schema import to_tool_schema


class Inner(BaseModel):
    title: str = Field(max_length=50, description="A property literally named title")
    stance: Stance


class Outer(BaseModel):
    """Outer docstring."""

    name: str = Field(description="the name")
    count: int = Field(default=0, ge=0, le=5)
    note: str | None = Field(default=None, max_length=30)
    mode: Literal["a", "b"] = "a"
    items: list[Inner] = Field(default=[], max_length=3)
    maybe_inner: Inner | None = None


def _walk(node: Any) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    if isinstance(node, dict):
        found.append(node)
        for key, value in node.items():
            if key == "properties":
                for sub in value.values():
                    found += _walk(sub)
            else:
                found += _walk(value)
    elif isinstance(node, list):
        for item in node:
            found += _walk(item)
    return found


def test_ut_sch_01_strict_schema_shape() -> None:
    schema = to_tool_schema(Outer)
    text = json.dumps(schema)
    assert "$ref" not in text and "$defs" not in text
    for node in _walk(schema):
        assert "title" not in node or not isinstance(node["title"], str), node
        if node.get("type") == "object":
            assert node["additionalProperties"] is False
            assert sorted(node["required"]) == sorted(node["properties"].keys())
    props = schema["properties"]
    assert set(schema["required"]) == {"name", "count", "note", "mode", "items", "maybe_inner"}
    assert props["note"]["type"] == ["string", "null"]
    # AUDIT-AGT-F-01 — constraints strict mode does not support move into the description
    assert "maxLength" not in props["note"] and "at most 30 characters" in props["note"]["description"]
    assert "minimum" not in props["count"] and "maximum" not in props["count"]
    assert "between 0 and 5" in props["count"]["description"]
    assert props["name"]["description"] == "the name"
    assert "maxItems" not in props["items"] and "at most 3 items" in props["items"]["description"]
    inner = props["items"]["items"]
    title = inner["properties"]["title"]  # property named "title" survives
    assert title["description"].startswith("A property literally named title")
    assert "at most 50 characters" in title["description"]
    assert inner["properties"]["stance"]["enum"] == ["SUPPORTING", "CONTRADICTING", "NEUTRAL"]
    assert {"type": "null"} in props["maybe_inner"]["anyOf"]


def test_ut_sch_02_schema_is_byte_stable() -> None:
    first = json.dumps(to_tool_schema(Outer))
    second = json.dumps(to_tool_schema(Outer))
    assert first == second
    assert list(to_tool_schema(Outer).keys()) == sorted(to_tool_schema(Outer).keys())


# ---- AUDIT-AGT-F-01: every real tool schema uses only strict-mode keywords ----

# Keywords Anthropic strict tool use accepts (structured-outputs "JSON Schema limitations").
STRICT_ALLOWED = frozenset(
    {
        "type",
        "properties",
        "required",
        "additionalProperties",
        "items",
        "enum",
        "const",
        "anyOf",
        "allOf",
        "description",
        "format",
        "minItems",
    }
)


def _all_tool_models() -> list[type[BaseModel]]:
    from claimtrace_agent.agents.analyst import SubmitAssessmentArgs
    from claimtrace_agent.agents.conflict_auditor import SubmitConflictAuditArgs
    from claimtrace_agent.agents.cross_claim_auditor import SubmitCrossConflictsArgs
    from claimtrace_agent.agents.extractor import SubmitClaimsArgs
    from claimtrace_agent.agents.judge import RequestMoreResearchArgs, SubmitVerdictArgs
    from claimtrace_agent.agents.researcher import SubmitEvidenceArgs
    from claimtrace_agent.tools.credibility import CredibilityArgs
    from claimtrace_agent.tools.research import FetchPageArgs, WebSearchArgs

    return [
        SubmitAssessmentArgs,
        SubmitConflictAuditArgs,
        SubmitCrossConflictsArgs,
        SubmitClaimsArgs,
        RequestMoreResearchArgs,
        SubmitVerdictArgs,
        SubmitEvidenceArgs,
        CredibilityArgs,
        FetchPageArgs,
        WebSearchArgs,
    ]


def _schema_nodes(node: Any) -> list[dict[str, Any]]:
    # like _walk, but the keys of `properties` are property names, not keywords
    found: list[dict[str, Any]] = []
    if isinstance(node, dict):
        found.append(node)
        for key, value in node.items():
            if key == "properties":
                for sub in value.values():
                    found += _schema_nodes(sub)
            elif key in ("items", "anyOf", "allOf"):
                found += _schema_nodes(value)
    elif isinstance(node, list):
        for item in node:
            found += _schema_nodes(item)
    return found


def test_audit_agt_f01_every_tool_schema_is_strict_compatible() -> None:
    models = _all_tool_models()
    assert len(models) == 10
    for model in models:
        for node in _schema_nodes(to_tool_schema(model)):
            bad = set(node) - STRICT_ALLOWED
            assert not bad, f"{model.__name__}: unsupported strict keywords {sorted(bad)} in {node}"
            if "minItems" in node:
                assert node["minItems"] in (0, 1), f"{model.__name__}: minItems {node['minItems']}"


def test_audit_agt_f01_pydantic_still_enforces_moved_constraints() -> None:
    import pytest
    from pydantic import ValidationError

    from claimtrace_agent.agents.judge import SubmitVerdictArgs

    schema = to_tool_schema(SubmitVerdictArgs)
    assert "between 0 and 1" in schema["properties"]["confidence"]["description"]
    with pytest.raises(ValidationError):
        SubmitVerdictArgs.model_validate(
            {
                "verdict": "VERIFIED",
                "verdict_basis": "evidence_supports",
                "checkability": "checkable",
                "confidence": 1.5,
                "reasoning": "x" * 30,
                "missing_context": None,
                "key_source_ids": [],
            }
        )


def test_audit_agt_f16_terminal_tool_properties_are_described() -> None:
    # AUDIT-AGT-F-16 — the model re-reads tool-level descriptions at call time
    from claimtrace_agent.agents.analyst import ContextArgs, SourceAssessmentArgs, SubmitAssessmentArgs
    from claimtrace_agent.agents.conflict_auditor import ConflictPairArgs, SubmitConflictAuditArgs
    from claimtrace_agent.agents.cross_claim_auditor import CrossPairArgs, SubmitCrossConflictsArgs
    from claimtrace_agent.agents.judge import RequestMoreResearchArgs, SubmitVerdictArgs

    missing = [
        f"{model.__name__}.{name}"
        for model in (
            SubmitAssessmentArgs,
            SourceAssessmentArgs,
            ContextArgs,
            SubmitConflictAuditArgs,
            ConflictPairArgs,
            SubmitCrossConflictsArgs,
            CrossPairArgs,
            SubmitVerdictArgs,
            RequestMoreResearchArgs,
        )
        for name, info in model.model_fields.items()
        if not (info.description or "").strip()
    ]
    assert not missing, missing
