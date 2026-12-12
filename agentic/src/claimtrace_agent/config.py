"""Configuration (DESIGN §15): Settings, get_settings, settings_fingerprint, startup_validation."""

import hashlib
import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from pydantic import AliasChoices, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from claimtrace_agent.errors import ConfigError
from claimtrace_agent.models.common import AgentName, ModelTier

PROVIDER_KINDS: frozenset[str] = frozenset({"anthropic", "openai_compat", "scripted"})
ORIGIN_PLACEHOLDER = "chrome-extension://REPLACE_ME"
KNOWN_SEARCH_BACKENDS: tuple[str, ...] = ("serper", "tavily", "brave")

# DESIGN §5.4 / §0 (WP1 amendment) — default list of model-id prefixes that reject forced
# tool_choice. Config-driven (ANTHROPIC_NO_FORCED_TOOL_CHOICE_MODELS), not hardcoded knowledge.
_DEFAULT_NO_FORCED_TOOL_CHOICE = (
    "claude-opus-5-5,claude-sonnet-5-5,claude-fable-5-1,claude-fable-5-2,claude-mythos-5"
)
# DESIGN §5.4 — models for which the server-side refusal fallback beta is used.
_DEFAULT_SERVER_FALLBACK_MODELS = "claude-opus-5-5,claude-sonnet-5-5,claude-fable-5-1,claude-fable-5-2"

_SECRET_FIELDS = (
    "anthropic_api_key",
    "openai_compat_api_key",
    "serper_api_key",
    "tavily_api_key",
    "brave_api_key",
    "ip_hash_salt",
    "metrics_token",
)


def _csv(value: str) -> list[str]:
    # DESIGN §15.1 — csv env values
    return [part.strip() for part in value.split(",") if part.strip()]


