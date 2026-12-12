"""Generate tests/fixtures/contract/models_fields.json (DESIGN §18.4 CT-13).

Lists the wire field names of every pydantic model reachable from the service's JSON contract
(VerificationResult, TraceEvent + payloads, API models). Run from `agentic/`:

    .venv/Scripts/python tests/fixtures/contract/gen_models_fields.py
"""

import json
import sys
import types
import typing
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from claimtrace_agent.models import api, trace
from claimtrace_agent.models.domain import VerificationResult

OUT = Path(__file__).with_name("models_fields.json")

ROOTS: tuple[type[BaseModel], ...] = (
    VerificationResult,
    trace.TraceEvent,
    trace.RunStartedData,
    trace.CacheHitData,
    trace.StageData,
    trace.ClaimsExtractedData,
    trace.AgentStartedData,
    trace.LLMCallData,
    trace.ToolCallData,
    trace.ToolResultData,
    trace.ValidationErrorData,
    trace.AgentFinishedData,
    trace.SourcesSelectedData,
    trace.ResearchRequestedData,
    trace.ClaimVerdictData,
    trace.BudgetWarningData,
    trace.DegradationData,
    trace.RunFinishedData,
    trace.RunErrorData,
    api.VerifyRequest,
    api.VerifyOptions,
    api.ErrorEnvelope,
    api.HealthResponse,
    api.ReadyResponse,
    api.ReadyChecks,
)


def _nested_models(annotation: Any) -> list[type[BaseModel]]:
    found: list[type[BaseModel]] = []
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return [annotation]
    origin = typing.get_origin(annotation)
    if origin is not None or isinstance(annotation, types.UnionType):
        for arg in typing.get_args(annotation):
            found.extend(_nested_models(arg))
    return found


def collect() -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    stack = list(ROOTS)
    while stack:
        model = stack.pop()
        if model.__name__ in out:
            continue
        out[model.__name__] = sorted(
            (info.serialization_alias or info.alias or name) for name, info in model.model_fields.items()
        )
        for info in model.model_fields.values():
            stack.extend(_nested_models(info.annotation))
    return dict(sorted(out.items()))


def render() -> str:
    return json.dumps(collect(), indent=2, sort_keys=True) + "\n"


def main() -> int:
    OUT.write_text(render(), encoding="utf-8")
    print(f"wrote {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
