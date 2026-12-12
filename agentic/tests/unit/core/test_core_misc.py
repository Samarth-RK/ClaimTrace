"""UT-TRC-01, UT-CFG-01..06, LOG-02, UT-PRC-01 (DESIGN §18.1)."""

import io
import json
import logging
from collections.abc import Callable
from pathlib import Path

import pytest

from claimtrace_agent.config import (
    Settings,
    get_settings,
    raise_for_problems,
    settings_fingerprint,
    startup_validation,
)
from claimtrace_agent.errors import ConfigError
from claimtrace_agent.logging_setup import (
    JsonFormatter,
    RedactionFilter,
    configure_logging,
    hash_text,
    salted_hash,
)
from claimtrace_agent.models.common import AgentName, ModelTier, Stage
from claimtrace_agent.models.llm import Usage
from claimtrace_agent.models.trace import CacheHitData, TraceEvent, TraceEventType
from claimtrace_agent.pricing import MODEL_PRICES_USD_PER_MTOK, UNPRICED_MODELS, estimate_cost, is_priced
from claimtrace_agent.tracing import TraceCollector, TraceEmitter

SettingsFactory = Callable[..., Settings]


# ---------------------------------------------------------------- tracing


def test_ut_trc_01_emitter_children_and_sinks() -> None:
    collected = TraceCollector()

    def broken(event: TraceEvent) -> None:
        raise RuntimeError("sink down")

    root = TraceEmitter("req-1", [broken, collected])
    root.emit(TraceEventType.RUN_STARTED)
    child = root.child(stage=Stage.RESEARCH, agent=AgentName.RESEARCHER, claim_id="c1")
    grandchild = child.child(claim_id="c2")
    e1 = child.emit(TraceEventType.AGENT_STARTED, turn=1)
    e2 = grandchild.emit(TraceEventType.CACHE_HIT, data=CacheHitData(age_s=4), visibility="internal")
    e3 = root.emit(TraceEventType.RUN_FINISHED)
    assert [e.seq for e in root.events] == [0, 1, 2, 3]
    assert root.events == child.events == collected.events
    assert (e1.stage, e1.agent, e1.claim_id, e1.turn) == (Stage.RESEARCH, AgentName.RESEARCHER, "c1", 1)
    assert (e2.agent, e2.claim_id, e2.data, e2.visibility) == (
        AgentName.RESEARCHER,
        "c2",
        {"age_s": 4},
        "internal",
    )
    assert e3.agent is None and e3.claim_id is None
    assert root.sink_errors == 4
    assert all(e.request_id == "req-1" and e.ts.tzinfo is not None for e in root.events)


# ---------------------------------------------------------------- config


