"""Pydantic model → strict JSON Schema for tools (DESIGN §6.2)."""

import json
from typing import Any

from pydantic import BaseModel

# Keywords removed from every schema node. `title` per §6.2; `default` because strict tool
# schemas require every property anyway (a default is meaningless to the model).
_DROP_KEYS = frozenset({"title", "default"})


def _resolve(node: Any, defs: dict[str, Any]) -> Any:
    # DESIGN §6.2 — inline $refs, strictify objects, Optional → null union
    if isinstance(node, list):
        return [_resolve(item, defs) for item in node]
    if not isinstance(node, dict):
        return node

    if "$ref" in node:
        name = str(node["$ref"]).rsplit("/", 1)[-1]
        merged = dict(defs[name])
        merged.update({k: v for k, v in node.items() if k != "$ref"})
        return _resolve(merged, defs)
    all_of = node.get("allOf")
    if isinstance(all_of, list) and len(all_of) == 1:
        merged = dict(all_of[0])
        merged.update({k: v for k, v in node.items() if k != "allOf"})
        return _resolve(merged, defs)

    out: dict[str, Any] = {}
    for key, value in node.items():
        if key in _DROP_KEYS or key == "$defs":
            continue
        if key == "properties" and isinstance(value, dict):
            out[key] = {name: _resolve(sub, defs) for name, sub in value.items()}
        else:
            out[key] = _resolve(value, defs)

    any_of = out.get("anyOf")
    if isinstance(any_of, list) and len(any_of) == 2 and {"type": "null"} in any_of:
        other = next(branch for branch in any_of if branch != {"type": "null"})
        if (
            isinstance(other, dict)
            and isinstance(other.get("type"), str)
            and other["type"]
            not in (
                "object",
                "array",
            )
        ):
            rest = {k: v for k, v in out.items() if k != "anyOf"}
            collapsed = {**other, **rest, "type": [other["type"], "null"]}
            if "enum" in collapsed and None not in collapsed["enum"]:
                collapsed["enum"] = [*collapsed["enum"], None]
            out = collapsed

    if out.get("type") == "object" or "properties" in out:
        props = out.get("properties", {})
        out["additionalProperties"] = False
        out["required"] = list(props.keys())
    return out


# DESIGN §6.2
def to_tool_schema(model: type[BaseModel]) -> dict[str, Any]:
    """pydantic model_json_schema() → inline all $defs (no $ref), set additionalProperties=false
    on every object, list every property in `required` (Optional fields become ["T","null"]
    unions), drop `title`, keep `description`, enum, minimum/maximum, minItems/maxItems,
    maxLength. Deterministic output (sorted keys) so prompts are cacheable."""
    raw = model.model_json_schema()
    defs: dict[str, Any] = raw.get("$defs", {})
    resolved = _resolve(raw, defs)
    result: dict[str, Any] = json.loads(json.dumps(resolved, sort_keys=True))
    return result
