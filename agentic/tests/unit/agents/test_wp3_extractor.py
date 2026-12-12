"""UT-EXT-01..07 — ClaimExtractor (DESIGN §8.1, L-21)."""

from typing import Any

from wp3_agent_helpers import make_env, make_settings

from claimtrace_agent.agents.extractor import run_extractor
from claimtrace_agent.models.common import ErrorFlag, RequestErrorCode
from claimtrace_agent.orchestrator.pipeline import extraction_failure, with_context_cues
from claimtrace_agent.providers.base import ProviderError, ProviderErrorKind
from claimtrace_agent.providers.scripted import ScriptedProvider, ScriptStep, tool_call_response

TEXT = (
    "Exports from Country Z rose 12 percent in 2023, officials said. "
    "Drug Q users were hospitalised more often than non-users last winter, which shows Drug Q is dangerous."
)


def item(text: str, span: str, *, implied: str | None = None, core: str | None = None) -> dict[str, Any]:
    return {
        "text": text,
        "type": "economic",
        "verbatim_span": span,
        "literal_core": core or text,
        "implied_conclusion": implied,
        "checkability_hint": "checkable",
    }


GOOD_1 = item(
    "Exports from Country Z rose 12 percent in 2023.", "Exports from Country Z rose 12 percent in 2023"
)
GOOD_2 = item(
    "Drug Q users were hospitalised more often than non-users last winter.",
    "Drug Q users were hospitalised more often than non-users",
    implied="Drug Q is dangerous",
)
BAD_SPAN = item("Exports from Country Z fell sharply in 2023.", "Country Z exports collapsed entirely")


def submit(*items: dict[str, Any]) -> ScriptStep:
    return ScriptStep(response=tool_call_response("submit_claims", {"claims": list(items)}))


def env_for(settings_factory: Any, *steps: ScriptStep) -> tuple[Any, ScriptedProvider]:
    provider = ScriptedProvider(list(steps))
    return make_env(make_settings(settings_factory), provider), provider


async def test_ut_ext_01_happy_path_ids_and_context_cues(settings_factory: Any) -> None:
    env, provider = env_for(settings_factory, submit(GOOD_1, GOOD_2))
    outcome = await run_extractor(env, TEXT, max_claims=6)
    assert outcome.failure is None
    assert [c.id for c in outcome.claims] == ["c1", "c2"]
    assert outcome.claims[1].implied_conclusion == "Drug Q is dangerous"
    assert outcome.result_meta.status == "completed"
    claims = with_context_cues(outcome.claims)
    assert "number" in claims[0].context_cues and "percentage" in claims[0].context_cues
    assert "comparative" in claims[1].context_cues
    assert extraction_failure(outcome) is None
    assert provider.remaining == []


async def test_ut_ext_02_empty_submission_maps_to_no_claims(settings_factory: Any) -> None:
    env, _ = env_for(settings_factory, submit())
    outcome = await run_extractor(env, TEXT, max_claims=6)
    assert outcome.claims == [] and outcome.failure is None
    failure = extraction_failure(outcome)
    assert failure is not None and failure.code == RequestErrorCode.NO_CLAIMS


async def test_ut_ext_03_span_not_found_is_taught_then_corrected(settings_factory: Any) -> None:
    env, provider = env_for(settings_factory, submit(BAD_SPAN, GOOD_1), submit(GOOD_1))
    outcome = await run_extractor(env, TEXT, max_claims=6)
    assert [c.text for c in outcome.claims] == [GOOD_1["text"]]
    error = provider.requests[1].messages[-1].tool_results[0]  # type: ignore[union-attr]
    assert error.is_error
    assert "claims[0].verbatim_span not found verbatim" in error.content
    assert "Country Z exports collapsed entirely" in error.content


async def test_ut_ext_04_final_turn_drops_invalid_keeps_valid(settings_factory: Any) -> None:
    env, _ = env_for(settings_factory, submit(BAD_SPAN), submit(BAD_SPAN), submit(BAD_SPAN, GOOD_1))
    outcome = await run_extractor(env, TEXT, max_claims=6)
    assert [c.text for c in outcome.claims] == [GOOD_1["text"]]
    assert outcome.dropped == 1
    assert outcome.result_meta.status == "forced"
    assert outcome.consistency_warnings


async def test_ut_ext_05_span_matching_tolerates_typography(settings_factory: Any) -> None:
    text = "Officials said “Country Z’s exports rose 12 percent” in 2023 — a record [3]."  # noqa: RUF001 — typographic quotes are the point
    claim = item(
        "Exports from Country Z rose 12 percent in 2023.",
        '"Country Z\'s exports rose 12 percent" in 2023 - a record',
    )
    env, _ = env_for(settings_factory, submit(claim))
    outcome = await run_extractor(env, text, max_claims=6)
    assert len(outcome.claims) == 1


async def test_ut_ext_06_failure_mappings(settings_factory: Any) -> None:
    down = ScriptStep(error=ProviderError(ProviderErrorKind.UNAVAILABLE, "down"))
    env, _ = env_for(settings_factory, down)
    outcome = await run_extractor(env, TEXT, max_claims=6)
    assert outcome.failure is not None and outcome.failure.error_flag == ErrorFlag.LLM_UNAVAILABLE
    assert extraction_failure(outcome).code == RequestErrorCode.LLM_UNAVAILABLE  # type: ignore[union-attr]

    malformed = [
        ScriptStep(error=ProviderError(ProviderErrorKind.MALFORMED_TOOL_CALL, "bad")) for _ in range(3)
    ]
    env, _ = env_for(settings_factory, *malformed)
    outcome = await run_extractor(env, TEXT, max_claims=6)
    assert outcome.failure is not None and outcome.failure.error_flag == ErrorFlag.LLM_PARSE_ERROR
    assert extraction_failure(outcome).code == RequestErrorCode.NO_CLAIMS  # type: ignore[union-attr]

    schema_bad = [submit({"text": "too short"}) for _ in range(4)]
    env, _ = env_for(settings_factory, *schema_bad)
    outcome = await run_extractor(env, TEXT, max_claims=6)
    assert outcome.failure is not None and outcome.failure.error_flag == ErrorFlag.LLM_VALIDATION_ERROR
    assert extraction_failure(outcome).code == RequestErrorCode.NO_CLAIMS  # type: ignore[union-attr]


async def test_ut_ext_07_truncation_duplicates_and_short_claims(settings_factory: Any) -> None:
    third = item("Drug Q is dangerous for every patient.", "which shows Drug Q is dangerous")
    env, _ = env_for(settings_factory, submit(GOOD_1, GOOD_2, third))
    outcome = await run_extractor(env, TEXT, max_claims=2)
    assert [c.id for c in outcome.claims] == ["c1", "c2"]

    short = item("Exports rose sharply.", "Exports from Country Z rose")
    env, provider = env_for(settings_factory, submit(GOOD_1, GOOD_1, short), submit(GOOD_1))
    outcome = await run_extractor(env, TEXT, max_claims=6)
    error = provider.requests[1].messages[-1].tool_results[0].content  # type: ignore[union-attr]
    assert "claims[1] duplicates an earlier claim" in error
    assert "claims[2].text has fewer than 5 words" in error
    assert len(outcome.claims) == 1
