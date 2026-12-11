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
    assert props["note"]["maxLength"] == 30
    assert props["count"]["minimum"] == 0 and props["count"]["maximum"] == 5
    assert props["name"]["description"] == "the name"
    assert props["items"]["maxItems"] == 3
    inner = props["items"]["items"]
    assert inner["properties"]["title"]["maxLength"] == 50  # property named "title" survives
    assert inner["properties"]["stance"]["enum"] == ["SUPPORTING", "CONTRADICTING", "NEUTRAL"]
    assert {"type": "null"} in props["maybe_inner"]["anyOf"]


def test_ut_sch_02_schema_is_byte_stable() -> None:
    first = json.dumps(to_tool_schema(Outer))
    second = json.dumps(to_tool_schema(Outer))
    assert first == second
    assert list(to_tool_schema(Outer).keys()) == sorted(to_tool_schema(Outer).keys())