def test_ut_cfg_01_defaults_alias_and_secret_repr(
    settings_factory: SettingsFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = settings_factory()
    assert s.env == "dev" and s.port == 8000
    assert s.llm_provider_fast == "anthropic" and s.llm_model_fast == "claude-haiku-5-5"
    assert s.llm_model_smart == "claude-sonnet-5-5"  # AUDIT-AGT-F-08
    assert s.agent_tier_map()[AgentName.RESEARCHER] == ModelTier.FAST
    assert s.agent_tier_map()[AgentName.VERDICT_JUDGE] == ModelTier.SMART
    assert s.search_backend_list == ["serper", "tavily", "brave"]
    assert s.anthropic_api_key is None
    monkeypatch.setenv("GROQ_API_KEY", "gsk_secretvalue123")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-secretvalue")
    monkeypatch.setenv("AGENT_TIER_EVIDENCE_ANALYST", "fast")
    s2 = Settings(_env_file=None)  # type: ignore[call-arg]
    assert s2.openai_compat_api_key is not None
    assert s2.openai_compat_api_key.get_secret_value() == "gsk_secretvalue123"
    assert s2.agent_tier_map()[AgentName.EVIDENCE_ANALYST] == ModelTier.FAST
    assert "secretvalue" not in repr(s2) and "secretvalue" not in str(s2.model_dump())
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    assert Settings(_env_file=None).anthropic_api_key is None  # type: ignore[call-arg]
    get_settings.cache_clear()
    assert get_settings() is get_settings()


def test_ut_cfg_02_anthropic_without_key(settings_factory: SettingsFactory) -> None:
    problems = startup_validation(settings_factory(serper_api_key="k"))
    assert any("ANTHROPIC_API_KEY" in p for p in problems)
    assert startup_validation(settings_factory(serper_api_key="k", anthropic_api_key="sk-ant-x")) == []


def test_ut_cfg_03_openai_compat_and_groq_kind(settings_factory: SettingsFactory) -> None:
    problems = startup_validation(
        settings_factory(
            serper_api_key="k", llm_provider_fast="openai_compat", llm_provider_smart="openai_compat"
        )
    )
    assert any("OPENAI_COMPAT_API_KEY" in p for p in problems)
    groq = startup_validation(
        settings_factory(serper_api_key="k", anthropic_api_key="x", llm_provider_fast="groq")
    )
    assert len(groq) == 1
    assert "LLM_PROVIDER_FAST='groq'" in groq[0] and "openai_compat" in groq[0]
    unknown = startup_validation(
        settings_factory(serper_api_key="k", anthropic_api_key="x", llm_provider_smart="x")
    )
    assert any("LLM_PROVIDER_SMART='x'" in p for p in unknown)


def test_ut_cfg_04_scripted_fixture(settings_factory: SettingsFactory, tmp_path: Path) -> None:
    base = {"llm_provider_fast": "scripted", "llm_provider_smart": "scripted", "snapshot_mode": "replay"}
    assert any("SCRIPTED_FIXTURE_PATH" in p for p in startup_validation(settings_factory(**base)))
    script = tmp_path / "script.json"
    script.write_text("[]")
    assert startup_validation(settings_factory(**base, scripted_fixture_path=script)) == []


def test_ut_cfg_05_prod_rules(settings_factory: SettingsFactory) -> None:
    s = settings_factory(env="prod", anthropic_api_key="x", serper_api_key="k", claim_hard_timeout_s=200)
    problems = startup_validation(s)
    assert any("ALLOWED_EXTENSION_ORIGIN" in p for p in problems)
    assert any("IP_HASH_SALT" in p for p in problems)
    assert any("CLAIM_HARD_TIMEOUT_S" in p for p in problems)
    with pytest.raises(ConfigError):
        raise_for_problems(s, problems)
    raise_for_problems(settings_factory(env="dev"), problems)  # dev: logged by the caller, not raised
    ok = settings_factory(
        env="prod",
        anthropic_api_key="x",
        serper_api_key="k",
        allowed_extension_origin="chrome-extension://abcdef",
        ip_hash_salt="salt",
        metrics_token="t",  # noqa: S106 — AUDIT-SEC-L-1
    )
    assert startup_validation(ok) == []
    bad_timeouts = startup_validation(
        settings_factory(anthropic_api_key="x", serper_api_key="k", judge_timeout_s=0)
    )
    assert any("JUDGE_TIMEOUT_S must be > 0" in p for p in bad_timeouts)
    over = startup_validation(
        settings_factory(anthropic_api_key="x", serper_api_key="k", research_timeout_s=200)
    )
    assert any("RESEARCH_TIMEOUT_S must be <= CLAIM_HARD_TIMEOUT_S" in p for p in over)
    no_search = startup_validation(settings_factory(anthropic_api_key="x"))
    assert any("search backend" in p for p in no_search)


def test_ut_cfg_06_settings_fingerprint(settings_factory: SettingsFactory) -> None:
    base = settings_factory()
    fp = settings_fingerprint(base, prompt_version="p2.0.0")
    assert fp == settings_fingerprint(settings_factory(), prompt_version="p2.0.0")
    changed = [
        settings_fingerprint(settings_factory(llm_model_fast="claude-sonnet-5-5"), prompt_version="p2.0.0"),
        settings_fingerprint(settings_factory(llm_provider_smart="openai_compat"), prompt_version="p2.0.0"),
        settings_fingerprint(settings_factory(agent_tier_verdict_judge="fast"), prompt_version="p2.0.0"),
        settings_fingerprint(base, prompt_version="p2.1.0"),
        settings_fingerprint(settings_factory(content_window_chars=1500), prompt_version="p2.0.0"),
        settings_fingerprint(settings_factory(judge_window_chars=1000), prompt_version="p2.0.0"),
        settings_fingerprint(settings_factory(max_sources_assessed=6), prompt_version="p2.0.0"),
        settings_fingerprint(settings_factory(seed_queries=False), prompt_version="p2.0.0"),
        settings_fingerprint(settings_factory(max_reresearch_per_claim=0), prompt_version="p2.0.0"),
    ]
    assert all(c != fp for c in changed)
    unchanged = [
        settings_fingerprint(
            settings_factory(judge_timeout_s=5, request_timeout_s=60), prompt_version="p2.0.0"
        ),
        settings_fingerprint(
            settings_factory(anthropic_api_key="sk-ant-x", serper_api_key="k"), prompt_version="p2.0.0"
        ),
        settings_fingerprint(settings_factory(log_level="DEBUG"), prompt_version="p2.0.0"),
    ]
    assert all(u == fp for u in unchanged)


# ---------------------------------------------------------------- logging


def test_log_02_redaction_filter() -> None:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    handler.addFilter(RedactionFilter())
    logger = logging.getLogger("claimtrace.test.redaction")
    logger.handlers = [handler]
    logger.propagate = False
    logger.setLevel(logging.INFO)
    long_hex = "a" * 40
    logger.info(
        "calling with sk-ant-api03-ABCdef_123 and %s and key=%s",
        "gsk_abcDEF123456",
        long_hex,
        extra={
            "highlighted_text": "The moon is made of cheese",
            "query": "secret query",
            "claim_text": "c",
            "content": "page",
            "text": "t",
            "prompt": "p",
            "provider": "openai sk-proj-abcdefghij1234",
            "domains": ["tvly-XYZ123abc"],
        },
    )
    record = json.loads(stream.getvalue())
    blob = json.dumps(record)
    for leaked in ("sk-ant-api03", "gsk_abc", long_hex, "cheese", "secret query", "sk-proj-abc", "tvly-XYZ"):
        assert leaked not in blob, leaked
    for attr in ("highlighted_text", "query", "claim_text", "content", "text", "prompt"):
        assert record[attr] == "[redacted]"
    assert "[redacted]" in record["event"]


def test_log_02b_configure_logging_and_hashes(settings_factory: SettingsFactory) -> None:
    configure_logging(settings_factory(log_level="WARNING"))
    configure_logging(settings_factory(log_level="INFO"))
    root = logging.getLogger()
    ours = [h for h in root.handlers if getattr(h, "_claimtrace", False)]
    assert len(ours) == 1 and root.level == logging.INFO
    root.removeHandler(ours[0])
    digest, length = hash_text("héllo")
    assert length == 5 and len(digest) == 64
    assert salted_hash("1.2.3.4", "salt") == salted_hash("1.2.3.4", "salt")
    assert salted_hash("1.2.3.4", "salt") != salted_hash("1.2.3.4", "pepper")
    assert len(salted_hash("1.2.3.4", "salt")) == 16


# ---------------------------------------------------------------- pricing


def test_ut_prc_01_estimate_cost() -> None:
    usage = Usage(
        input_tokens=1_000_000,
        output_tokens=1_000_000,
        cache_read_tokens=1_000_000,
        cache_write_tokens=1_000_000,
    )
    assert estimate_cost(usage, "claude-opus-5-5") == pytest.approx(4.0 + 20.0 + 0.20 + 5.00)
    assert estimate_cost(usage, "claude-haiku-5-5") == pytest.approx(0.10 + 0.50 + 0.01 + 0.125)
    assert estimate_cost(
        Usage(input_tokens=1000, cache_read_tokens=10_000), "claude-sonnet-5-5"
    ) == pytest.approx(0.002 + 0.001)
    assert estimate_cost(usage, "anthropic:claude-sonnet-5-5") == pytest.approx(2.0 + 10.0 + 0.10 + 2.50)
    assert estimate_cost(usage, "scripted-1") == 0.0
    assert estimate_cost(usage, "mystery-model") == 0.0
    assert "mystery-model" in UNPRICED_MODELS and not is_priced("mystery-model")
    for model, (p_in, _out, _read, p_write) in MODEL_PRICES_USD_PER_MTOK.items():
        if model.startswith("claude-"):
            assert p_write == pytest.approx(1.25 * p_in), model


def test_audit_cor_l6_token_cap_is_hard() -> None:
    # AUDIT-COR-L-6 — once the token ceiling is passed no further LLM call may be reserved
    import time as _time

    from claimtrace_agent.models.llm import Usage as _Usage
    from claimtrace_agent.runtime.budget import RequestBudget as _Budget

    b = _Budget(max_llm_calls=10, max_total_tokens=1000, deadline_monotonic=_time.monotonic() + 60)
    assert b.try_reserve_llm_call()
    b.record_usage(_Usage(input_tokens=900, output_tokens=100))
    assert b.exhausted
    assert not b.try_reserve_llm_call()
    assert b.llm_calls == 1


def test_audit_agt_f06_f08_default_tiers_and_timeouts() -> None:
    # AUDIT-AGT-F-06/F-08 — Sonnet 5.5 is the default smart model (Opus is opt-in via
    # LLM_MODEL_SMART); timeouts leave room for adaptive thinking; stage sums fit the claim budget
    from claimtrace_agent.config import Settings as _Settings

    s = _Settings(_env_file=None)  # type: ignore[call-arg]
    assert s.llm_model_smart == "claude-sonnet-5-5" and s.llm_model_fast == "claude-haiku-5-5"
    assert s.analyst_timeout_s >= 60 and s.judge_timeout_s >= 45
    t3 = s.research_timeout_s + s.analyst_timeout_s + s.conflict_timeout_s
    t5 = s.research_timeout_s + s.analyst_timeout_s + s.judge_timeout_s  # judgement incl. re-research
    assert t3 <= s.claim_hard_timeout_s and t5 <= s.claim_hard_timeout_s <= s.request_timeout_s
    assert s.llm_calls_base == 12 and s.llm_calls_per_claim == 10
    assert s.max_llm_calls_per_request >= s.llm_calls_base + 6 * s.llm_calls_per_claim