class Settings(BaseSettings):  # DESIGN §15 / §15.1
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
        populate_by_name=True,
    )

    env: Literal["dev", "prod", "test"] = "dev"
    log_level: str = "INFO"
    port: int = 8000

    # ---- LLM ----
    llm_provider_fast: str = "anthropic"
    llm_provider_smart: str = "anthropic"
    llm_model_fast: str = "claude-haiku-5-5"
    # §0 AUDIT-AGT-F-08 — Sonnet 5.5 is the default smart model; Opus 5.5 is opt-in
    # (LLM_MODEL_SMART=claude-opus-5-5). Cost estimate: DESIGN §5.6.
    llm_model_smart: str = "claude-sonnet-5-5"
    agent_tier_claim_extractor: ModelTier = ModelTier.SMART
    agent_tier_researcher: ModelTier = ModelTier.FAST
    agent_tier_evidence_analyst: ModelTier = ModelTier.SMART
    agent_tier_conflict_auditor: ModelTier = ModelTier.SMART
    agent_tier_cross_claim_auditor: ModelTier = ModelTier.FAST
    agent_tier_verdict_judge: ModelTier = ModelTier.SMART
    # §0 wp8.3 — per-agent model id overrides (AGENT_MODEL_<AGENT>); blank/unset falls back to the
    # agent's tier model (LLM_MODEL_FAST / LLM_MODEL_SMART). The provider kind stays the tier's.
    agent_model_claim_extractor: str | None = None
    agent_model_researcher: str | None = None
    agent_model_evidence_analyst: str | None = None
    agent_model_conflict_auditor: str | None = None
    agent_model_cross_claim_auditor: str | None = None
    agent_model_verdict_judge: str | None = None
    anthropic_api_key: SecretStr | None = None
    anthropic_effort_fast: Literal["low", "medium", "high"] = "low"
    anthropic_effort_smart: Literal["low", "medium", "high", "xhigh"] = "medium"
    anthropic_prompt_caching: bool = True
    anthropic_server_fallback: Literal["off", "default"] = "default"
    anthropic_server_fallback_models: str = _DEFAULT_SERVER_FALLBACK_MODELS
    anthropic_no_forced_tool_choice_models: str = _DEFAULT_NO_FORCED_TOOL_CHOICE
    openai_compat_api_key: SecretStr | None = Field(
        default=None, validation_alias=AliasChoices("openai_compat_api_key", "groq_api_key")
    )
    openai_compat_base_url: str = "https://api.groq.com/openai/v1"
    openai_compat_forced_tool_choice: bool = True
    openai_compat_parallel_tool_calls: bool = True
    openai_compat_strict_tools: bool = False
    openai_compat_send_temperature: bool = True
    llm_rpm_limit: int = Field(default=50, ge=1)
    llm_max_concurrency: int = Field(default=8, ge=1)
    llm_max_retries: int = Field(default=3, ge=0)
    llm_max_retry_wait_s: float = 20.0
    llm_request_timeout_s: float = 60.0
    scripted_fixture_path: Path | None = None
    llm_cassette_mode: Literal["off", "record", "replay"] = "off"
    llm_cassette_path: Path = Path("eval_data/cassettes/default.jsonl")

    # ---- Search ----
    search_backends: str = "serper,tavily,brave"
    serper_api_key: SecretStr | None = None
    tavily_api_key: SecretStr | None = None
    brave_api_key: SecretStr | None = None
    search_timeout_s: float = 6.0
    search_results_per_query: int = 8
    search_stage_budget_s: float = 10.0
    seed_queries: bool = True
    fetch_timeout_s: float = 4.0
    fetch_stage_budget_s: float = 6.0
    fetch_max_bytes: int = 1_500_000
    content_window_chars: int = 1800
    judge_window_chars: int = 1200
    max_sources_assessed: int = 8
    snapshot_mode: Literal["off", "record", "replay", "replay_or_live"] = "off"
    snapshot_dir: Path = Path("eval_data/snapshots")
    snapshot_set: str = "default"

    # ---- Agents / orchestration ----
    extractor_timeout_s: float = 20.0
    research_timeout_s: float = 40.0
    # §0 AUDIT-AGT-F-06 — room for adaptive thinking; per-stage sums fit CLAIM_HARD_TIMEOUT_S
    # (T3: research+analysis+conflict ≤ 150; T5: re-research+analysis+judge ≤ 150)
    analyst_timeout_s: float = 60.0
    conflict_timeout_s: float = 40.0
    cross_claim_timeout_s: float = 30.0
    judge_timeout_s: float = 45.0
    claim_hard_timeout_s: float = 150.0
    request_timeout_s: float = 180.0
    researcher_max_turns: int = 6
    researcher_max_searches: int = 4
    researcher_max_fetches: int = 4
    claim_concurrency: int = 3
    max_reresearch_per_claim: int = 1
    reresearch_min_seconds_left: float = 60.0
    judge_min_seconds_left: float = Field(default=5.0, ge=0)  # §0 AUDIT-COR-H-1 (F23)
    # §0 AUDIT-AGT-F-07 — the call budget scales with the claim count:
    # min(MAX_LLM_CALLS_PER_REQUEST, LLM_CALLS_BASE + LLM_CALLS_PER_CLAIM x claims)
    max_llm_calls_per_request: int = 72
    llm_calls_base: int = Field(default=12, ge=1)
    llm_calls_per_claim: int = Field(default=10, ge=1)
    max_tokens_per_request: int = 600_000
    budget_warn_fraction: float = 0.85

    # ---- Service ----
    allowed_extension_origin: str = ORIGIN_PLACEHOLDER
    rate_limit_per_hour: int = 20
    trust_proxy_headers: bool = False
    trusted_proxy_hops: int = Field(default=1, ge=0, le=5)  # §0 AUDIT-SEC-H-1
    ip_hash_salt: SecretStr | None = None
    max_concurrent_runs: int = 4
    run_queue_timeout_s: float = 10.0
    max_body_bytes: int = 8192
    cache_max_entries: int = 512
    cache_ttl_s: int = 14400
    cache_ttl_historical_s: int = 86400
    cache_negative_ttl_s: int = 3600
    sse_ping_interval_s: float = 15.0
    expose_internal_trace: bool = False
    metrics_token: SecretStr | None = None

    # DESIGN §15 — a blank secret (e.g. `ANTHROPIC_API_KEY=` in .env) means "not set"
    @field_validator(*_SECRET_FIELDS, mode="before")
    @classmethod
    def _blank_secret_is_none(cls, value: Any) -> Any:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    # DESIGN §15.1 — scripted fixture path: blank means unset
    @field_validator("scripted_fixture_path", mode="before")
    @classmethod
    def _blank_path_is_none(cls, value: Any) -> Any:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    # §0 wp8.3 — a blank AGENT_MODEL_* means "use the tier model"
    @field_validator(*(f"agent_model_{a.value}" for a in AgentName), mode="before")
    @classmethod
    def _blank_model_is_none(cls, value: Any) -> Any:
        if isinstance(value, str):
            return value.strip() or None
        return value

    # DESIGN §15.1 — normalise provider kind names (validated in startup_validation)
    @field_validator("llm_provider_fast", "llm_provider_smart", mode="before")
    @classmethod
    def _normalise_kind(cls, value: Any) -> Any:
        return value.strip().lower() if isinstance(value, str) else value

    # ---- helpers ----

    # DESIGN §15.1 — SEARCH_BACKENDS csv → ordered fallback chain
    @property
    def search_backend_list(self) -> list[str]:
        return [b.lower() for b in _csv(self.search_backends)]

    # DESIGN §5.4 / §0 WP1 amendment
    @property
    def no_forced_tool_choice_prefixes(self) -> tuple[str, ...]:
        return tuple(_csv(self.anthropic_no_forced_tool_choice_models))

    # DESIGN §5.4
    @property
    def server_fallback_models(self) -> frozenset[str]:
        return frozenset(_csv(self.anthropic_server_fallback_models))

    # DESIGN §5.3 — provider kind for a tier
    def provider_kind(self, tier: ModelTier) -> str:
        return self.llm_provider_fast if tier == ModelTier.FAST else self.llm_provider_smart

    # DESIGN §5.3 — model id for a tier
    def model_for(self, tier: ModelTier) -> str:
        return self.llm_model_fast if tier == ModelTier.FAST else self.llm_model_smart

    # §0 wp8.3 — AGENT_MODEL_<AGENT> override, or None when the agent uses its tier model
    def agent_model_override(self, agent: AgentName) -> str | None:
        value: str | None = getattr(self, f"agent_model_{agent.value}")
        return value

    # §0 wp8.3 — effective model id for an agent: its override, else its tier model
    def model_for_agent(self, agent: AgentName) -> str:
        return self.agent_model_override(agent) or self.model_for(self.agent_tier_map()[agent])

    # DESIGN §5.4 — Anthropic effort for a tier
    def anthropic_effort(self, tier: ModelTier) -> str:
        return self.anthropic_effort_fast if tier == ModelTier.FAST else self.anthropic_effort_smart

    # DESIGN §5.3 — agent → tier map incl. AGENT_TIER_* overrides
    def agent_tier_map(self) -> dict[AgentName, ModelTier]:
        return {agent: ModelTier(getattr(self, f"agent_tier_{agent.value}")) for agent in AgentName}

    # DESIGN §15.1 — every timeout, for validation
    def timeouts(self) -> dict[str, float]:
        names = (
            "llm_request_timeout_s",
            "search_timeout_s",
            "search_stage_budget_s",
            "fetch_timeout_s",
            "fetch_stage_budget_s",
            "extractor_timeout_s",
            "research_timeout_s",
            "analyst_timeout_s",
            "conflict_timeout_s",
            "cross_claim_timeout_s",
            "judge_timeout_s",
            "claim_hard_timeout_s",
            "request_timeout_s",
            "run_queue_timeout_s",
        )
        return {name: float(getattr(self, name)) for name in names}


