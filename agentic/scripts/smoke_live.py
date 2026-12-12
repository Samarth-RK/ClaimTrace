"""Live-key smoke test (BUILD_PLAN WP7, DESIGN §15.2): is this `.env` ready for real traffic?

    .venv/Scripts/python scripts/smoke_live.py [--env-file .env] [--skip-verify] [--text "..."]

Runs, in order, and prints a PASS / FAIL / SKIP table:
  1. config  — `startup_validation` (missing or placeholder keys, bad combos);
  2. llm     — ONE minimal tool-calling request per distinct live (provider, model): the two
               tiers plus any AGENT_MODEL_* override (§0 wp8.3);
  3. search  — ONE query per search backend that has a key;
  4. verify  — one short end-to-end verification through the real pipeline.
Exit status: 0 when nothing failed, 1 when a check failed, 2 when nothing live is configured.
Costs a few cents at most (one tiny call per model + one single-claim verification).
A key that is unset or still holds the `.env.example` placeholder (REPLACE_ME) is never sent:
that check is SKIP with "SKIPPED (placeholder)" or "not set" (§0 wp8.4); the config row still
reports the problem.
Key values are never printed: every detail line is scrubbed (logging_setup.scrub_text) and any
configured secret value is replaced before output.
"""

import argparse
import asyncio
import sys
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import httpx

from claimtrace_agent.agents.judge import SubmitVerdictArgs
from claimtrace_agent.config import Settings, is_placeholder, startup_validation
from claimtrace_agent.logging_setup import scrub_text
from claimtrace_agent.models.common import AgentName, ModelTier
from claimtrace_agent.models.domain import VerificationResult
from claimtrace_agent.models.llm import ChatRequest, RequestMeta, ToolChoice, ToolSpec, UserMessage
from claimtrace_agent.providers.base import ChatProvider
from claimtrace_agent.runtime.schema import to_tool_schema
from claimtrace_agent.search.base import SearchBackend

Status = Literal["PASS", "FAIL", "SKIP"]
SEARCH_KEYS = {"serper": "serper_api_key", "tavily": "tavily_api_key", "brave": "brave_api_key"}
# §0 wp8.4 — the key each live provider kind needs (field name, env var)
LLM_KEYS = {
    "anthropic": ("anthropic_api_key", "ANTHROPIC_API_KEY"),
    "openai_compat": ("openai_compat_api_key", "OPENAI_COMPAT_API_KEY"),
}
PLACEHOLDER_SKIP = "SKIPPED (placeholder)"
SECRET_FIELDS = (
    "anthropic_api_key",
    "openai_compat_api_key",
    "serper_api_key",
    "tavily_api_key",
    "brave_api_key",
    "ip_hash_salt",
    "metrics_token",
)
DEFAULT_TEXT = "The Eiffel Tower is located in Paris, France."
SMOKE_SOURCE_URL = "https://smoke.claimtrace.invalid/live-check"
PING_TOOL = ToolSpec(
    name="ping",
    description="Connectivity check. Call it once with ok=true.",
    input_schema={
        "type": "object",
        "properties": {"ok": {"type": "boolean"}},
        "required": ["ok"],
        "additionalProperties": False,
    },
)

# AUDIT-AGT-F-01 — one real agent schema, sent exactly as agents send it (strict, rewritten by
# to_tool_schema), so a provider that rejects the schema fails the smoke run, not the first verify.
AGENT_TOOL = ToolSpec(
    name="submit_verdict",
    description="Schema check only; call ping instead.",
    input_schema=to_tool_schema(SubmitVerdictArgs),
    strict=True,
)


@dataclass
class Check:
    stage: str
    name: str
    status: Status
    detail: str = ""


ProviderFactory = Callable[[Settings, ModelTier, str], ChatProvider]
BackendFactory = Callable[[str, str, httpx.AsyncClient, float], SearchBackend]
Verifier = Callable[[Settings, str], Awaitable[VerificationResult | Any]]


def redact(settings: Settings, text: str) -> str:
    """Scrub a detail line: known secret values first, then the generic log scrubber."""
    for name in SECRET_FIELDS:
        secret = getattr(settings, name, None)
        if secret is not None:
            value = secret.get_secret_value()
            if len(value) >= 4:
                text = text.replace(value, "[redacted]")
    return scrub_text(text)[:220]


