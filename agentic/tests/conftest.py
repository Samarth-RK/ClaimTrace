"""Shared test fixtures (WP1, DESIGN §18). Owned by WP1; other WPs request additions.

Fixtures:
- ``settings_factory(**overrides) -> Settings``: hermetic Settings (no .env file, process env
  vars for every Settings field removed), overrides by field name.
- ``scripted_provider(*steps, capabilities=None, responder=None) -> ScriptedProvider``.
- ``fixed_now``: ``datetime(2026, 12, 11, 10, 0, tzinfo=UTC)``.
- ``trace_emitter``: ``TraceEmitter("req-test")`` whose clock is ``fixed_now``.
- ``budget_factory(**overrides) -> RequestBudget``: generous defaults (60 calls, 600k tokens, 120 s).
- ``agent_context_factory(provider, *, claim_id=None, scratch=None, budget=None) -> AgentContext``.
- ``load_fixture(relative_path) -> Any``: JSON from ``tests/fixtures/``.

Autouse: clears ``get_settings`` cache and the provider-registry singleton after each test.
"""

import json
import socket
import sys
import time
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import pytest_socket

from claimtrace_agent.config import Settings, get_settings
from claimtrace_agent.providers.base import ChatProvider, ProviderCapabilities
from claimtrace_agent.providers.registry import set_registry
from claimtrace_agent.providers.scripted import ScriptedProvider, ScriptStep
from claimtrace_agent.runtime.agent import AgentContext
from claimtrace_agent.runtime.budget import RequestBudget
from claimtrace_agent.tracing import TraceEmitter

FIXTURES_DIR = Path(__file__).parent / "fixtures"


def _install_loopback_socketpair() -> None:
    """On Windows, asyncio's event loop creates its self-pipe with `socket.socketpair()`, which
    is a loopback-TCP fallback there and is blocked by pytest-socket's `--disable-socket`. Allow
    exactly that call (a loopback pair, never network) by restoring the real socket class for
    its duration. Everything else stays blocked."""
    if sys.platform != "win32":
        return
    original = socket.socketpair

    def loopback_socketpair(*args: Any, **kwargs: Any) -> tuple[socket.socket, socket.socket]:
        guarded = socket.socket
        socket.socket = pytest_socket._true_socket  # type: ignore[misc]
        try:
            return original(*args, **kwargs)
        finally:
            socket.socket = guarded  # type: ignore[misc]

    socket.socketpair = loopback_socketpair


_install_loopback_socketpair()
FIXED_NOW = datetime(2026, 12, 11, 10, 0, tzinfo=UTC)


def _settings_env_names() -> set[str]:
    names = {name.upper() for name in Settings.model_fields}
    names |= {"GROQ_API_KEY"}
    return names


@pytest.fixture(autouse=True)
def _reset_singletons() -> Iterator[None]:
    yield
    get_settings.cache_clear()
    set_registry(None)


@pytest.fixture
def settings_factory(monkeypatch: pytest.MonkeyPatch) -> Callable[..., Settings]:
    for name in _settings_env_names():
        monkeypatch.delenv(name, raising=False)

    def make(**overrides: Any) -> Settings:
        return Settings(_env_file=None, **overrides)  # type: ignore[call-arg]

    return make


@pytest.fixture
def fixed_now() -> datetime:
    return FIXED_NOW


@pytest.fixture
def trace_emitter(fixed_now: datetime) -> TraceEmitter:
    return TraceEmitter("req-test", now=lambda: fixed_now)


@pytest.fixture
def scripted_provider() -> Callable[..., ScriptedProvider]:
    def make(
        *steps: ScriptStep,
        capabilities: ProviderCapabilities | None = None,
        responder: Any = None,
    ) -> ScriptedProvider:
        return ScriptedProvider(list(steps), capabilities=capabilities, responder=responder)

    return make


@pytest.fixture
def budget_factory() -> Callable[..., RequestBudget]:
    def make(
        *,
        max_llm_calls: int = 60,
        max_total_tokens: int = 600_000,
        seconds: float = 120.0,
        warn_fraction: float = 0.85,
    ) -> RequestBudget:
        return RequestBudget(
            max_llm_calls=max_llm_calls,
            max_total_tokens=max_total_tokens,
            deadline_monotonic=time.monotonic() + seconds,
            warn_fraction=warn_fraction,
        )

    return make


@pytest.fixture
def agent_context_factory(
    trace_emitter: TraceEmitter, budget_factory: Callable[..., RequestBudget]
) -> Callable[..., AgentContext]:
    def make(
        provider: ChatProvider,
        *,
        claim_id: str | None = None,
        scratch: Any = None,
        budget: RequestBudget | None = None,
        trace: TraceEmitter | None = None,
    ) -> AgentContext:
        return AgentContext(
            request_id="req-test",
            claim_id=claim_id,
            provider=provider,
            budget=budget or budget_factory(),
            trace=trace or trace_emitter,
            scratch=scratch,
        )

    return make


@pytest.fixture
def load_fixture() -> Callable[[str], Any]:
    def load(relative_path: str) -> Any:
        return json.loads((FIXTURES_DIR / relative_path).read_text(encoding="utf-8"))

    return load