# DESIGN §15 — process-wide cached settings; tests call get_settings.cache_clear()
@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


# DESIGN §14.6 / §0 WP1 amendment — cache-key fingerprint. PROMPT_VERSION is passed in by the
# caller because `config` sits below `prompts` in the layer contract (§19).
def settings_fingerprint(settings: Settings, *, prompt_version: str) -> str:
    payload: dict[str, Any] = {
        "providers": {
            tier.value: [settings.provider_kind(tier), settings.model_for(tier)] for tier in ModelTier
        },
        "agent_tiers": {agent.value: tier.value for agent, tier in settings.agent_tier_map().items()},
        "prompt_version": prompt_version,
        "seed_queries": settings.seed_queries,
        "max_sources_assessed": settings.max_sources_assessed,
        "content_window_chars": settings.content_window_chars,
        "judge_window_chars": settings.judge_window_chars,
        "max_reresearch_per_claim": settings.max_reresearch_per_claim,
    }
    # §0 wp8.3 — per-agent model overrides; only present when set, so fingerprints of
    # configurations without overrides are unchanged
    overrides = {
        agent.value: model
        for agent in AgentName
        if (model := settings.agent_model_override(agent)) is not None
    }
    if overrides:
        payload["agent_models"] = overrides
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _kind_problem(var: str, kind: str) -> str | None:
    # DESIGN §15.3 — provider names in the allowed set, with a clear message
    if kind in PROVIDER_KINDS:
        return None
    if kind in {"groq", "openai", "openrouter", "ollama"}:
        return (
            f"{var}={kind!r} is not a provider kind; use {var}=openai_compat and point "
            "OPENAI_COMPAT_BASE_URL at the service (Groq is the default base URL)"
        )
    return f"{var}={kind!r} is not one of {sorted(PROVIDER_KINDS)}"


