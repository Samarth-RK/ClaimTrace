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


def _num(value: Any) -> str:
    return f"{value:g}" if isinstance(value, float) else str(value)


# §0 AUDIT-AGT-F-01 — keywords Anthropic strict tool use does not support. They are removed from
# the schema and restated in the node's description; pydantic validation (DESIGN §6.2) stays the
# authoritative check and returns actionable `loc: msg` errors.
_MOVED_KEYS = frozenset(
    {
        "minimum",
        "maximum",
        "exclusiveMinimum",
        "exclusiveMaximum",
        "multipleOf",
        "minLength",
        "maxLength",
        "pattern",
        "maxItems",
        "uniqueItems",
        "minProperties",
        "maxProperties",
    }
)


def _constraint_text(node: dict[str, Any]) -> list[str]:
    parts: list[str] = []
    lo, hi = node.get("minimum"), node.get("maximum")
    if lo is not None and hi is not None:
        parts.append(f"between {_num(lo)} and {_num(hi)}")
    elif lo is not None:
        parts.append(f"at least {_num(lo)}")
    elif hi is not None:
        parts.append(f"at most {_num(hi)}")
    if node.get("exclusiveMinimum") is not None:
        parts.append(f"greater than {_num(node['exclusiveMinimum'])}")
    if node.get("exclusiveMaximum") is not None:
        parts.append(f"less than {_num(node['exclusiveMaximum'])}")
    if node.get("multipleOf") is not None:
        parts.append(f"a multiple of {_num(node['multipleOf'])}")
    if node.get("minLength") is not None:
        parts.append(f"at least {node['minLength']} characters")
    if node.get("maxLength") is not None:
        parts.append(f"at most {node['maxLength']} characters")
    if node.get("pattern") is not None:
        parts.append(f"matching the regular expression {node['pattern']}")
    min_items = node.get("minItems")
    if isinstance(min_items, int) and min_items > 1:
        parts.append(f"at least {min_items} items")
    if node.get("maxItems") is not None:
        parts.append(f"at most {node['maxItems']} items")
    if node.get("uniqueItems"):
        parts.append("no duplicate items")
    return parts


def _strict_compatible(node: Any) -> Any:
    # §0 AUDIT-AGT-F-01 — walk schema nodes only (property names are not keywords)
    if isinstance(node, list):
        return [_strict_compatible(item) for item in node]
    if not isinstance(node, dict):
        return node
    out: dict[str, Any] = {}
    for key, value in node.items():
        if key == "properties" and isinstance(value, dict):
            out[key] = {name: _strict_compatible(sub) for name, sub in value.items()}
        elif key in ("items", "anyOf", "allOf"):
            out[key] = _strict_compatible(value)
        else:
            out[key] = value
    parts = _constraint_text(out)
    for key in _MOVED_KEYS:
        out.pop(key, None)
    min_items = out.get("minItems")
    if isinstance(min_items, int) and min_items > 1:
        out["minItems"] = 1  # strict mode accepts only 0 or 1; pydantic enforces the real minimum
    if parts:
        desc = str(out.get("description", "")).strip()
        note = "Constraints: " + "; ".join(parts) + "."
        out["description"] = f"{desc} {note}" if desc else note
    return out


# DESIGN §6.2
def to_tool_schema(model: type[BaseModel]) -> dict[str, Any]:
    """pydantic model_json_schema() → inline all $defs (no $ref), set additionalProperties=false
    on every object, list every property in `required` (Optional fields become ["T","null"]
    unions), drop `title`, keep `description` and enum. Length, range, pattern and item-count
    constraints that strict tool use does not support are restated in the description
    (AUDIT-AGT-F-01). Deterministic output (sorted keys) so prompts are cacheable."""
    raw = model.model_json_schema()
    defs: dict[str, Any] = raw.get("$defs", {})
    resolved = _strict_compatible(_resolve(raw, defs))
    result: dict[str, Any] = json.loads(json.dumps(resolved, sort_keys=True))
    return result