def _error(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {' '.join(str(exc).split())}"  # one line per check


# ---------------------------------------------------------------- default factories (real network)


def default_provider_factory(settings: Settings, tier: ModelTier, model: str) -> ChatProvider:
    kind = settings.provider_kind(tier)
    if kind == "anthropic":
        from claimtrace_agent.providers.anthropic_provider import AnthropicProvider

        return AnthropicProvider(settings, tier, model=model)
    from claimtrace_agent.providers.openai_compat_provider import OpenAICompatProvider

    return OpenAICompatProvider(settings, tier, model=model)


def default_backend_factory(name: str, key: str, http: httpx.AsyncClient, timeout_s: float) -> SearchBackend:
    from claimtrace_agent.search.brave import BraveBackend
    from claimtrace_agent.search.serper import SerperBackend
    from claimtrace_agent.search.tavily import TavilyBackend

    classes: dict[str, Any] = {"serper": SerperBackend, "tavily": TavilyBackend, "brave": BraveBackend}
    backend: SearchBackend = classes[name](key, http, timeout_s)
    return backend


async def default_verifier(settings: Settings, text: str) -> VerificationResult | Any:
    from claimtrace_agent.orchestrator.deps import aclose_deps, build_default_deps
    from claimtrace_agent.orchestrator.pipeline import run_verification
    from claimtrace_agent.tracing import TraceEmitter

    deps = build_default_deps(settings)
    try:
        return await run_verification(text, SMOKE_SOURCE_URL, deps=deps, trace=TraceEmitter("smoke-live"))
    finally:
        await aclose_deps(deps)


# ---------------------------------------------------------------- checks


def check_config(settings: Settings) -> list[Check]:
    problems = startup_validation(settings)
    if not problems:
        return [Check("config", "startup_validation", "PASS", "no problems")]
    return [Check("config", "startup_validation", "FAIL", p) for p in problems]


# §0 wp8.4 — None when the key for `kind` is usable, else the SKIP detail (no live call is made)
def llm_key_skip(settings: Settings, kind: str) -> str | None:
    field_name, var = LLM_KEYS.get(kind, ("", ""))
    if not field_name:
        return None
    secret = getattr(settings, field_name)
    if secret is None:
        return f"{var} not set (no live call)"
    if is_placeholder(secret):
        return f"{PLACEHOLDER_SKIP}: {var} still holds the .env.example placeholder (no live call)"
    return None


# DESIGN §15.2 / §0 wp8.3 — (label, tier, kind, model): both tiers, then AGENT_MODEL_* overrides
def llm_targets(settings: Settings) -> list[tuple[str, ModelTier, str, str]]:
    targets = [
        (tier.value, tier, settings.provider_kind(tier), settings.model_for(tier)) for tier in ModelTier
    ]
    for agent, tier in settings.agent_tier_map().items():
        override = settings.agent_model_override(agent)
        if override is not None:
            targets.append((agent.value, tier, settings.provider_kind(tier), override))
    return targets


async def check_llm(settings: Settings, factory: ProviderFactory) -> list[Check]:
    checks: list[Check] = []
    seen: set[tuple[str, str]] = set()
    for label, tier, kind, model in llm_targets(settings):
        name = f"{label}: {kind}/{model}"
        if kind == "scripted":
            checks.append(Check("llm", name, "SKIP", "scripted provider (offline, no live call)"))
            continue
        if (kind, model) in seen:
            checks.append(Check("llm", name, "SKIP", "same provider/model as an earlier check"))
            continue
        key_skip = llm_key_skip(settings, kind)
        if key_skip is not None:
            checks.append(Check("llm", name, "SKIP", key_skip))
            continue
        seen.add((kind, model))
        request = ChatRequest(
            tier=tier,
            system="You are a connectivity check. Call the ping tool once with ok=true.",
            messages=[UserMessage(content="ping")],
            tools=[PING_TOOL, AGENT_TOOL],
            tool_choice=ToolChoice(mode="auto"),
            max_output_tokens=256,
            temperature=0.0,
            cache_prefix=False,
            metadata=RequestMeta(request_id="smoke-live", agent=AgentName.CLAIM_EXTRACTOR, turn=1),
        )
        provider: ChatProvider | None = None
        start = time.monotonic()
        try:
            provider = factory(settings, tier, model)
            resp = await provider.complete(request)
        except Exception as exc:
            checks.append(Check("llm", name, "FAIL", redact(settings, _error(exc))))
        else:
            ms = int((time.monotonic() - start) * 1000)
            called = [c.name for c in resp.tool_calls]
            detail = (
                f"stop={resp.stop_reason.value} tool_calls={called or '[]'} "
                f"tokens={resp.usage.total_tokens} {ms}ms"
            )
            status: Status = "FAIL" if resp.stop_reason.value == "refusal" else "PASS"
            checks.append(Check("llm", name, status, redact(settings, detail)))
        finally:
            if provider is not None:
                await provider.aclose()
    return checks


async def check_search(settings: Settings, factory: BackendFactory, http: httpx.AsyncClient) -> list[Check]:
    checks: list[Check] = []
    for name, field_name in SEARCH_KEYS.items():
        secret = getattr(settings, field_name)
        label = name + ("" if name in settings.search_backend_list else " (not in SEARCH_BACKENDS)")
        if secret is None:
            checks.append(Check("search", label, "SKIP", f"{field_name.upper()} not set"))
            continue
        if is_placeholder(secret):
            checks.append(
                Check(
                    "search",
                    label,
                    "SKIP",
                    f"{PLACEHOLDER_SKIP}: {field_name.upper()} still holds the .env.example placeholder "
                    "(no live call)",
                )
            )
            continue
        start = time.monotonic()
        try:
            backend = factory(name, secret.get_secret_value(), http, settings.search_timeout_s)
            hits = await backend.search("Eiffel Tower height", max_results=3)
        except Exception as exc:
            checks.append(Check("search", label, "FAIL", redact(settings, _error(exc))))
        else:
            ms = int((time.monotonic() - start) * 1000)
            status: Status = "PASS" if hits else "FAIL"
            checks.append(Check("search", label, status, f"{len(hits)} hits {ms}ms"))
    return checks


async def check_verify(settings: Settings, verifier: Verifier, text: str) -> Check:
    start = time.monotonic()
    try:
        result = await verifier(settings, text)
    except Exception as exc:
        return Check("verify", "end-to-end", "FAIL", redact(settings, _error(exc)))
    seconds = time.monotonic() - start
    if not isinstance(result, VerificationResult):
        code = getattr(getattr(result, "code", None), "value", result)
        return Check("verify", "end-to-end", "FAIL", redact(settings, f"request failed: {code}"))
    verdicts = ", ".join(
        f"{v.claim_id}={v.verdict.value}" + (f"[{v.error_flag.value}]" if v.error_flag else "")
        for v in result.verdicts
    )
    errors = [v for v in result.verdicts if v.error_flag is not None]
    tokens = result.trace.usage.input_tokens + result.trace.usage.output_tokens
    detail = (
        f"{verdicts}; llm_calls={result.trace.llm_calls} tokens={tokens} "
        f"cost=${result.trace.estimated_cost_usd:.4f} {seconds:.1f}s"
    )
    return Check(
        "verify", "end-to-end", "FAIL" if errors or not result.verdicts else "PASS", redact(settings, detail)
    )


# ---------------------------------------------------------------- runner


async def run_checks(
    settings: Settings,
    *,
    skip_verify: bool = False,
    text: str = DEFAULT_TEXT,
    provider_factory: ProviderFactory = default_provider_factory,
    backend_factory: BackendFactory = default_backend_factory,
    verifier: Verifier = default_verifier,
    http: httpx.AsyncClient | None = None,
) -> list[Check]:
    checks = check_config(settings)
    checks += await check_llm(settings, provider_factory)
    owns_http = http is None
    client = http or httpx.AsyncClient(timeout=settings.search_timeout_s, trust_env=False)
    try:
        checks += await check_search(settings, backend_factory, client)
    finally:
        if owns_http:
            await client.aclose()
    live_llm = any(c.stage == "llm" and c.status != "SKIP" for c in checks)
    if skip_verify:
        checks.append(Check("verify", "end-to-end", "SKIP", "--skip-verify"))
    elif not live_llm:
        checks.append(
            Check(
                "verify",
                "end-to-end",
                "SKIP",
                "no live LLM tier configured (scripted, unset or placeholder key)",
            )
        )
    elif any(c.status == "FAIL" for c in checks):
        checks.append(Check("verify", "end-to-end", "SKIP", "skipped: an earlier check failed"))
    else:
        checks.append(await check_verify(settings, verifier, text))
    return checks


def render(checks: Sequence[Check]) -> str:
    width = max(len(c.name) for c in checks) if checks else 10
    lines = [f"{'STAGE':<7} {'CHECK':<{width}} {'RESULT':<6} DETAIL", "-" * (width + 40)]
    lines += [f"{c.stage:<7} {c.name:<{width}} {c.status:<6} {c.detail}" for c in checks]
    counts = {s: sum(c.status == s for c in checks) for s in ("PASS", "FAIL", "SKIP")}
    lines.append(f"\n{counts['PASS']} passed, {counts['FAIL']} failed, {counts['SKIP']} skipped")
    return "\n".join(lines)


def exit_code(checks: Sequence[Check]) -> int:
    if any(c.status == "FAIL" for c in checks):
        return 1
    if not any(c.stage == "llm" and c.status == "PASS" for c in checks):
        return 2  # nothing live was exercised
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ClaimTrace live-key smoke test (never prints keys).")
    parser.add_argument("--env-file", default=".env", help="dotenv file to read (default: .env)")
    parser.add_argument("--skip-verify", action="store_true", help="skip the end-to-end verification")
    parser.add_argument("--text", default=DEFAULT_TEXT, help="text for the end-to-end verification")
    args = parser.parse_args(argv)
    env_file = Path(args.env_file)
    if not env_file.is_file():
        print(f"note: {env_file} not found; using process environment only", file=sys.stderr)
    settings = Settings(_env_file=env_file if env_file.is_file() else None)  # type: ignore[call-arg]
    checks = asyncio.run(run_checks(settings, skip_verify=args.skip_verify, text=args.text))
    print(render(checks))
    code = exit_code(checks)
    if code == 2:
        print(
            "no live LLM provider is configured (both tiers scripted?) - nothing was exercised",
            file=sys.stderr,
        )
    return code


if __name__ == "__main__":
    sys.exit(main())