# DESIGN §15.3, §0 wp7.8 — a secret still holding the `.env.example` placeholder counts as unset
PLACEHOLDER_MARKER = "REPLACE_ME"


def is_placeholder(secret: SecretStr | None) -> bool:
    return secret is not None and PLACEHOLDER_MARKER in secret.get_secret_value().upper()


def _key_set(secret: SecretStr | None) -> bool:
    return secret is not None and not is_placeholder(secret)


def _key_problem(var: str, secret: SecretStr | None, why: str, fix: str) -> str | None:
    # DESIGN §15.3, §0 wp7.8 — actionable text: which variable, why it is needed, how to fix it
    if secret is None:
        return f"{var} is not set but {why}. {fix}"
    if is_placeholder(secret):
        return f"{var} still holds the .env.example placeholder but {why}. {fix}"
    return None


# DESIGN §15.3 (L-41) — returns problems; the app factory logs them and raises in prod
def startup_validation(settings: Settings) -> list[str]:
    problems: list[str] = []
    replaying = settings.llm_cassette_mode == "replay"
    used_kinds: set[str] = set()
    for tier, var in ((ModelTier.FAST, "LLM_PROVIDER_FAST"), (ModelTier.SMART, "LLM_PROVIDER_SMART")):
        kind = settings.provider_kind(tier)
        problem = _kind_problem(var, kind)
        if problem:
            problems.append(problem)
        else:
            used_kinds.add(kind)
    if not replaying:
        tiers = {
            kind: "/".join(
                var
                for tier, var in (
                    (ModelTier.FAST, "LLM_PROVIDER_FAST"),
                    (ModelTier.SMART, "LLM_PROVIDER_SMART"),
                )
                if settings.provider_kind(tier) == kind
            )
            for kind in used_kinds
        }
        if "anthropic" in used_kinds:
            problem = _key_problem(
                "ANTHROPIC_API_KEY",
                settings.anthropic_api_key,
                f"{tiers['anthropic']}=anthropic",
                "Set it to a key from the Anthropic Console, or switch both tiers to openai_compat "
                "(groq profile in .env.example) or to scripted (offline demo profile).",
            )
            if problem:
                problems.append(problem)
        if "openai_compat" in used_kinds:
            problem = _key_problem(
                "OPENAI_COMPAT_API_KEY (or GROQ_API_KEY)",
                settings.openai_compat_api_key,
                f"{tiers['openai_compat']}=openai_compat",
                f"Set the key for OPENAI_COMPAT_BASE_URL={settings.openai_compat_base_url} "
                "(Groq, OpenAI or OpenRouter key; any non-empty value for a local Ollama).",
            )
            if problem:
                problems.append(problem)
    # §0 AUDIT-AGT-F-19 — a model id that belongs to the other provider kind
    for tier, kind_var, model_var in (
        (ModelTier.FAST, "LLM_PROVIDER_FAST", "LLM_MODEL_FAST"),
        (ModelTier.SMART, "LLM_PROVIDER_SMART", "LLM_MODEL_SMART"),
    ):
        kind, model = settings.provider_kind(tier), settings.model_for(tier)
        is_claude = model.startswith("claude-")
        if kind == "openai_compat" and is_claude:
            problems.append(
                f"{model_var}={model} is an Anthropic model but {kind_var}=openai_compat; "
                "set the model id of your OpenAI-compatible endpoint (e.g. a Groq model)"
            )
        elif kind == "anthropic" and not is_claude:
            problems.append(f"{model_var}={model} is not a claude-* model but {kind_var}=anthropic")
    # §0 wp8.3 — the same check for AGENT_MODEL_* overrides against the agent's tier provider
    for agent, tier in settings.agent_tier_map().items():
        override = settings.agent_model_override(agent)
        if override is None:
            continue
        kind = settings.provider_kind(tier)
        var = f"AGENT_MODEL_{agent.value.upper()}"
        tier_var = f"LLM_PROVIDER_{tier.value.upper()}"
        if kind == "openai_compat" and override.startswith("claude-"):
            problems.append(f"{var}={override} is an Anthropic model but {tier_var}=openai_compat")
        elif kind == "anthropic" and not override.startswith("claude-"):
            problems.append(f"{var}={override} is not a claude-* model but {tier_var}=anthropic")
    if "scripted" in used_kinds:
        path = settings.scripted_fixture_path
        if path is None:
            problems.append("SCRIPTED_FIXTURE_PATH is required when a tier uses the scripted provider")
        elif not path.is_file():
            problems.append("SCRIPTED_FIXTURE_PATH does not point to a file")
    if settings.llm_cassette_mode == "replay" and not settings.llm_cassette_path.is_file():
        problems.append("LLM_CASSETTE_PATH does not exist (LLM_CASSETTE_MODE=replay)")

    unknown_backends = [b for b in settings.search_backend_list if b not in KNOWN_SEARCH_BACKENDS]
    if unknown_backends:
        problems.append(f"SEARCH_BACKENDS contains unknown backends: {unknown_backends}")
    if settings.snapshot_mode != "replay" and not search_keys_present(settings):
        problems.append(
            "no usable search backend key: set at least one of SERPER_API_KEY, TAVILY_API_KEY or "
            f"BRAVE_API_KEY for a backend listed in SEARCH_BACKENDS={','.join(settings.search_backend_list)} "
            "(placeholders do not count), or use SNAPSHOT_MODE=replay with a recorded snapshot set"
        )
    else:
        for name, var in (
            ("serper", "SERPER_API_KEY"),
            ("tavily", "TAVILY_API_KEY"),
            ("brave", "BRAVE_API_KEY"),
        ):
            secret = getattr(settings, f"{name}_api_key")
            if name in settings.search_backend_list and is_placeholder(secret):
                problems.append(
                    f"{var} still holds the .env.example placeholder; set a real key or leave it empty "
                    "to skip that backend"
                )

    if settings.env == "prod":
        if settings.allowed_extension_origin.strip() in ("", ORIGIN_PLACEHOLDER):
            problems.append("ALLOWED_EXTENSION_ORIGIN is the placeholder (required in prod)")
        if settings.ip_hash_salt is None:
            problems.append("IP_HASH_SALT is required in prod")
        # §0 AUDIT-SEC-L-1 / I-1
        if settings.metrics_token is None or is_placeholder(settings.metrics_token):
            problems.append("METRICS_TOKEN is required in prod (/metrics would otherwise be public)")
        if settings.expose_internal_trace:
            problems.append("EXPOSE_INTERNAL_TRACE must be false in prod")

    for name, value in settings.timeouts().items():
        if value <= 0:
            problems.append(f"{name.upper()} must be > 0")
    if settings.claim_hard_timeout_s > settings.request_timeout_s:
        problems.append("CLAIM_HARD_TIMEOUT_S must be <= REQUEST_TIMEOUT_S")
    for name in (
        "extractor_timeout_s",
        "research_timeout_s",
        "analyst_timeout_s",
        "conflict_timeout_s",
        "cross_claim_timeout_s",
        "judge_timeout_s",
    ):
        if getattr(settings, name) > settings.claim_hard_timeout_s:
            problems.append(f"{name.upper()} must be <= CLAIM_HARD_TIMEOUT_S")
    return problems


# DESIGN §14.5 — search check of /ready: a backend in the chain has a key, or replay mode
def search_keys_present(settings: Settings) -> bool:
    keys = {
        "serper": settings.serper_api_key,
        "tavily": settings.tavily_api_key,
        "brave": settings.brave_api_key,
    }
    return any(_key_set(keys.get(b)) for b in settings.search_backend_list)


# DESIGN §15.3 — convenience for the app factory: raise ConfigError in prod when problems exist
def raise_for_problems(settings: Settings, problems: list[str]) -> None:
    if problems and settings.env == "prod":
        raise ConfigError("; ".join(problems))
