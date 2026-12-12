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
