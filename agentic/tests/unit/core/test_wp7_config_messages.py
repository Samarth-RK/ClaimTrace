"""WP7 — actionable startup/readiness messages for missing or placeholder keys (DESIGN §15.3, §0 wp7.8)."""

from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from claimtrace_agent.config import Settings, is_placeholder, search_keys_present, startup_validation
from claimtrace_agent.service.app import create_app

pytestmark = pytest.mark.unit
ENV_EXAMPLE = Path(__file__).resolve().parents[3] / ".env.example"


def test_wp7_placeholder_provider_key_is_reported(settings_factory: Callable[..., Settings]) -> None:
    problems = startup_validation(settings_factory(anthropic_api_key="sk-ant-REPLACE_ME", serper_api_key="k"))
    (problem,) = problems
    assert "ANTHROPIC_API_KEY still holds the .env.example placeholder" in problem
    assert "LLM_PROVIDER_FAST/LLM_PROVIDER_SMART=anthropic" in problem
    assert "groq profile" in problem and "offline demo" in problem


def test_wp7_missing_openai_compat_key_names_base_url(settings_factory: Callable[..., Settings]) -> None:
    problems = startup_validation(
        settings_factory(
            serper_api_key="k",
            llm_provider_fast="openai_compat",
            llm_model_fast="llama3.1",  # AUDIT-AGT-F-19: a claude-* id here is its own problem
            llm_provider_smart="anthropic",
            anthropic_api_key="sk-ant-x",
            openai_compat_base_url="http://localhost:11434/v1",
        )
    )
    (problem,) = problems
    assert problem.startswith("OPENAI_COMPAT_API_KEY (or GROQ_API_KEY) is not set")
    assert "LLM_PROVIDER_FAST=openai_compat" in problem
    assert "http://localhost:11434/v1" in problem and "Ollama" in problem


def test_wp7_placeholder_search_keys(settings_factory: Callable[..., Settings]) -> None:
    only_placeholder = settings_factory(anthropic_api_key="sk-ant-x", serper_api_key="REPLACE_ME")
    assert not search_keys_present(only_placeholder)
    (problem,) = startup_validation(only_placeholder)
    assert "no usable search backend key" in problem and "placeholders do not count" in problem
    mixed = settings_factory(
        anthropic_api_key="sk-ant-x", serper_api_key="REPLACE_ME", tavily_api_key="tvly-x"
    )
    assert search_keys_present(mixed)
    (problem,) = startup_validation(mixed)
    assert problem.startswith("SERPER_API_KEY still holds the .env.example placeholder")


def test_wp7_is_placeholder(settings_factory: Callable[..., Settings]) -> None:
    s = settings_factory(anthropic_api_key="sk-ant-replace_me", serper_api_key="real")
    assert is_placeholder(s.anthropic_api_key) and not is_placeholder(s.serper_api_key)
    assert not is_placeholder(None)


def test_wp7_env_example_as_is_is_not_ready_with_clear_reasons(
    settings_factory: Callable[..., Settings],
) -> None:
    """Copying .env.example verbatim must give actionable problems, not a cryptic 401 later."""
    values: dict[str, str] = {}
    for line in ENV_EXAMPLE.read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            values[key.strip().lower()] = value.split("#")[0].strip()
    s = settings_factory(**{k: v for k, v in values.items() if k in Settings.model_fields})
    problems = startup_validation(s)
    assert any(p.startswith("ANTHROPIC_API_KEY still holds the .env.example placeholder") for p in problems)
    assert any("no usable search backend key" in p for p in problems)


async def test_wp7_ready_reason_counts_more_problems(settings_factory: Callable[..., Settings]) -> None:
    app = create_app(settings_factory(env="dev"), deps=object(), runner=lambda *a, **k: None)  # type: ignore[arg-type]
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
        resp = await c.get("/ready")
    assert resp.status_code == 503
    body = resp.json()
    assert body["status"] == "not_ready" and body["checks"]["config"] is False
    assert body["reason"].startswith("config: ANTHROPIC_API_KEY is not set")
    assert "+1 more config problem(s)" in body["reason"]
