"""WP7 — scripts/smoke_live.py with every network dependency mocked (no sockets, no keys)."""

import importlib.util
import json
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import httpx
import pytest

from claimtrace_agent.config import Settings
from claimtrace_agent.models.common import ModelTier, RequestErrorCode
from claimtrace_agent.models.domain import RequestFailure, VerificationResult
from claimtrace_agent.models.llm import ChatRequest, ChatResponse
from claimtrace_agent.providers.base import ProviderCapabilities, ProviderError, ProviderErrorKind
from claimtrace_agent.providers.scripted import tool_call_response

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[3]
ANTHROPIC_KEY = "sk-ant-api03-SECRETSECRETSECRET1234567890"
SERPER_KEY = "serper-live-key-0987654321abcdef"
RESULT_FIXTURE = ROOT / "extension" / "tests" / "fixtures" / "verification_result.json"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("smoke_live", ROOT / "scripts" / "smoke_live.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["smoke_live"] = module
    spec.loader.exec_module(module)
    return module


smoke = _load()


class FakeProvider:
    name = "fake"

    def __init__(self, model: str, outcome: ChatResponse | Exception) -> None:
        self.model = model
        self.capabilities = ProviderCapabilities(
            forced_tool_choice=True,
            parallel_tool_calls=True,
            prompt_caching=False,
            sends_temperature=False,
            max_output_tokens_cap=4096,
        )
        self.outcome = outcome
        self.requests: list[ChatRequest] = []
        self.closed = False

    async def complete(self, request: ChatRequest) -> ChatResponse:
        self.requests.append(request)
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome

    async def aclose(self) -> None:
        self.closed = True


class FakeBackend:
    def __init__(self, hits: int | Exception) -> None:
        self.hits = hits
        self.queries: list[str] = []

    async def search(self, query: str, *, max_results: int) -> list[Any]:
        self.queries.append(query)
        if isinstance(self.hits, Exception):
            raise self.hits
        return [object()] * self.hits


def live_settings(settings_factory: Callable[..., Settings], **overrides: Any) -> Settings:
    return settings_factory(
        **({"anthropic_api_key": ANTHROPIC_KEY, "serper_api_key": SERPER_KEY} | overrides)
    )


def verification_result() -> VerificationResult:
    return VerificationResult.model_validate(json.loads(RESULT_FIXTURE.read_text(encoding="utf-8")))


class Recorder:
    def __init__(self, provider_outcome: ChatResponse | Exception, hits: int | Exception = 3) -> None:
        self.providers: list[FakeProvider] = []
        self.backends: dict[str, FakeBackend] = {}
        self.provider_outcome = provider_outcome
        self.hits = hits
        self.verified: list[str] = []
        self.verify_result: Any = verification_result()

    def provider(self, settings: Settings, tier: ModelTier, model: str) -> FakeProvider:
        p = FakeProvider(model, self.provider_outcome)
        self.providers.append(p)
        return p

    def backend(self, name: str, key: str, http: httpx.AsyncClient, timeout_s: float) -> FakeBackend:
        assert key and timeout_s > 0
        b = FakeBackend(self.hits)
        self.backends[name] = b
        return b

    async def verify(self, settings: Settings, text: str) -> Any:
        self.verified.append(text)
        return self.verify_result


async def run(settings: Settings, rec: Recorder, **kwargs: Any) -> list[Any]:
    transport = httpx.MockTransport(lambda request: httpx.Response(599))  # never reached
    async with httpx.AsyncClient(transport=transport) as http:
        checks: list[Any] = await smoke.run_checks(
            settings,
            provider_factory=rec.provider,
            backend_factory=rec.backend,
            verifier=rec.verify,
            http=http,
            **kwargs,
        )
    return checks


async def test_wp7_smoke_all_pass(settings_factory: Callable[..., Settings]) -> None:
    rec = Recorder(tool_call_response("ping", {"ok": True}))
    checks = await run(live_settings(settings_factory), rec)
    table = {(c.stage, c.name.split(" ")[0]): c.status for c in checks}
    assert table[("config", "startup_validation")] == "PASS"
    # default profile: Haiku 5.5 fast + Sonnet 5.5 smart (AUDIT-AGT-F-08) → one call per model
    assert [p.model for p in rec.providers] == ["claude-haiku-5-5", "claude-sonnet-5-5"]
    assert all(p.closed and len(p.requests) == 1 for p in rec.providers)
    request = rec.providers[0].requests[0]
    # AUDIT-AGT-F-01 — a real agent schema is sent too, so a strict-schema 400 surfaces here
    assert [t.name for t in request.tools] == ["ping", "submit_verdict"] and request.max_output_tokens <= 256
    assert request.tools[1].strict is True and "maxLength" not in str(request.tools[1].input_schema)
    assert table[("search", "serper")] == "PASS" and set(rec.backends) == {"serper"}
    assert table[("search", "tavily")] == "SKIP" and table[("search", "brave")] == "SKIP"
    assert table[("verify", "end-to-end")] == "PASS" and rec.verified == [smoke.DEFAULT_TEXT]
    assert smoke.exit_code(checks) == 0
    out = smoke.render(checks)
    assert "0 failed" in out and "c1=VERIFIED" in out


async def test_wp7_smoke_failures_never_print_keys(settings_factory: Callable[..., Settings]) -> None:
    leak = ProviderError(
        ProviderErrorKind.AUTH,
        f"invalid x-api-key {ANTHROPIC_KEY} for https://api.anthropic.com/v1/messages?key={ANTHROPIC_KEY}",
    )
    rec = Recorder(leak, hits=RuntimeError(f"403 for https://google.serper.dev/search?apiKey={SERPER_KEY}"))
    checks = await run(live_settings(settings_factory), rec)
    out = smoke.render(checks)
    assert ANTHROPIC_KEY not in out and SERPER_KEY not in out
    assert ANTHROPIC_KEY[:20] not in out and "SECRETSECRET" not in out
    assert "ProviderError" in out and "[redacted]" in out
    statuses = {(c.stage, c.status) for c in checks}
    assert ("llm", "FAIL") in statuses and ("search", "FAIL") in statuses
    (verify,) = [c for c in checks if c.stage == "verify"]
    assert verify.status == "SKIP" and "earlier check failed" in verify.detail and rec.verified == []
    assert smoke.exit_code(checks) == 1


async def test_wp7_smoke_placeholders_and_bad_verification(settings_factory: Callable[..., Settings]) -> None:
    rec = Recorder(tool_call_response("ping", {"ok": True}))
    s = live_settings(settings_factory, tavily_api_key="tvly-REPLACE_ME")
    checks = await run(s, rec)
    tavily = next(c for c in checks if c.stage == "search" and c.name.startswith("tavily"))
    # §0 wp8.4 — a placeholder key is SKIPPED (placeholder), never sent; the config row reports it
    assert tavily.status == "SKIP" and smoke.PLACEHOLDER_SKIP in tavily.detail
    assert "tavily" not in rec.backends
    assert any(c.stage == "config" and c.status == "FAIL" and "TAVILY_API_KEY" in c.detail for c in checks)

    rec2 = Recorder(tool_call_response("ping", {"ok": True}))
    rec2.verify_result = RequestFailure(code=RequestErrorCode.LLM_UNAVAILABLE, detail="down")
    checks2 = await run(live_settings(settings_factory), rec2)
    (verify,) = [c for c in checks2 if c.stage == "verify"]
    assert verify.status == "FAIL" and "llm_unavailable" in verify.detail
    assert smoke.exit_code(checks2) == 1


async def test_wp7_smoke_groq_same_model_both_tiers_one_call(
    settings_factory: Callable[..., Settings],
) -> None:
    rec = Recorder(tool_call_response("ping", {"ok": True}))
    s = settings_factory(
        llm_provider_fast="openai_compat",
        llm_provider_smart="openai_compat",
        llm_model_fast="llama-3.3-70b-versatile",
        llm_model_smart="llama-3.3-70b-versatile",
        openai_compat_api_key="gsk-live",
        serper_api_key=SERPER_KEY,
    )
    checks = await run(s, rec, skip_verify=True)
    assert len(rec.providers) == 1
    llm = [c for c in checks if c.stage == "llm"]
    assert [c.status for c in llm] == ["PASS", "SKIP"] and "same provider/model" in llm[1].detail
    assert smoke.exit_code(checks) == 0


def test_wp7_smoke_main_offline_profile_exits_2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Scripted tiers + snapshot replay: nothing live → exit 2; no network is touched."""
    for name in (
        "ANTHROPIC_API_KEY",
        "OPENAI_COMPAT_API_KEY",
        "GROQ_API_KEY",
        "SERPER_API_KEY",
        "TAVILY_API_KEY",
        "BRAVE_API_KEY",
    ):
        monkeypatch.delenv(name, raising=False)
    env = tmp_path / "demo.env"
    env.write_text(
        "LLM_PROVIDER_FAST=scripted\nLLM_PROVIDER_SMART=scripted\n"
        f"SCRIPTED_FIXTURE_PATH={ROOT / 'eval_data' / 'demo' / 'script.json'}\n"
        "SNAPSHOT_MODE=replay\nSNAPSHOT_SET=demo\n",
        encoding="utf-8",
    )
    assert smoke.main(["--env-file", str(env)]) == 2
    out = capsys.readouterr()
    assert "scripted provider" in out.out and "no live LLM tier configured" in out.out
    assert "nothing was exercised" in out.err


async def test_wp8_smoke_placeholder_llm_key_skipped_without_live_call(
    settings_factory: Callable[..., Settings],
) -> None:
    """§0 wp8.4 — ANTHROPIC_API_KEY=sk-ant-REPLACE_ME: no provider is built, rows say SKIPPED."""
    rec = Recorder(tool_call_response("ping", {"ok": True}))
    checks = await run(live_settings(settings_factory, anthropic_api_key="sk-ant-REPLACE_ME"), rec)
    assert rec.providers == [] and rec.verified == []
    llm = [c for c in checks if c.stage == "llm"]
    assert [c.status for c in llm] == ["SKIP", "SKIP"]
    assert all(smoke.PLACEHOLDER_SKIP in c.detail and "ANTHROPIC_API_KEY" in c.detail for c in llm)
    assert "sk-ant-REPLACE_ME" not in smoke.render(checks)
    assert any(c.stage == "config" and c.status == "FAIL" and "ANTHROPIC_API_KEY" in c.detail for c in checks)
    (verify,) = [c for c in checks if c.stage == "verify"]
    assert verify.status == "SKIP" and "no live LLM tier" in verify.detail
    assert smoke.exit_code(checks) == 1


async def test_wp8_smoke_unset_openai_compat_key_skipped(settings_factory: Callable[..., Settings]) -> None:
    rec = Recorder(tool_call_response("ping", {"ok": True}))
    s = settings_factory(
        llm_provider_fast="openai_compat",
        llm_model_fast="llama-3.3-70b-versatile",
        openai_compat_api_key=None,
        anthropic_api_key=ANTHROPIC_KEY,
        serper_api_key=SERPER_KEY,
    )
    checks = await run(s, rec, skip_verify=True)
    fast = next(c for c in checks if c.stage == "llm" and c.name.startswith("fast"))
    assert fast.status == "SKIP" and "OPENAI_COMPAT_API_KEY not set" in fast.detail
    assert [p.model for p in rec.providers] == ["claude-sonnet-5-5"]


async def test_wp8_smoke_checks_agent_model_override(settings_factory: Callable[..., Settings]) -> None:
    """§0 wp8.3 — an AGENT_MODEL_* override gets its own one-call check."""
    rec = Recorder(tool_call_response("ping", {"ok": True}))
    s = live_settings(settings_factory, agent_model_verdict_judge="claude-opus-5-5")
    checks = await run(s, rec, skip_verify=True)
    assert [p.model for p in rec.providers] == ["claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5"]
    judge = next(c for c in checks if c.stage == "llm" and c.name.startswith("verdict_judge"))
    assert judge.status == "PASS" and "claude-opus-5-5" in judge.name
