"""WP4 service-test fixtures (DESIGN §14.8 test seams). Identical copies live in tests/contract,
tests/security and tests/unit/service (WP4-owned dirs); the fakes are in
tests/fixtures/contract/svc_fakes.py."""

import importlib.util
import sys
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from claimtrace_agent.config import Settings
from claimtrace_agent.service.app import create_app

_TESTS_DIR = next(p for p in Path(__file__).resolve().parents if p.name == "tests")
_FAKES_PATH = _TESTS_DIR / "fixtures" / "contract" / "svc_fakes.py"
ORIGIN = "chrome-extension://abcdefghijklmnop"


def _load_fakes() -> ModuleType:
    name = "claimtrace_wp4_svc_fakes"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, _FAKES_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def svc() -> ModuleType:
    return _load_fakes()


@pytest.fixture
def svc_settings(settings_factory: Callable[..., Settings]) -> Callable[..., Settings]:
    def make(**overrides: Any) -> Settings:
        base: dict[str, Any] = {
            "env": "test",
            "allowed_extension_origin": ORIGIN,
            "llm_provider_fast": "anthropic",
            "llm_provider_smart": "anthropic",
            "anthropic_api_key": "sk-ant-test-0000000000",
            "serper_api_key": "serper-test-key",
            "ip_hash_salt": "test-salt",
            "sse_ping_interval_s": 15.0,
        }
        base.update(overrides)
        return settings_factory(**base)

    return make


@pytest.fixture
def make_app(svc_settings: Callable[..., Settings], svc: ModuleType) -> Callable[..., FastAPI]:
    def make(runner: Any = None, deps: Any = None, **overrides: Any) -> FastAPI:
        app = create_app(
            svc_settings(**overrides),
            deps=deps if deps is not None else object(),
            runner=runner if runner is not None else svc.FakeRunner(),
        )
        app.state.ctx.stream_poll_interval_s = 0.02
        return app

    return make


@pytest.fixture
def client_for(svc: ModuleType) -> Callable[..., httpx.AsyncClient]:
    def make(app: FastAPI, ip: str | None = None) -> httpx.AsyncClient:
        transport = httpx.ASGITransport(app=app, client=(ip or svc.CLIENT_IP, 41234))
        return httpx.AsyncClient(transport=transport, base_url="http://testserver")

    return make


@pytest.fixture
async def client(
    make_app: Callable[..., FastAPI], client_for: Callable[..., httpx.AsyncClient]
) -> AsyncIterator[httpx.AsyncClient]:
    async with client_for(make_app()) as c:
        yield c
