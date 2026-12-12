"""CT-13 (DESIGN §18.4): extension types.ts field names match the pydantic wire models."""

import importlib.util
import json
import re
from pathlib import Path
from types import ModuleType

import pytest

pytestmark = pytest.mark.contract

AGENTIC = Path(__file__).resolve().parents[2]
FIELDS_JSON = AGENTIC / "tests" / "fixtures" / "contract" / "models_fields.json"
GENERATOR = AGENTIC / "tests" / "fixtures" / "contract" / "gen_models_fields.py"
TYPES_TS = AGENTIC / "extension" / "src" / "sidebar" / "types.ts"
# Server-only models the sidebar does not consume (health/readiness probes).
OPTIONAL_IN_TS = {"HealthResponse", "ReadyChecks", "ReadyResponse"}

_INTERFACE = re.compile(r"(?:export )?interface (\w+)\s*\{(.*?)\n\}", re.S)
_FIELD = re.compile(r"^\s*(\w+)\??\s*:", re.M)


def _generator() -> ModuleType:
    spec = importlib.util.spec_from_file_location("claimtrace_wp4_gen_models_fields", GENERATOR)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _ts_interfaces() -> dict[str, set[str]]:
    text = TYPES_TS.read_text(encoding="utf-8")
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    text = re.sub(r"//[^\n]*", "", text)
    return {name: set(_FIELD.findall(body)) for name, body in _INTERFACE.findall(text)}


def test_ct_13_fixture_is_up_to_date() -> None:
    assert FIELDS_JSON.read_text(encoding="utf-8") == _generator().render(), (
        "models_fields.json is stale: run tests/fixtures/contract/gen_models_fields.py"
    )


@pytest.mark.skipif(not TYPES_TS.is_file(), reason="extension/ (WP5) not present")
def test_ct_13_types_ts_matches_models() -> None:
    expected: dict[str, list[str]] = json.loads(FIELDS_JSON.read_text(encoding="utf-8"))
    interfaces = _ts_interfaces()
    # TraceEvent is a discriminated union in TS: TraceEventBase + {type, data}
    if "TraceEventBase" in interfaces:
        interfaces["TraceEvent"] = interfaces["TraceEventBase"] | {"type", "data"}
    problems: list[str] = []
    for model, fields in expected.items():
        if model not in interfaces:
            if model not in OPTIONAL_IN_TS:
                problems.append(f"{model}: no interface in types.ts")
            continue
        missing = set(fields) - interfaces[model]
        extra = interfaces[model] - set(fields)
        if missing or extra:
            problems.append(f"{model}: missing={sorted(missing)} extra={sorted(extra)}")
    assert not problems, "\n".join(problems)


# ---- AUDIT-COR-L-4: CT-13 also locks enum value sets and nullability ----

_TYPE_ALIAS = re.compile(r"export type (\w+)\s*=\s*((?:\s*\|?\s*\"[^\"]*\")+)\s*;", re.S)
_FIELD_LINE = re.compile(r"^\s*(\w+)(\??)\s*:\s*([^;]*);", re.M)


def _ts_text() -> str:
    text = TYPES_TS.read_text(encoding="utf-8")
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return re.sub(r"//[^\n]*", "", text)


def _wire_enums() -> dict[str, set[str]]:
    import enum
    import typing

    gen = _generator()
    found: dict[str, set[str]] = {}
    stack = list(gen.ROOTS)
    seen: set[str] = set()
    while stack:
        model = stack.pop()
        if model.__name__ in seen:
            continue
        seen.add(model.__name__)
        for info in model.model_fields.values():
            pending = [info.annotation]
            while pending:
                ann = pending.pop()
                if isinstance(ann, type) and issubclass(ann, enum.Enum):
                    found[ann.__name__] = {str(m.value) for m in ann}
                pending.extend(typing.get_args(ann))
            stack.extend(gen._nested_models(info.annotation))
    return found


@pytest.mark.skipif(not TYPES_TS.is_file(), reason="extension/ (WP5) not present")
def test_ct_13_enum_value_sets_match() -> None:
    ts = {name: set(re.findall(r"\"([^\"]*)\"", body)) for name, body in _TYPE_ALIAS.findall(_ts_text())}
    enums = _wire_enums()
    assert enums, "no wire enums found"
    problems = [
        f"{name}: py={sorted(values)} ts={sorted(ts[name])}"
        for name, values in enums.items()
        if name in ts and ts[name] != values
    ]
    missing = sorted(n for n in enums if n not in ts)
    assert not problems, "\n".join(problems)
    assert len(missing) < len(enums), f"no enum union found in types.ts at all: {missing}"


@pytest.mark.skipif(not TYPES_TS.is_file(), reason="extension/ (WP5) not present")
def test_ct_13_nullable_fields_are_nullable_in_ts() -> None:
    import types as pytypes
    import typing

    gen = _generator()
    bodies = dict(_INTERFACE.findall(_ts_text()))
    problems: list[str] = []
    stack = list(gen.ROOTS)
    seen: set[str] = set()
    while stack:
        model = stack.pop()
        if model.__name__ in seen:
            continue
        seen.add(model.__name__)
        for info in model.model_fields.values():
            stack.extend(gen._nested_models(info.annotation))
        if model.__name__ not in bodies:
            continue
        ts_fields = {name: (opt, typ) for name, opt, typ in _FIELD_LINE.findall(bodies[model.__name__])}
        for name, info in model.model_fields.items():
            wire = info.serialization_alias or info.alias or name
            ann = info.annotation
            nullable = (typing.get_origin(ann) in (typing.Union, pytypes.UnionType)) and type(
                None
            ) in typing.get_args(ann)
            if nullable and wire in ts_fields:
                opt, typ = ts_fields[wire]
                if "null" not in typ and not opt:
                    problems.append(f"{model.__name__}.{wire} is nullable but TS type is {typ.strip()!r}")
    assert not problems, "\n".join(problems)
